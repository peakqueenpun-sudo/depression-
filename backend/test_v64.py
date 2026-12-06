"""v64 ทดสอบ: รหัสกู้คืน (ลืมรหัสผ่านโดยไม่ต้องใช้อีเมล) + ผู้ดูแลรีเซ็ต
ไม่ต่อเน็ตจริง: ใช้ Supabase จำลองจาก test_v63  รัน: python -m backend.test_v64"""
import os
import re
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"
os.environ["SUPABASE_SERVICE_KEY"] = "fake-key-for-tests"
os.environ["DATA_STORE"] = "off"  # v66 ทดสอบเฉพาะบัญชี (ข้อมูลอื่นทดสอบใน test_v66)
for k in ("BREVO_API_KEY", "MAIL_FROM", "APP_BASE_URL", "RENDER_EXTERNAL_URL", "ACCOUNT_STORE"):
    os.environ.pop(k, None)

import tempfile  # noqa: E402

from . import account_store as A  # noqa: E402
from . import db, password_reset as P  # noqa: E402
from . import server as S  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


class Fake:
    """Supabase จำลองแบบย่อ (upsert/GET/DELETE/PATCH) old_cols=True = ตารางรุ่น v63 ไม่มี recovery_hash"""
    def __init__(self):
        self.t = {"app_users": {}, "app_sessions": {}, "app_password_resets": {}}
        self.old_cols = False

    def __call__(self, method, path, body=None, prefer=None, timeout=10):
        table, _, query = path.partition("?")
        q = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        if self.old_cols and (("recovery_hash" in q.get("select", "")) or (body and "recovery_hash" in body)):
            raise A.StoreError(400, '{"code":"42703","message":"column app_users.recovery_hash does not exist"}')
        rows = self.t[table]
        key = "user_id" if table == "app_users" else "token_hash"
        if method == "POST":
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
    A._state.update(status="not-started", users=0, old_cols=False)
    db.init_db()
    return db.get_conn()


def call(fn, conn, body, user_id=None):
    try:
        return 200, fn(conn, user_id, {}, body)
    except S.ApiError as e:
        return e.status, getattr(e, "message", str(e))


CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
REG = {"display_name": "ฟ้า", "email": "Fah@Test.th", "password": "pass-1234", "consent": True}

print("สมัคร -> ได้รหัสกู้คืน")
conn = restart("a")
st, out = call(S.h_register, conn, dict(REG))
code = out.get("recovery_code", "")
uid = out["user"]["user_id"]
check("สมัครได้ และได้รหัสกู้คืนรูปแบบ XXXX-XXXX-XXXX", st == 200 and CODE_RE.match(code))
stored = conn.execute("SELECT recovery_hash FROM users WHERE user_id = ?", (uid,)).fetchone()[0]
check("เก็บแค่ hash ไม่เก็บรหัสจริง (ทั้ง .db และ Supabase)",
      stored and code.replace("-", "") not in stored and code.replace("-", "") not in str(fake.t))
check("hash ไปอยู่บน Supabase ด้วย", fake.t["app_users"][uid].get("recovery_hash") == stored)
check("/users/me บอกว่ามีรหัสกู้คืน", S.h_get_me(conn, uid, {}, {})["has_recovery_code"] is True)
conn.close()

print("รีสตาร์ต -> ลืมรหัสผ่าน -> ใช้รหัสกู้คืน")
conn = restart("b")
st, msg = call(S.h_recover, conn, {"email": "fah@test.th", "code": "AAAA-BBBB-CCCC", "password": "new-pass-11"})
check("รหัสกู้คืนผิด -> 400", st == 400 and "รหัสกู้คืน" in msg)
st, _ = call(S.h_recover, conn, {"email": "nobody@test.th", "code": code, "password": "new-pass-11"})
check("อีเมลไม่มีในระบบ -> ข้อความเดียวกัน (400)", st == 400)
st, _ = call(S.h_recover, conn, {"email": "fah@test.th", "code": code, "password": "short"})
check("รหัสใหม่สั้นเกิน -> 400", st == 400)
token_old = S.create_session(conn, uid, 30)
conn.commit()
messy = " " + code.lower().replace("-", " ") + " "
st, out = call(S.h_recover, conn, {"email": "FAH@test.th", "code": messy, "password": "new-pass-11"})
check("รหัสกู้คืนถูก (พิมพ์เล็ก/มีเว้นวรรค) -> ตั้งรหัสใหม่ได้", st == 200)
code2 = out.get("recovery_code", "") if st == 200 else ""
check("ได้รหัสกู้คืนชุดใหม่ที่ไม่ซ้ำเดิม", CODE_RE.match(code2) and code2 != code)
check("เครื่องที่ล็อกอินค้างไว้ถูกออกจากระบบ", S.get_user_id_from_token(conn, token_old) is None)
check("รหัสเก่าใช้ไม่ได้ รหัสใหม่ใช้ได้",
      call(S.h_login, conn, {"email": "fah@test.th", "password": "pass-1234"})[0] == 401
      and call(S.h_login, conn, {"email": "fah@test.th", "password": "new-pass-11"})[0] == 200)
st, _ = call(S.h_recover, conn, {"email": "fah@test.th", "code": code, "password": "again-pass-1"})
check("รหัสกู้คืนชุดเดิมใช้ซ้ำไม่ได้", st == 400)
conn.close()
conn = restart("c")
check("รีสตาร์ตอีกรอบ รหัสใหม่ยังอยู่", call(S.h_login, conn, {"email": "fah@test.th", "password": "new-pass-11"})[0] == 200)
st, _ = call(S.h_recover, conn, {"email": "fah@test.th", "code": code2, "password": "third-pass-1"})
check("รหัสกู้คืนชุดใหม่ใช้ได้หลังรีสตาร์ต", st == 200)

print("ลองผิดหลายครั้ง")
P._recover_tries.clear()
P._global.clear()
codes = [call(S.h_recover, conn, {"email": "fah@test.th", "code": "AAAA-AAAA-AAAA", "password": "xx-pass-123"})[0] for _ in range(6)]
check("ผิด 5 ครั้งแล้วครั้งที่ 6 ถูกล็อก (429)", codes[:5] == [400] * 5 and codes[5] == 429)
P._recover_tries.clear()
P._global.clear()

print("หน้าตั้งค่า: สร้างรหัสกู้คืนชุดใหม่")
st, _ = call(S.h_new_recovery_code, conn, {"current_password": "wrong-pass"}, uid)
check("ต้องใส่รหัสผ่านปัจจุบันถูก", st == 400)
st, out = call(S.h_new_recovery_code, conn, {"current_password": "third-pass-1"}, uid)
code3 = out.get("recovery_code", "") if st == 200 else ""
check("สร้างชุดใหม่ได้", CODE_RE.match(code3))
check("ชุดใหม่ใช้ได้", call(S.h_recover, conn, {"email": "fah@test.th", "code": code3, "password": "fourth-pass-1"})[0] == 200)

print("ผู้ดูแลรีเซ็ต (กรณีไม่มีรหัสกู้คืน)")
conn.execute("UPDATE users SET recovery_hash = NULL WHERE user_id = ?", (uid,))
conn.commit()
check("บัญชีไม่มีรหัสกู้คืน -> ใช้หน้าลืมรหัสไม่ได้", call(S.h_recover, conn, {"email": "fah@test.th", "code": code3, "password": "x-pass-1234"})[0] == 400)
check("login บอกว่ายังไม่มีรหัสกู้คืน", call(S.h_login, conn, {"email": "fah@test.th", "password": "fourth-pass-1"})[1]["user"]["has_recovery_code"] is False)
out = S.h_admin_reset_password(conn, None, {}, {"email": "fah@test.th"})
st, lo = call(S.h_login, conn, {"email": "fah@test.th", "password": out["temp_password"]})
check("ผู้ดูแลรีเซ็ตได้ -> เข้าด้วยรหัสชั่วคราว และต้องเปลี่ยนรหัส", st == 200 and lo["user"]["must_change_password"] is True)
conn.close()

print("ตาราง Supabase ยังเป็นรุ่น v63 (ยังไม่ได้รัน SQL ใหม่)")
fake.old_cols = True
conn = restart("d")
check("health บอกให้รัน SQL อีกครั้ง", A.mode().startswith("supabase-old-tables"))
check("บัญชีเดิมยังดึงกลับมาได้", conn.execute("SELECT COUNT(*) FROM users WHERE email = 'fah@test.th'").fetchone()[0] == 1)
st, out = call(S.h_register, conn, {**REG, "email": "old@test.th"})
check("ยังสมัครได้ (ไม่ส่งคอลัมน์ใหม่ไป Supabase)", st == 200 and out.get("recovery_code"))
conn.close()
fake.old_cols = False

print("หน้าเว็บ")
js = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
check("หลังสมัครแสดงรหัสกู้คืนและต้องติ๊กยืนยัน", 'navigate("recoverycode")' in js and 'id="recovery-ack"' in js)
check("หน้าลืมรหัสใช้รหัสกู้คืน", '"/auth/recover"' in js and 'id="recover-code"' in js)
check("หน้าตั้งค่าสร้างรหัสกู้คืนใหม่ได้", '"/auth/recovery-code"' in js)
check("ไม่เก็บรหัสกู้คืนใน localStorage", not re.search(r"localStorage\.setItem\([^)]*recover", js, re.I))
sql = (Path(__file__).resolve().parent.parent / "supabase_accounts.sql").read_text(encoding="utf-8")
check("SQL มีคอลัมน์ใหม่ + alter สำหรับตารางเก่า", "add column if not exists recovery_hash" in sql)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
