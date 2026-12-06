"""v68 ทดสอบ: ผู้ใช้ลบบัญชีและข้อมูลของตัวเอง (ในไฟล์ + Supabase จำลอง + ข้อมูลวิจัย)
ไม่ต่อเน็ตจริง  รัน: python -m backend.test_v68"""
import json
import os
import tempfile
import urllib.parse
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"
os.environ["SUPABASE_SERVICE_KEY"] = "fake-key-for-tests"
os.environ["RESEARCH_SALT"] = "test-salt"
for k in ("BREVO_API_KEY", "MAIL_FROM", "ACCOUNT_STORE", "DATA_STORE", "GEMINI_API_KEY", "LLM_FALLBACK"):
    os.environ.pop(k, None)

from . import account_store as A  # noqa: E402
from . import data_store as D  # noqa: E402
from . import db, research_log  # noqa: E402
from . import server as S  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


class Fake:
    KEYS = {"app_users": ("user_id",), "app_sessions": ("token_hash",), "app_password_resets": ("token_hash",),
            "app_rows": ("table_name", "row_key"), "research_chat": ("id",), "research_assessment": ("id",),
            "research_rating": ("id",), "research_journal": ("id",)}

    def __init__(self):
        self.t = {k: {} for k in self.KEYS}
        self.down = False
        self.research_denied = False
        self.deletes = 0

    def __call__(self, method, path, body=None, prefer=None, timeout=10):
        if self.down:
            raise A.StoreError(0, "timed out")
        table, _, query = path.partition("?")
        if table.startswith("research_") and self.research_denied and method == "DELETE":
            raise A.StoreError(403, '{"code":"42501"}')
        q = {k: urllib.parse.unquote(v) for k, v in (p.split("=", 1) for p in query.split("&") if "=" in p)}
        rows, key = self.t[table], self.KEYS[table]
        if method == "POST":
            for i in (body if isinstance(body, list) else [body]):
                rows[tuple(i[c] for c in key)] = {**rows.get(tuple(i[c] for c in key), {}), **json.loads(json.dumps(i))}
            return None
        match = [(k, r) for k, r in rows.items() if all(
            (v == "is.null" and r.get(f) is None) or (v.startswith("eq.") and str(r.get(f)) == v[3:])
            for f, v in q.items() if f not in ("select", "order", "limit", "offset", "on_conflict"))]
        if method == "GET":
            return [dict(r) for _, r in match][int(q.get("offset", 0)):][:int(q.get("limit", 1000))]
        if method == "DELETE":
            self.deletes += 1
            for k, _ in match:
                rows.pop(k)
                if table == "app_users":  # on delete cascade
                    for t in ("app_sessions", "app_password_resets"):
                        for kk in [kk for kk, rr in self.t[t].items() if rr["user_id"] == k[0]]:
                            self.t[t].pop(kk)
            return None
        if method == "PATCH":
            for _, r in match:
                r.update(body)


fake = Fake()
A._request = fake
D.ASYNC = False
research_log.flush = lambda timeout=5.0: None
tmp = Path(tempfile.mkdtemp())


def restart(name):
    db.DB_PATH = tmp / f"{name}.db"
    A._state.update(status="not-started", users=0, old_cols=False, detail="", last_try=0.0)
    D._state.update(status="not-started", rows=0, detail="", last_try=0.0)
    db.init_db()
    return db.get_conn()


def call(fn, conn, body, user_id=None, params=None):
    try:
        out = 200, fn(conn, user_id, params or {}, body)
    except S.ApiError as e:
        conn.rollback()
        out = e.status, e.message
    if conn.total_changes:
        D.notify()
    return out


def make_user(conn, email):
    st, out = call(S.h_register, conn, {"display_name": "ผู้ใช้", "email": email, "password": "pass-1234", "consent": True})
    uid = out["user"]["user_id"]
    call(S.h_submit_assessment, conn, {"answers": [{"question_no": i, "option_value": 1} for i in range(1, 10)]}, uid)
    cid = call(S.h_create_conversation, conn, {}, uid)[1]["conversation_id"]
    call(S.h_send_message, conn, {"content": "เหนื่อยกับการเรียนมาก"}, uid, {"id": cid})
    call(S.h_create_journal, conn, {"mood": 3, "content": "บันทึกของ " + email}, uid)
    p = research_log.pid(uid)
    for t in research_log.TABLES:
        fake.t[t][(f"{t}-{email}",)] = {"id": f"{t}-{email}", "participant": p}
    return uid, out["token"]


def local_rows(conn, uid):
    n = 0
    for t in ("sessions", "assessments", "chat_conversations", "journal_entries", "notification_preferences",
              "reminder_schedules", "consent_logs"):
        n += conn.execute(f"SELECT COUNT(*) FROM {t} WHERE user_id = ?", (uid,)).fetchone()[0]
    return n


def remote_rows(uid):
    return sum(1 for r in fake.t["app_rows"].values() if r["user_id"] == uid) + (1 if (uid,) in fake.t["app_users"] else 0)


def research_rows(uid):
    p = research_log.pid(uid)
    return sum(1 for t in research_log.TABLES for r in fake.t[t].values() if r["participant"] == p)


conn = restart("a")
me, token = make_user(conn, "me@test.th")
other, other_token = make_user(conn, "other@test.th")
check("เตรียม: มีข้อมูลทั้งในไฟล์ Supabase และข้อมูลวิจัย", local_rows(conn, me) > 5 and remote_rows(me) > 5 and research_rows(me) == 4)

print("ยืนยันไม่ถูก -> ไม่ลบ")
st, msg = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบ"}, me)
check("พิมพ์คำยืนยันผิด -> 400", st == 400 and "ลบบัญชี" in msg)
st, msg = call(S.h_delete_me, conn, {"password": "wrong-pass", "confirm": "ลบบัญชี"}, me)
check("รหัสผ่านผิด -> 400", st == 400 and "รหัสผ่าน" in msg)
check("ยังไม่ถูกลบอะไร", local_rows(conn, me) > 5 and remote_rows(me) > 5 and research_rows(me) == 4)

print("Supabase ล่มตอนลบ")
fake.down = True
st, msg = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบบัญชี"}, me)
fake.down = False
check("503 และยังไม่ลบอะไรเลย (ไม่เกิดลบครึ่งๆ กลางๆ)", st == 503 and local_rows(conn, me) > 5 and remote_rows(me) > 5)

print("ลบสำเร็จ")
before_other = (local_rows(conn, other), remote_rows(other), research_rows(other))
n_del = fake.deletes
st, out = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": " ลบบัญชี "}, me)
check("ลบได้", st == 200 and out["research_deleted"] is True)
check("ในไฟล์ไม่เหลือข้อมูลของผู้ใช้", local_rows(conn, me) == 0
      and not conn.execute("SELECT 1 FROM users WHERE user_id = ?", (me,)).fetchone()
      and conn.execute("SELECT COUNT(*) FROM chat_messages WHERE conversation_id NOT IN (SELECT conversation_id FROM chat_conversations)").fetchone()[0] == 0)
check("บน Supabase ไม่เหลือบัญชี/ข้อมูล/การล็อกอินค้าง", remote_rows(me) == 0
      and not any(r["user_id"] == me for r in fake.t["app_sessions"].values()))
check("ข้อมูลวิจัยของผู้ใช้ถูกลบ", research_rows(me) == 0)
check("ไม่ส่งคำสั่งลบทีละแถว (คิวว่าง)", conn.execute("SELECT COUNT(*) FROM sync_queue").fetchone()[0] == 0 and fake.deletes - n_del <= 8)
check("ข้อมูลผู้ใช้คนอื่นไม่ถูกแตะ", (local_rows(conn, other), remote_rows(other), research_rows(other)) == before_other)
check("token เดิมใช้ไม่ได้แล้ว", S.get_user_id_from_token(conn, token) is None)
check("อีเมลนี้สมัครใหม่ได้", call(S.h_register, conn, {"display_name": "ใหม่", "email": "me@test.th", "password": "pass-5678", "consent": True})[0] == 200)
conn.close()

print("รีสตาร์ตแล้วบัญชีเก่าไม่กลับมา")
conn = restart("b")
check("ข้อมูลเก่าไม่กลับมา (มีแค่บัญชีที่สมัครใหม่)", local_rows(conn, me) == 0
      and conn.execute("SELECT COUNT(*) FROM journal_entries WHERE content = 'บันทึกของ me@test.th'").fetchone()[0] == 0)
check("บัญชีคนอื่นยังอยู่", call(S.h_login, conn, {"email": "other@test.th", "password": "pass-1234"})[0] == 200)

print("ไม่ติ๊กลบข้อมูลวิจัย / ลบข้อมูลวิจัยไม่สำเร็จ")
u2, _ = make_user(conn, "keep@test.th")
st, out = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบบัญชี", "delete_research": False}, u2)
check("ไม่ติ๊ก -> ลบบัญชี แต่เก็บข้อมูลวิจัยไว้", st == 200 and remote_rows(u2) == 0 and research_rows(u2) == 4)
u3, _ = make_user(conn, "deny@test.th")
fake.research_denied = True
st, out = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบบัญชี"}, u3)
fake.research_denied = False
check("ลบข้อมูลวิจัยไม่ได้ -> บัญชียังถูกลบ และบอกให้ติดต่อผู้พัฒนา",
      st == 200 and out["research_deleted"] is False and "ติดต่อผู้พัฒนา" in out["message"] and remote_rows(u3) == 0)
u5, _ = make_user(conn, "nojournal@test.th")



def no_journal(method, path, body=None, prefer=None, timeout=10):
    if path.startswith("research_journal"):
        raise A.StoreError(404, '{"code":"PGRST205","message":"Could not find the table public.research_journal"}')
    return fake(method, path, body, prefer, timeout)


A._request = no_journal
st, out = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบบัญชี"}, u5)
A._request = fake
check("ไม่มีตาราง research_journal บน Supabase -> ถือว่าลบครบ", st == 200 and out["research_deleted"] is True)
conn.close()

print("ไม่ได้ตั้ง Supabase (เก็บในไฟล์อย่างเดียว)")
os.environ.pop("SUPABASE_URL")
conn = restart("c")
st, out = call(S.h_register, conn, {"display_name": "ฟ้า", "email": "l@test.th", "password": "pass-1234", "consent": True})
u4 = out["user"]["user_id"]
conn.execute("INSERT INTO research_logs (table_name, row_json, created_at) VALUES ('research_chat', ?, 'x')",
             (json.dumps({"participant": research_log.pid(u4), "text": "hi"}),))
conn.commit()
st, out = call(S.h_delete_me, conn, {"password": "pass-1234", "confirm": "ลบบัญชี"}, u4)
check("ลบได้ และลบข้อมูลวิจัยในไฟล์ด้วย", st == 200 and local_rows(conn, u4) == 0
      and conn.execute("SELECT COUNT(*) FROM research_logs").fetchone()[0] == 0)
conn.close()

print("หน้าเว็บ")
js = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
check("หน้าตั้งค่ามีปุ่มลบบัญชี + ช่องรหัสผ่าน + พิมพ์ยืนยัน", 'id="delete-open"' in js and 'id="delete-pw"' in js
      and 'id="delete-confirm"' in js and '"/users/me/delete"' in js)
check("ติ๊กลบข้อมูลวิจัยไว้เป็นค่าเริ่มต้น", 'id="delete-research" checked' in js)
check("ลบแล้วออกจากระบบ", "logout();\n    } catch (ex) { err.textContent" in js)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
