"""v70 ทดสอบ: ปลุกโมเดล Ollama ล่วงหน้าตอนล็อกอิน / เปิดหน้าแชต + ข้อความ "กำลังคิด..." ตอนรอนาน
ไม่ต่อเน็ตจริง (ใช้เซิร์ฟเวอร์ Ollama ปลอมบนเครื่อง)  รัน: python -m backend.test_v70"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.environ["LLM_PROVIDER"] = "ollama"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["DATA_STORE"] = "off"
os.environ["OLLAMA_MODEL"] = "gemma4:e4b"
for k in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "LLM_FALLBACK", "GEMINI_API_KEY", "BREVO_API_KEY", "OLLAMA_KEY", "OLLAMA_WARM"):
    os.environ.pop(k, None)

from . import db  # noqa: E402
from . import select_adapt as SA  # noqa: E402
from . import server as S  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


def reset():
    SA._ollama.update(down_until=0.0, last_ok=0.0, last_error="", fails=0, fallback_calls=0)
    SA._warm.update(at=0.0, busy=False)


def wait_idle():
    for _ in range(200):
        if not SA._warm["busy"]:
            return
        time.sleep(0.02)


seen = []


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        seen.append((self.path, body))
        out = b'{"done": true}'
        self.send_response(200)
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
threading.Thread(target=srv.serve_forever, daemon=True).start()

print("Ollama เปิดอยู่")
os.environ["OLLAMA_URL"] = f"http://127.0.0.1:{srv.server_port}"
reset()
check("ครั้งแรก -> warming", SA.warm_async() == "warming")
check("ระหว่างโหลด เรียกซ้ำไม่ส่งซ้ำ", SA.warm_async() == "warming")
wait_idle()
check("ส่งคำสั่งโหลดโมเดล 1 ครั้ง", len(seen) == 1 and seen[0][0] == "/api/chat")
check("ไม่มีข้อความผู้ใช้ติดไป (messages ว่าง) + ชื่อโมเดลถูก",
      seen[0][1]["messages"] == [] and seen[0][1]["model"] == "gemma4:e4b")
check("health บอก ok", SA.ollama_status()["ollama"].startswith("ok"))
check("หลังโหลดเสร็จ -> ready (ไม่ปลุกซ้ำภายใน 5 นาที)", SA.warm_async() == "ready" and len(seen) == 1)
SA._ollama["last_ok"] = time.time() - SA.WARM_EVERY - 1
SA._warm["at"] = time.time() - SA.WARM_EVERY - 1
check("ไม่ได้ใช้เกิน 5 นาที -> ปลุกใหม่", SA.warm_async() == "warming")
wait_idle()
check("ส่งครั้งที่ 2", len(seen) == 2)

print("Ollama ปิดอยู่ (ปิดคอม / ปิด gate)")
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"
reset()
SA.warm_async()
wait_idle()
check("ปลุกไม่สำเร็จ -> ตัวตัดวงจรทำงาน (ข้อความแรกไม่ต้องรอ)", SA._ollama["down_until"] > time.time())
check("ระหว่างพัก -> down", SA.warm_async() == "down")

print("ปิดได้ / ไม่ใช่ Ollama")
reset()
os.environ["OLLAMA_WARM"] = "off"
check("OLLAMA_WARM=off -> off", SA.warm_async() == "off")
os.environ.pop("OLLAMA_WARM")
os.environ["LLM_PROVIDER"] = "none"
check("LLM_PROVIDER=none -> off", SA.warm_async() == "off")
os.environ["LLM_PROVIDER"] = "ollama"

print("เรียกจากล็อกอิน / เปิดหน้าแชต")
db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()
calls = []
real = SA.warm_async
SA.warm_async = lambda: (calls.append(1), "ready")[1]
st = S.h_register(conn, None, {}, {"display_name": "ดาว", "email": "dao@test.th", "password": "pass-1234", "consent": True})
uid = st["user"]["user_id"]
S._req.ip = "1.1.1.1"
S.h_login(conn, None, {}, {"email": "dao@test.th", "password": "pass-1234"})
check("ล็อกอิน -> ปลุก", len(calls) == 1)
S.h_create_conversation(conn, uid, {}, {})
check("เปิดหน้าแชต -> ปลุก", len(calls) == 2)


def boom():
    raise RuntimeError("x")


SA.warm_async = boom
check("ปลุกพัง ไม่ทำให้เปิดแชตพัง", "conversation_id" in S.h_create_conversation(conn, uid, {}, {}))
SA.warm_async = real

print("หน้าเว็บ")
js = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
check("รอ 5 วิ / 15 วิ เปลี่ยนข้อความกำลังพิมพ์", "SLOW_STEPS" in js and "กำลังคิดคำตอบอยู่" in js)
check("ได้คำตอบแล้วหยุดตัวจับเวลา", "stopSlowTimers();" in js)

srv.shutdown()
print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
