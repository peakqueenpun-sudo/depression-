#!/usr/bin/env python3
"""ด่านรหัสลับหน้า Ollama — ใช้กับแบบที่ 2 (เว็บอยู่บน Render แต่ให้ Ollama บนคอมเราช่วยตอบ)

Ollama ไม่มีระบบรหัสผ่าน ถ้าเปิดออกอินเทอร์เน็ตตรงๆ ใครรู้ลิงก์ก็ใช้การ์ดจอเราได้
สคริปต์นี้จึงรับคำขอที่พอร์ต 11435 ตรวจรหัสลับในหัวข้อ X-Jaidee-Key ก่อน
ถ้าถูกต้องค่อยส่งต่อให้ Ollama ที่ localhost:11434 (เปิดให้แค่ /api/chat /api/embed /api/tags)

v47 ทำให้เร็วขึ้น:
  - คุยแบบ HTTP/1.1 keep-alive (cloudflared กับ Render ใช้การเชื่อมต่อเดิมซ้ำได้ ไม่ต้องเปิดใหม่ทุกข้อความ)
  - บังคับ num_ctx ให้เท่ากันทุกคำขอ (ค่าไม่เท่ากัน Ollama จะโหลดโมเดลใหม่ เสียเวลาราว 5 วินาทีทุกครั้งที่สลับ)
  - ยืดเวลาที่โมเดลค้างอยู่ในการ์ดจอ (GATE_KEEP_ALIVE) และโหลดโมเดลรอไว้ตั้งแต่เปิดด่าน ผู้ใช้คนแรกไม่ต้องรอ
  - บอกเวลาที่ใช้แต่ละครั้ง (โหลดโมเดล / อ่านคำถาม / เขียนคำตอบ) ดูได้ว่าช้าตรงไหน

วิธีใช้: ดับเบิลคลิก run-ollama-gate.bat (ตั้ง JAIDEE_OLLAMA_KEY ในไฟล์นั้นให้ตรงกับ OLLAMA_KEY บน Render)
ใช้แต่ Python standard library ไม่ต้อง pip install
"""
import hmac
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("JAIDEE_OLLAMA_KEY", "").strip()
OLLAMA = os.environ.get("OLLAMA_LOCAL_URL", "http://127.0.0.1:11434").rstrip("/")
PORT = int(os.environ.get("GATE_PORT", "11435"))
MODELS = [m.strip() for m in os.environ.get("GATE_MODELS", "").split(",") if m.strip()]  # ว่าง = ทุกโมเดล
ALLOWED = {("POST", "/api/chat"), ("POST", "/api/embed"), ("GET", "/api/tags")}
MAX_BODY = 512 * 1024          # คำขอใหญ่เกินนี้ปฏิเสธ
RATE = int(os.environ.get("GATE_RATE_PER_MIN", "60"))  # จำกัดจำนวนคำขอต่อนาที กันโดนยิงรัว
NUM_CTX = int(os.environ.get("GATE_NUM_CTX", "2048"))   # 0 = ไม่บังคับ (ใช้ค่าที่ส่งมา)
KEEP_ALIVE = os.environ.get("GATE_KEEP_ALIVE", "6h")    # โมเดลค้างในการ์ดจอนานเท่านี้หลังข้อความล่าสุด
_recent: deque = deque()
_lock = threading.Lock()


def _fix_payload(data: bytes, path: str) -> bytes | None:
    """ตรวจชื่อโมเดล + บังคับ num_ctx / keep_alive คืน None ถ้าโมเดลไม่ได้รับอนุญาต"""
    body = json.loads(data)
    if MODELS and body.get("model", "") not in MODELS:
        return None
    if path == "/api/chat":
        body["keep_alive"] = KEEP_ALIVE
        if NUM_CTX:
            body.setdefault("options", {})["num_ctx"] = NUM_CTX
    return json.dumps(body).encode("utf-8")


class Gate(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive (ทุกคำตอบมี content-length)

    def log_message(self, fmt, *args):
        pass

    def _reply(self, code: int, body: bytes = b"", ctype: str = "application/json", close: bool = False):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        if close:
            self.send_header("connection", "close")
            self.close_connection = True  # มีข้อมูลค้างที่ยังไม่ได้อ่าน -> ปิดการเชื่อมต่อนี้ กันคำขอถัดไปเพี้ยน
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, method: str):
        path = self.path.split("?", 1)[0]
        got = self.headers.get("x-jaidee-key", "")
        if not hmac.compare_digest(got.encode(), KEY.encode()):
            print(f"[{time.strftime('%H:%M:%S')}] ❌ ปฏิเสธ (รหัสผิด) {method} {path}")
            return self._reply(401, b'{"error":"unauthorized"}', close=True)
        if (method, path) not in ALLOWED:
            return self._reply(404, b'{"error":"not allowed"}', close=True)
        now = time.time()
        with _lock:
            while _recent and now - _recent[0] > 60:
                _recent.popleft()
            if len(_recent) >= RATE:
                return self._reply(429, b'{"error":"too many requests"}', close=True)
            _recent.append(now)

        data = None
        if method == "POST":
            n = int(self.headers.get("content-length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self._reply(413, b'{"error":"bad size"}', close=True)
            data = self.rfile.read(n)
            try:
                data = _fix_payload(data, path)
            except ValueError:
                return self._reply(400, b'{"error":"bad json"}')
            if data is None:
                return self._reply(403, b'{"error":"model not allowed"}')
        req = urllib.request.Request(OLLAMA + path, data=data, method=method,
                                     headers={"content-type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                body = r.read()
                code = r.status
        except urllib.error.HTTPError as err:
            body, code = err.read(), err.code
        except Exception as err:
            print(f"[{time.strftime('%H:%M:%S')}] ⚠️ ติดต่อ Ollama ไม่ได้: {err}")
            return self._reply(502, b'{"error":"ollama unreachable"}')
        detail = ""
        if path == "/api/chat" and code == 200:
            try:
                res = json.loads(body)
                detail = (f" โหลด {res.get('load_duration', 0) / 1e9:.1f}s อ่าน {res.get('prompt_eval_count', 0)} โทเคน "
                          f"{res.get('prompt_eval_duration', 0) / 1e9:.1f}s เขียน {res.get('eval_count', 0)} โทเคน "
                          f"{res.get('eval_duration', 0) / 1e9:.1f}s")
            except ValueError:
                pass
        print(f"[{time.strftime('%H:%M:%S')}] ✅ {method} {path} -> {code} ({time.time() - t0:.1f}s){detail}")
        self._reply(code, body)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def warm_up():
    """โหลดโมเดลแรกใน GATE_MODELS เข้าการ์ดจอรอไว้ (num_ctx เดียวกับที่จะใช้จริง)"""
    if not MODELS:
        return
    body = {"model": MODELS[0], "messages": [], "keep_alive": KEEP_ALIVE}
    if NUM_CTX:
        body["options"] = {"num_ctx": NUM_CTX}
    t0 = time.time()
    try:
        req = urllib.request.Request(OLLAMA + "/api/chat", data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=180) as r:
            r.read()
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=10) as r:
            ps = json.loads(r.read()).get("models", [])
        m = next((x for x in ps if x.get("name") == MODELS[0]), None)
        if m and m.get("size"):
            pct = 100 * m.get("size_vram", 0) / m["size"]
            print(f"🔥 โหลด {MODELS[0]} รอไว้แล้ว ({time.time() - t0:.1f}s) อยู่ในการ์ดจอ {pct:.0f}%"
                  + ("" if pct >= 99 else "  ⚠️ ไม่ลงการ์ดจอทั้งหมด จะตอบช้า: ปิดโปรแกรม/เกมที่ใช้การ์ดจอ หรือลด GATE_NUM_CTX"))
    except Exception as err:  # noqa: BLE001
        print(f"⚠️ โหลดโมเดลรอไว้ไม่สำเร็จ: {err} (เปิดแอป Ollama ก่อนหรือยัง)")


if __name__ == "__main__":
    if len(KEY) < 16:
        sys.exit("ตั้ง JAIDEE_OLLAMA_KEY ให้ยาวอย่างน้อย 16 ตัวอักษรก่อน (ใน run-ollama-gate.bat)")
    print(f"🔐 ด่านรหัสลับรันที่ http://localhost:{PORT} -> ส่งต่อให้ Ollama ที่ {OLLAMA}")
    print(f"   โมเดลที่อนุญาต: {', '.join(MODELS) or 'ทุกโมเดล'} | จำกัด {RATE} ครั้ง/นาที | num_ctx {NUM_CTX or 'ตามที่ส่งมา'} | ค้างในการ์ดจอ {KEEP_ALIVE}")
    threading.Thread(target=warm_up, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Gate).serve_forever()
