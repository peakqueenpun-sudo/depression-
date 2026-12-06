"""v63 ทดสอบ: บัญชีเก็บถาวรบน Supabase (จำลอง), 1 อีเมล = 1 บัญชี, จดจำฉันไว้, ลืมรหัสผ่านหลังรีสตาร์ต
ไม่ต่อเน็ตจริง: แทน Supabase ด้วยตัวจำลองในหน่วยความจำ  รัน: python -m backend.test_v63"""
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"
os.environ["SUPABASE_SERVICE_KEY"] = "fake-key-for-tests"
os.environ["DATA_STORE"] = "off"  # v66 ทดสอบเฉพาะบัญชี (ข้อมูลอื่นทดสอบใน test_v66)
for k in ("BREVO_API_KEY", "MAIL_FROM", "APP_BASE_URL", "RENDER_EXTERNAL_URL", "ACCOUNT_STORE"):
    os.environ.pop(k, None)

from . import account_store as A  # noqa: E402
from . import db, password_reset  # noqa: E402
from . import server as S  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


# ---------------------------------------------------------------------
# Supabase จำลอง (PostgREST เท่าที่ account_store ใช้)
# ---------------------------------------------------------------------
class FakeSupabase:
    def __init__(self):
        self.t = {"app_users": {}, "app_sessions": {}, "app_password_resets": {}}
        self.down = False
        self.missing = False

    def __call__(self, method, path, body=None, prefer=None, timeout=10):
        if self.down:
            raise A.StoreError(500, "boom")
        table, _, query = path.partition("?")
        if self.missing:
            raise A.StoreError(404, '{"code":"PGRST205","message":"Could not find the table"}')
        q = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        rows = self.t[table]
        key = {"app_users": "user_id"}.get(table, "token_hash")
        if method == "POST":
            if table == "app_users":
                for r in rows.values():
                    if r["email"].lower() == body["email"].lower() and r["user_id"] != body["user_id"]:
                        raise A.StoreError(409, '{"code":"23505","message":"duplicate key"}')
            elif body["user_id"] not in self.t["app_users"]:
                raise A.StoreError(409, '{"code":"23503","message":"foreign key"}')
            rows[body[key]] = {**rows.get(body[key], {}), **body}
            return None
        match = [r for r in rows.values() if all(
            (v == "is.null" and r.get(f) is None) or (v.startswith("eq.") and str(r.get(f)) == v[3:])
            for f, v in q.items() if f not in ("select", "order", "limit", "offset", "on_conflict"))]
        if method == "GET":
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 1000))
            return [dict(r) for r in match][off:off + lim]
        if method == "DELETE":
            for r in match:
                rows.pop(r[key])
            return None
        if method == "PATCH":
            for r in match:
                r.update(body)
            return None
        raise AssertionError(method)


fake = FakeSupabase()
A._request = fake
tmp = Path(tempfile.mkdtemp())


def restart(name):
    """จำลอง Render deploy/ตื่น: ไฟล์ .db ใหม่เปล่าๆ แล้ว init_db (ซึ่งดึงบัญชีจาก Supabase)"""
    db.DB_PATH = tmp / f"{name}.db"
    A._state.update(status="not-started", users=0)
    db.init_db()
    return db.get_conn()


def call(fn, conn, body, user_id=None):
    try:
        return 200, fn(conn, user_id, {}, body)
    except S.ApiError as e:
        return e.status, getattr(e, "message", str(e))
    except password_reset.ResetError as e:
        return e.status, e.message


REG = {"display_name": "มายด์", "email": "Mind@Test.th", "password": "pass-1234", "consent": True}

print("สมัคร -> บัญชีไปอยู่บน Supabase")
conn = restart("a")
st, out = call(S.h_register, conn, dict(REG))
check("สมัครสำเร็จ", st == 200 and out["token"])
token1 = out["token"]
uid = out["user"]["user_id"]
check("บัญชีอยู่บน Supabase (อีเมลตัวเล็ก)", fake.t["app_users"][uid]["email"] == "mind@test.th")
check("รหัสผ่านบน Supabase เป็น hash", "pass-1234" not in str(fake.t["app_users"][uid]))
check("token ล็อกอินไม่ถูกเก็บตรงๆ (ทั้ง .db และ Supabase)",
      token1 not in str(fake.t["app_sessions"]) and not conn.execute("SELECT 1 FROM sessions WHERE token = ?", (token1,)).fetchone())
check("token ใช้ได้", S.get_user_id_from_token(conn, token1) == uid)
exp = datetime.fromisoformat(conn.execute("SELECT expires_at FROM sessions").fetchone()[0])
check("สมัครแล้วจำไว้ 30 วัน", 29 <= (exp - datetime.now(timezone.utc)).days <= 30)
st, _ = call(S.h_register, conn, {**REG, "email": "MIND@test.th"})
check("สมัครอีเมลเดิมซ้ำ (ตัวพิมพ์ต่าง) -> 409", st == 409)
conn.close()

print("รีสตาร์ต (ไฟล์ .db ถูกล้าง)")
conn = restart("b")
check("health บอกว่าเก็บบน Supabase", A.mode() == "supabase")
check("บัญชีกลับมา", conn.execute("SELECT COUNT(*) FROM users WHERE email = 'mind@test.th'").fetchone()[0] == 1)
check("ยังล็อกอินค้างอยู่ (token เดิมใช้ได้)", S.get_user_id_from_token(conn, token1) == uid)
st, out = call(S.h_login, conn, {"email": "mind@test.th", "password": "pass-1234"})
check("ล็อกอินด้วยรหัสเดิมได้", st == 200)
st, _ = call(S.h_login, conn, {"email": "mind@test.th", "password": "wrong-pass"})
check("รหัสผิด -> 401", st == 401)
st, _ = call(S.h_register, conn, dict(REG))
check("หลังรีสตาร์ต สมัครอีเมลเดิมซ้ำไม่ได้", st == 409)
st, out = call(S.h_login, conn, {"email": "mind@test.th", "password": "pass-1234", "remember": False})
exp = datetime.fromisoformat(conn.execute("SELECT expires_at FROM sessions WHERE token = ?", (A.token_hash(out["token"]),)).fetchone()[0])
check("ไม่ติ๊กจดจำฉันไว้ -> 1 วัน", (exp - datetime.now(timezone.utc)).total_seconds() <= 86400 + 5)

print("ลืมรหัสผ่าน -> รีสตาร์ตก่อนกดลิงก์ -> ลิงก์ยังใช้ได้")
sent = []
password_reset.request_reset(conn, "mind@test.th", send=lambda to, name, link: sent.append(link))
reset_tok = sent[-1].split("?reset=")[1]
check("ลิงก์ตั้งรหัสใหม่ไปอยู่บน Supabase (แค่ hash)",
      any(r["used_at"] is None for r in fake.t["app_password_resets"].values()) and reset_tok not in str(fake.t))
conn.close()
conn = restart("c")
st, out = call(S.h_reset, conn, {"token": reset_tok, "password": "new-pass-99"})
check("ตั้งรหัสใหม่ได้หลังรีสตาร์ต", st == 200)
check("ล็อกอินค้างทุกเครื่องถูกออก (บน Supabase ด้วย)", not fake.t["app_sessions"])
conn.close()
conn = restart("d")
check("รีสตาร์ตอีกรอบ รหัสเก่าใช้ไม่ได้", call(S.h_login, conn, {"email": "mind@test.th", "password": "pass-1234"})[0] == 401)
check("รหัสใหม่ใช้ได้", call(S.h_login, conn, {"email": "mind@test.th", "password": "new-pass-99"})[0] == 200)
st, _ = call(S.h_reset, conn, {"token": reset_tok, "password": "again-pass-1"})
check("ลิงก์ใช้ซ้ำไม่ได้", st == 400)

print("Supabase ขัดข้อง")
fake.down = True
st, _ = call(S.h_register, conn, {**REG, "email": "new@test.th"})
check("สมัครไม่ได้ -> 503", st == 503)
check("ไม่มีบัญชีค้างในไฟล์", not conn.execute("SELECT 1 FROM users WHERE email = 'new@test.th'").fetchone())
st, _ = call(S.h_change_password, conn, {"current_password": "new-pass-99", "new_password": "other-pass-1"}, uid)
check("เปลี่ยนรหัสไม่ได้ -> 503 และรหัสเดิมยังใช้ได้", st == 503 and call(S.h_login, conn, {"email": "mind@test.th", "password": "new-pass-99"})[0] in (200, 503))
fake.down = False
check("กลับมาปกติ รหัสเดิมยังเป็นรหัสปัจจุบัน", call(S.h_login, conn, {"email": "mind@test.th", "password": "new-pass-99"})[0] == 200)
conn.close()

print("ยังไม่ได้รัน SQL บน Supabase -> ทำงานแบบเดิม")
fake.missing = True
conn = restart("e")
check("health บอกให้รัน SQL", A.mode().startswith("supabase-no-tables"))
st, _ = call(S.h_register, conn, {**REG, "email": "local@test.th"})
check("ยังสมัครได้ (เก็บในไฟล์)", st == 200)
check("ซ้ำในไฟล์ยังกันได้", call(S.h_register, conn, {**REG, "email": "local@test.th"})[0] == 409)
conn.close()
fake.missing = False

print("ไม่ได้ตั้ง Supabase เลย -> แบบเดิม")
os.environ.pop("SUPABASE_URL")
conn = restart("f")
check("health = local", A.mode() == "local")
check("สมัครได้", call(S.h_register, conn, {**REG, "email": "x@test.th"})[0] == 200)
conn.close()

print("หน้าเว็บ: ช่องให้เบราว์เซอร์บันทึกรหัส + จดจำฉันไว้")
js = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
check("ฟอร์มล็อกอิน: username + current-password", re.search(r'id="login-email"[^>]*autocomplete="username"', js)
      and re.search(r'id="login-password"[^>]*autocomplete="current-password"', js))
check("ฟอร์มสมัคร: username + new-password", re.search(r'id="reg-email"[^>]*autocomplete="username"', js)
      and re.search(r'id="reg-password"[^>]*autocomplete="new-password"', js))
check("มีช่องจดจำฉันไว้ และส่ง remember", 'id="login-remember" checked' in js and 'remember: form.get("remember") === "on"' in js)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
