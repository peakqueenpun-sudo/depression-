"""v37 ทดสอบลืมรหัสผ่าน / ตั้งรหัสใหม่ / ผู้ดูแลรีเซ็ต / เปลี่ยนรหัส: python -m backend.test_auth"""
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from . import password_reset as pr
from .db import SCHEMA, _migrate_existing_db
from .security import create_session, hash_password, verify_password

ok = True


def check(name, cond):
    global ok
    print(("  ✓ " if cond else "  ✗ ") + name)
    ok = ok and cond


def raises(fn, status):
    try:
        fn()
    except pr.ResetError as e:
        return e.status == status
    return False


for k in ("BREVO_API_KEY", "MAIL_FROM", "APP_BASE_URL", "RENDER_EXTERNAL_URL"):
    os.environ.pop(k, None)
conn = sqlite3.connect(":memory:")
conn.row_factory = sqlite3.Row
conn.executescript(SCHEMA)
_migrate_existing_db(conn)
conn.execute("INSERT INTO users (user_id, display_name, email, password_hash, created_at, updated_at) VALUES ('u1', 'มายด์', 'mind@test.th', ?, 'x', 'x')",
             (hash_password("old-pass-1"),))
create_session(conn, "u1")
sent = []
send = lambda to, name, link: sent.append((to, name, link))
tok = lambda i=-1: sent[i][2].split("?reset=")[1]

print("ตั้งค่าการส่งอีเมล")
check("ยังไม่ตั้งค่า -> ปิด", not pr.email_enabled())
r = pr.request_reset(conn, "mind@test.th")
check("ยังไม่ตั้งค่า -> บอกให้ติดต่อผู้ดูแล ไม่สร้างลิงก์", "ติดต่อ" in r["message"] and conn.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0] == 0)
os.environ.update(BREVO_API_KEY="xkeysib-test", MAIL_FROM="dev@gmail.com", APP_BASE_URL="https://psynest.onrender.com/")
check("ตั้งครบ -> เปิด", pr.email_enabled() and pr.base_url() == "https://psynest.onrender.com")
os.environ["APP_BASE_URL"] = "http://evil.example"
check("ลิงก์ที่ไม่ใช่ https -> ไม่ใช้", pr.base_url() == "")
os.environ["APP_BASE_URL"] = "https://psynest.onrender.com"
os.environ["BREVO_API_KEY"] = "คีย์จากขั้นที่ 3"
check("คีย์เป็นข้อความตัวอย่างภาษาไทย -> ปิด (กันข้อผิดพลาด latin-1)", not pr.email_enabled())
os.environ["BREVO_API_KEY"] = "xkeysib-test"

print("ขอลิงก์")
r1 = pr.request_reset(conn, "  MIND@test.th ", send=send)
r2 = pr.request_reset(conn, "nobody@test.th", send=send)
check("ข้อความเหมือนกันไม่ว่าอีเมลมีหรือไม่", r1["message"] == r2["message"])
check("ส่งอีเมลเฉพาะบัญชีที่มีจริง 1 ฉบับ", len(sent) == 1 and sent[0][0] == "mind@test.th")
token = tok()
check("ลิงก์มาจาก APP_BASE_URL", sent[0][2].startswith("https://psynest.onrender.com/?reset="))
check("ฐานข้อมูลเก็บแค่ hash ไม่เก็บ token", conn.execute("SELECT COUNT(*) FROM password_resets WHERE token_hash = ?", (token,)).fetchone()[0] == 0)

print("ตั้งรหัสใหม่")
check("รหัสสั้นเกิน -> ไม่ได้", raises(lambda: pr.complete_reset(conn, token, "short"), 400))
check("token มั่ว -> ไม่ได้", raises(lambda: pr.complete_reset(conn, "x" * 43, "new-pass-123"), 400))
pr.complete_reset(conn, token, "new-pass-123")
pw = conn.execute("SELECT password_hash FROM users WHERE user_id='u1'").fetchone()[0]
check("รหัสใหม่ใช้ได้ รหัสเก่าใช้ไม่ได้", verify_password("new-pass-123", pw) and not verify_password("old-pass-1", pw))
check("ทุกเครื่องถูกออกจากระบบ", conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id='u1'").fetchone()[0] == 0)
check("ลิงก์ใช้ซ้ำไม่ได้", raises(lambda: pr.complete_reset(conn, token, "again-pass-123"), 400))

print("ลิงก์หมดอายุ / ขอซ้ำ")
pr._requests.clear(); pr._global.clear(); sent.clear()
pr.request_reset(conn, "mind@test.th", send=send)
t2 = tok()
past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
conn.execute("UPDATE password_resets SET expires_at = ? WHERE token_hash = ?", (past, pr._hash(t2)))
check("หมดอายุ -> ไม่ได้", raises(lambda: pr.complete_reset(conn, t2, "new-pass-456"), 400))
pr.request_reset(conn, "mind@test.th", send=send)
pr.request_reset(conn, "mind@test.th", send=send)
t3, t4 = tok(-2), tok(-1)
check("ขอลิงก์ใหม่ -> ลิงก์เก่าใช้ไม่ได้", raises(lambda: pr.complete_reset(conn, t3, "new-pass-456"), 400))
n = len(sent)
pr.request_reset(conn, "mind@test.th", send=send)
check("ขอเกิน 3 ครั้งต่อชั่วโมง -> ไม่ส่งเพิ่ม", len(sent) == n)

print("ผู้ดูแลรีเซ็ต + บังคับเปลี่ยนรหัส")
check("อีเมลไม่มีในระบบ -> 404", raises(lambda: pr.admin_reset(conn, "nobody@test.th"), 404))
create_session(conn, "u1")
temp = pr.admin_reset(conn, "Mind@Test.th")["temp_password"]
row = conn.execute("SELECT password_hash, must_change_password FROM users WHERE user_id='u1'").fetchone()
check("ได้รหัสชั่วคราว 10 ตัว ใช้เข้าได้", len(temp) == 10 and verify_password(temp, row[0]))
check("ต้องเปลี่ยนรหัสตอนเข้าสู่ระบบ", row[1] == 1)
check("ลิงก์อีเมลที่ค้างอยู่ใช้ไม่ได้แล้ว", raises(lambda: pr.complete_reset(conn, t4, "new-pass-789"), 400))
check("ใส่รหัสปัจจุบันผิด -> ไม่ได้", raises(lambda: pr.change_password(conn, "u1", "wrong", "brand-new-1"), 400))
check("รหัสใหม่ซ้ำรหัสเดิม -> ไม่ได้", raises(lambda: pr.change_password(conn, "u1", temp, temp), 400))
pr.change_password(conn, "u1", temp, "brand-new-1")
row = conn.execute("SELECT password_hash, must_change_password FROM users WHERE user_id='u1'").fetchone()
check("เปลี่ยนแล้ว ไม่ต้องเปลี่ยนอีก", verify_password("brand-new-1", row[0]) and row[1] == 0)

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
