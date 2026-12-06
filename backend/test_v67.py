"""v67 ทดสอบ: Ollama บนคอมล่ม -> ไม่ต้องรอทุกข้อความ / สำรอง Gemini (ถ้าเปิด) / health บอกสถานะ + จำกัดการล็อกอินผิด
ไม่ต่อเน็ตจริง (Ollama ชี้ไปพอร์ตที่ปิดอยู่)  รัน: python -m backend.test_v67"""
import os
import tempfile
import time
from pathlib import Path

os.environ["LLM_PROVIDER"] = "ollama"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"  # ไม่มีอะไรฟังอยู่ = เหมือนปิดคอม/ปิด gate
os.environ["OLLAMA_TIMEOUT"] = "3"
os.environ["EMBED_PROVIDER"] = "none"
for k in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "LLM_FALLBACK", "GEMINI_API_KEY", "BREVO_API_KEY", "OLLAMA_KEY"):
    os.environ.pop(k, None)

from . import ai  # noqa: E402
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


db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()

print("Ollama ล่ม (ปิดคอม / ปิดหน้าต่าง gate)")
reset()
check("health ก่อนเรียก: ยังไม่ได้เรียก", S.h_health(conn, None, {}, {})["llm"]["ollama"] == "ยังไม่ได้เรียก")
try:
    SA.call_llm_json("ollama", "sys", "prompt")
    raised = False
except Exception:  # noqa: BLE001
    raised = True
check("ครั้งแรก: ติดต่อไม่ได้ -> โยน error ให้ระบบกฎตอบแทน", raised and SA._ollama["fails"] == 1)
check("health บอก down + จะลองใหม่เมื่อไร", S.h_health(conn, None, {}, {})["llm"]["ollama"].startswith("down"))
t0 = time.perf_counter()
try:
    SA.call_llm_json("ollama", "sys", "prompt")
except SA.OllamaDown:
    pass
check("ครั้งต่อไปไม่เสียเวลาเรียก (ตอบทันที)", (time.perf_counter() - t0) < 0.05)

print("แชตจริงระหว่าง Ollama ล่ม")
st = S.h_register(conn, None, {}, {"display_name": "ต้น", "email": "ton@test.th", "password": "pass-1234", "consent": True})
uid = st["user"]["user_id"]
cid = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]
t0 = time.perf_counter()
out = S.h_send_message(conn, uid, {"id": cid}, {"content": "ช่วงนี้เครียดเรื่องสอบมาก อ่านหนังสือไม่เข้าหัวเลย"})
ms = (time.perf_counter() - t0) * 1000
msgs = S.h_list_messages(conn, uid, {"id": cid}, {})
check("ยังตอบได้ (ระบบกฎ)", any(m["sender"] == "ai" for m in msgs))
check(f"ตอบเร็ว ไม่ต้องรอหมดเวลา ({ms:.0f} ms)", ms < 2500)

print("สำรองด้วย Gemini (LLM_FALLBACK=gemini)")
reset()
os.environ["LLM_FALLBACK"] = "gemini"
os.environ["GEMINI_API_KEY"] = "fake-key-for-tests"
sent = []
ai._call_gemini = lambda system, contents, **kw: (sent.append(contents), '{"pick": 1}')[1]
out = SA.call_llm_json("ollama", "sys", "prompt")
check("Ollama ล่ม -> ใช้ Gemini แทน", out == {"pick": 1} and SA._ollama["fallback_calls"] == 1)
out = SA.call_llm_json("ollama", "sys", "prompt")
check("ระหว่างพัก ไปที่ Gemini ตรงๆ", out == {"pick": 1} and SA._ollama["fallback_calls"] == 2)
check("health บอก fallback = gemini", S.h_health(conn, None, {}, {})["llm"]["fallback"] == "gemini")
os.environ.pop("LLM_FALLBACK")
check("ปิด LLM_FALLBACK (ค่าเริ่มต้น) -> fallback = rule", S.h_health(conn, None, {}, {})["llm"]["fallback"] == "rule")

print("Ollama กลับมา")
real = SA.call_ollama_json
SA.call_ollama_json = lambda *a, **k: {"pick": 2}
SA._ollama["down_until"] = time.time() - 1
out = SA.call_llm_json("ollama", "sys", "prompt")
check("พักครบแล้วลองใหม่ -> ใช้ Ollama ได้", out == {"pick": 2} and SA._ollama["fails"] == 0)
check("health = ok", S.h_health(conn, None, {}, {})["llm"]["ollama"].startswith("ok"))


def bad_json(*a, **k):
    raise ValueError("Expecting value")


SA.call_ollama_json = bad_json
try:
    SA.call_llm_json("ollama", "sys", "prompt")
except ValueError:
    pass
check("โมเดลตอบ JSON เพี้ยน ไม่นับว่าล่ม", SA._ollama["down_until"] == 0.0)
SA.call_ollama_json = real

print("จำกัดการล็อกอินผิด")
S._login_fails.clear()
S._req.ip = "1.2.3.4"


def login(email, pw):
    try:
        S.h_login(conn, None, {}, {"email": email, "password": pw})
        return 200
    except S.ApiError as e:
        return e.status


codes = [login("ton@test.th", "wrong-pass") for _ in range(10)]
check("ผิด 10 ครั้ง -> 401 ทุกครั้ง", codes == [401] * 10)
check("ครั้งที่ 11 ถูกล็อก แม้ใส่รหัสถูก (429)", login("ton@test.th", "pass-1234") == 429)
S._req.ip = "5.6.7.8"
check("เครื่องอื่นก็ยังติด (ล็อกตามอีเมล)", login("ton@test.th", "pass-1234") == 429)
for k in list(S._login_fails):
    if k.startswith("e:"):
        S._login_fails[k] = [t - S.LOGIN_WINDOW for t in S._login_fails[k]]
check("ครบ 15 นาที -> เข้าได้", login("ton@test.th", "pass-1234") == 200)
S._login_fails.clear()
for _ in range(5):
    login("ton@test.th", "wrong-pass")
login("ton@test.th", "pass-1234")
check("เข้าสำเร็จแล้ว ล้างครั้งที่ผิดของอีเมลนั้น", "e:ton@test.th" not in S._login_fails)
S._login_fails.clear()
S._req.ip = "9.9.9.9"
codes = [login(f"guess{i}@test.th", "x-pass-123") for i in range(30)]
check("เครื่องเดียวลองหลายอีเมล ผิดครบ 30 -> ล็อกเครื่องนั้น", codes == [401] * 30 and login("ton@test.th", "pass-1234") == 429)
S._req.ip = "8.8.4.4"
check("เครื่องอื่นเข้าได้ปกติ", login("ton@test.th", "pass-1234") == 200)
src = (Path(__file__).resolve().parent / "server.py").read_text(encoding="utf-8")
check("ใช้ IP จาก X-Forwarded-For (Render อยู่หลัง proxy)", "X-Forwarded-For" in src and "_req.ip =" in src)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
