"""v65 ทดสอบ: ตาราง Supabase พร้อมทีหลัง -> เซิร์ฟเวอร์เชื่อมเองไม่ต้อง Restart, health บอกรหัส error, SQL มี grant
ไม่ต่อเน็ตจริง  รัน: python -m backend.test_v65"""
import os
import tempfile
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"
os.environ["SUPABASE_SERVICE_KEY"] = "fake-key-for-tests"
os.environ["DATA_STORE"] = "off"  # v66 ทดสอบเฉพาะบัญชี (ข้อมูลอื่นทดสอบใน test_v66)
for k in ("BREVO_API_KEY", "MAIL_FROM", "APP_BASE_URL", "RENDER_EXTERNAL_URL", "ACCOUNT_STORE"):
    os.environ.pop(k, None)

from . import account_store as A  # noqa: E402
from . import db  # noqa: E402
from . import server as S  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


class Fake:
    def __init__(self):
        self.t = {"app_users": {}, "app_sessions": {}, "app_password_resets": {}}
        self.mode = "ok"  # ok | missing | denied | old_cols
        self.calls = 0

    def __call__(self, method, path, body=None, prefer=None, timeout=10):
        self.calls += 1
        table, _, query = path.partition("?")
        q = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        if self.mode == "missing":
            raise A.StoreError(404, '{"code":"PGRST205","message":"Could not find the table \'public.app_users\' in the schema cache"}')
        if self.mode == "denied":
            raise A.StoreError(403, '{"code":"42501","message":"permission denied for table app_users"}')
        if self.mode == "old_cols" and (("recovery_hash" in q.get("select", "")) or (body and "recovery_hash" in body)):
            raise A.StoreError(400, '{"code":"42703","message":"column does not exist"}')
        rows = self.t[table]
        key = "user_id" if table == "app_users" else "token_hash"
        if method == "POST":
            for r in rows.values() if table == "app_users" else ():
                if r["email"].lower() == body["email"].lower() and r["user_id"] != body["user_id"]:
                    raise A.StoreError(409, '{"code":"23505"}')
            rows[body[key]] = {**rows.get(body[key], {}), **body}
            return None
        match = [r for r in rows.values() if all(str(r.get(f)) == v[3:] for f, v in q.items() if v.startswith("eq."))]
        if method == "GET":
            return [dict(r) for r in match][int(q.get("offset", 0)):][:int(q.get("limit", 1000))]
        if method == "DELETE":
            for r in match:
                rows.pop(r[key])
        if method == "PATCH":
            for r in match:
                r.update(body)
        return None


fake = Fake()
A._request = fake
tmp = Path(tempfile.mkdtemp())


def restart(name):
    db.DB_PATH = tmp / f"{name}.db"
    A._state.update(status="not-started", users=0, old_cols=False, detail="", last_try=0.0)
    db.init_db()
    return db.get_conn()


def call(fn, conn, body, user_id=None):
    try:
        return 200, fn(conn, user_id, {}, body)
    except S.ApiError as e:
        return e.status, getattr(e, "message", str(e))


def health(conn):
    return S.h_health(conn, None, {}, {})["accounts"]


REG = {"display_name": "ดาว", "email": "dao@test.th", "password": "pass-1234", "consent": True}

print("เริ่มเซิร์ฟเวอร์ตอนตารางยังไม่มี")
fake.mode = "missing"
conn = restart("a")
check("health บอกยังไม่มีตาราง + รหัส error", health(conn) == "supabase-no-tables (รัน supabase_accounts.sql) [404 PGRST205]")
st, _ = call(S.h_register, conn, dict(REG))
check("ระหว่างนั้นยังสมัครได้ (เก็บในไฟล์)", st == 200)

print("ผู้ดูแลรัน SQL แล้ว (ไม่ได้กด Restart)")
fake.mode = "ok"
before = fake.calls
check("ยังไม่ครบ 1 นาที -> ยังไม่ลองใหม่ (ไม่ยิง Supabase ทุกครั้ง)", health(conn).startswith("supabase-no-tables") and fake.calls == before)
A._state["last_try"] -= A.RETRY_SECONDS + 1
check("ครบ 1 นาที -> เชื่อมได้เอง", health(conn) == "supabase")
check("บัญชีที่สมัครระหว่างรอ ถูกส่งขึ้น Supabase", any(r["email"] == "dao@test.th" for r in fake.t["app_users"].values()))
check("บัญชีนั้นมีรหัสกู้คืน (hash) ขึ้นไปด้วย", all(r.get("recovery_hash") for r in fake.t["app_users"].values()))
before = fake.calls
health(conn)
check("เชื่อมแล้ว health ไม่ยิง Supabase อีก", fake.calls == before)
conn.close()
conn = restart("b")
check("รีสตาร์ตแล้วบัญชียังอยู่", call(S.h_login, conn, {"email": "dao@test.th", "password": "pass-1234"})[0] == 200)
conn.close()

print("ไม่ได้ให้สิทธิ์ service_role")
fake.mode = "denied"
conn = restart("c")
check("health บอก supabase-error พร้อมรหัส 42501", health(conn) == "supabase-error [403 42501]")
fake.mode = "ok"
A._state["last_try"] = 0.0
st, _ = call(S.h_register, conn, dict(REG))
check("ให้สิทธิ์แล้ว สมัครอีเมลเดิมซ้ำ -> ดึงจาก Supabase ก่อน -> 409", st == 409 and A.mode() == "supabase")
conn.close()

print("ตารางรุ่น v63 (ยังไม่มีคอลัมน์ recovery_hash)")
fake.mode = "old_cols"
conn = restart("d")
check("health บอกให้รัน SQL อีกครั้ง พร้อมรหัส", health(conn) == "supabase-old-tables (รัน supabase_accounts.sql อีกครั้ง) [400 42703]")
st, out = call(S.h_register, conn, {**REG, "email": "new@test.th"})
uid = out["user"]["user_id"]
local_hash = conn.execute("SELECT recovery_hash FROM users WHERE user_id = ?", (uid,)).fetchone()[0]
check("ระหว่างนั้นสมัครได้ แต่ hash รหัสกู้คืนยังไม่ขึ้น Supabase", st == 200 and not fake.t["app_users"][uid].get("recovery_hash"))
fake.mode = "ok"
A._state["last_try"] = 0.0
check("รัน SQL แล้ว -> เชื่อมครบเอง", health(conn) == "supabase")
check("hash รหัสกู้คืนในไฟล์ไม่ถูกลบ และขึ้น Supabase แล้ว",
      conn.execute("SELECT recovery_hash FROM users WHERE user_id = ?", (uid,)).fetchone()[0] == local_hash
      and fake.t["app_users"][uid].get("recovery_hash") == local_hash)
conn.close()

print("ไม่ได้ตั้ง Supabase")
os.environ.pop("SUPABASE_URL")
conn = restart("e")
before = fake.calls
check("health = local และไม่ยิงเน็ต", health(conn) == "local" and fake.calls == before)
conn.close()

print("ไฟล์ SQL")
sql = (Path(__file__).resolve().parent.parent / "supabase_accounts.sql").read_text(encoding="utf-8")
check("มี grant ให้ service_role", "to service_role;" in sql)
check("ไม่ให้สิทธิ์ anon / authenticated", "to anon" not in sql and "to authenticated" not in sql)
check("มีสั่งโหลดรายชื่อตารางใหม่", "notify pgrst, 'reload schema'" in sql)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
