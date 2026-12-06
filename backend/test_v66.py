"""v66 ทดสอบ: ประวัติแชต ผลแบบประเมิน บันทึกความรู้สึก ปฏิทิน ไม่หายตอนรีสตาร์ต (Supabase จำลอง)
ไม่ต่อเน็ตจริง  รัน: python -m backend.test_v66"""
import json
import os
import tempfile
import urllib.parse
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"
os.environ["SUPABASE_SERVICE_KEY"] = "fake-key-for-tests"
for k in ("BREVO_API_KEY", "MAIL_FROM", "APP_BASE_URL", "RENDER_EXTERNAL_URL", "ACCOUNT_STORE", "GEMINI_API_KEY"):
    os.environ.pop(k, None)

from . import account_store as A  # noqa: E402
from . import data_store as D  # noqa: E402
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
    """PostgREST จำลอง: app_users/app_sessions/app_password_resets + app_rows (คีย์คู่ table_name,row_key)"""
    KEYS = {"app_users": ("user_id",), "app_sessions": ("token_hash",), "app_password_resets": ("token_hash",),
            "app_rows": ("table_name", "row_key")}

    def __init__(self):
        self.t = {k: {} for k in self.KEYS}
        self.rows_missing = False
        self.down = False
        self.reject = None  # ปฏิเสธแถวที่ data มีข้อความนี้ (จำลองแถวเสีย)
        self.posts = 0

    def __call__(self, method, path, body=None, prefer=None, timeout=10):
        table, _, query = path.partition("?")
        if self.down:
            raise A.StoreError(0, "timed out")
        if table == "app_rows" and self.rows_missing:
            raise A.StoreError(404, '{"code":"PGRST205","message":"Could not find the table"}')
        q = {k: urllib.parse.unquote(v) for k, v in (p.split("=", 1) for p in query.split("&") if "=" in p)}
        rows, key = self.t[table], self.KEYS[table]
        if method == "POST":
            items = body if isinstance(body, list) else [body]
            if self.reject and any(self.reject in json.dumps(i, ensure_ascii=False) for i in items):
                raise A.StoreError(400, '{"code":"22P02","message":"bad row"}')
            self.posts += 1
            for i in items:
                k = tuple(i[c] for c in key)
                rows[k] = {**rows.get(k, {}), **json.loads(json.dumps(i))}
            return None
        match = [r for r in rows.values() if all(
            (v == "is.null" and r.get(f) is None) or (v.startswith("eq.") and str(r.get(f)) == v[3:])
            for f, v in q.items() if f not in ("select", "order", "limit", "offset", "on_conflict"))]
        if method == "GET":
            return [dict(r) for r in match][int(q.get("offset", 0)):][:int(q.get("limit", 1000))]
        if method == "DELETE":
            for r in match:
                rows.pop(tuple(r[c] for c in key))
            return None
        if method == "PATCH":
            for r in match:
                r.update(body)
            return None


fake = Fake()
A._request = fake
D.ASYNC = False
tmp = Path(tempfile.mkdtemp())


def restart(name):
    db.DB_PATH = tmp / f"{name}.db"
    A._state.update(status="not-started", users=0, old_cols=False, detail="", last_try=0.0)
    D._state.update(status="not-started", rows=0, detail="", last_try=0.0)
    db.init_db()
    return db.get_conn()


def call(fn, conn, body, user_id=None, params=None):
    """เหมือน server: เรียก handler แล้วถ้ามีการแก้ข้อมูล ส่งขึ้น Supabase"""
    try:
        out = 200, fn(conn, user_id, params or {}, body)
    except S.ApiError as e:
        conn.rollback()
        out = e.status, getattr(e, "message", str(e))
    if conn.total_changes:
        D.notify()
    return out


def count(conn, sql, *a):
    return conn.execute(sql, a).fetchone()[0]


ANSWERS = [{"question_no": i, "option_value": 1} for i in range(1, 10)]

print("ใช้งานปกติ")
conn = restart("a")
check("health: data = supabase", S.h_health(conn, None, {}, {})["data"] == "supabase")
st, out = call(S.h_register, conn, {"display_name": "เมฆ", "email": "mek@test.th", "password": "pass-1234", "consent": True})
uid = out["user"]["user_id"]
st, a = call(S.h_submit_assessment, conn, {"answers": ANSWERS}, uid)
check("ทำแบบประเมินได้", st == 200)
st, c = call(S.h_create_conversation, conn, {}, uid)
cid = c["conversation_id"]
st, m = call(S.h_send_message, conn, {"content": "ช่วงนี้นอนไม่ค่อยหลับเลย"}, uid, {"id": cid})
check("ส่งแชตได้", st == 200)
st, j1 = call(S.h_create_journal, conn, {"mood": 4, "content": "วันนี้ดีขึ้นนิดนึง"}, uid)
st, j2 = call(S.h_create_journal, conn, {"mood": 2, "content": "จะลบอันนี้"}, uid)
st, _ = call(S.h_update_reminder, conn, {"interval_days": 7}, uid, {"kind": "journal"})
check("ตั้งปฏิทินได้", st == 200)
j2_id = j2.get("entry_id") or j2.get("id") or conn.execute("SELECT entry_id FROM journal_entries WHERE content = 'จะลบอันนี้'").fetchone()[0]
st, _ = call(S.h_delete_journal, conn, {}, uid, {"id": j2_id})
check("ลบบันทึกได้", st == 200)
tables = {k[0] for k in fake.t["app_rows"]}
check("ขึ้น Supabase ครบ: แบบประเมิน/คำตอบ/แชต/ข้อความ/บันทึก/ปฏิทิน",
      {"assessments", "assessment_answers", "chat_conversations", "chat_messages", "journal_entries", "reminder_schedules"} <= tables)
check("คิวว่างหลังส่ง", count(conn, "SELECT COUNT(*) FROM sync_queue") == 0)
check("บันทึกที่ลบ ถูกลบบน Supabase ด้วย", not any("จะลบอันนี้" in json.dumps(r["data"], ensure_ascii=False) for r in fake.t["app_rows"].values()))
check("แถวลูกรู้เจ้าของ (ข้อความแชต -> user_id)",
      all(r["user_id"] == uid for (t, _), r in fake.t["app_rows"].items() if t in ("chat_messages", "assessment_answers")))
before = {t: count(conn, f"SELECT COUNT(*) FROM {t}") for t in D.TABLES}
rem_before = conn.execute("SELECT interval_days FROM reminder_schedules WHERE user_id = ? AND kind = 'journal'", (uid,)).fetchone()[0]
conn.close()

print("รีสตาร์ต (ไฟล์ .db ถูกล้าง)")
conn = restart("b")
after = {t: count(conn, f"SELECT COUNT(*) FROM {t}") for t in D.TABLES}
check("ทุกตารางกลับมาครบเท่าเดิม", after == before)
check("ประวัติแชตกลับมา", S.h_list_messages(conn, uid, {"id": cid}, {}) and
      any("นอนไม่ค่อยหลับ" in (x.get("content") or "") for x in S.h_list_messages(conn, uid, {"id": cid}, {})))
lst = S.h_list_assessments(conn, uid, {}, {})
check("ผลแบบประเมินกลับมา (ไม่ต้องทำ 9Q ใหม่)", len(lst) == 1)
check("ค่าปฏิทินที่ตั้งเองกลับมา (ไม่ถูกค่าเริ่มต้นทับ)",
      conn.execute("SELECT interval_days FROM reminder_schedules WHERE user_id = ? AND kind = 'journal'", (uid,)).fetchone()[0] == rem_before == 7)
check("ดึงกลับแล้วคิวว่าง (ไม่ส่งซ้ำ)", count(conn, "SELECT COUNT(*) FROM sync_queue") == 0)
st, m2 = call(S.h_send_message, conn, {"content": "ขอบคุณนะ"}, uid, {"id": cid})
check("คุยต่อในห้องเดิมได้ เลขข้อความไม่ชนของเดิม", st == 200 and count(conn, "SELECT COUNT(*) FROM chat_messages") > after["chat_messages"])
conn.close()
conn = restart("c")
check("รีสตาร์ตอีกรอบ ข้อความใหม่ก็อยู่", any("ขอบคุณนะ" in (x.get("content") or "") for x in S.h_list_messages(conn, uid, {"id": cid}, {})))

print("Supabase ล่มชั่วคราว")
fake.down = True
st, _ = call(S.h_create_journal, conn, {"mood": 3, "content": "เขียนตอนเน็ตล่ม"}, uid)
check("ผู้ใช้ยังใช้งานได้ตามปกติ", st == 200)
check("ค้างในคิวรอส่ง", count(conn, "SELECT COUNT(*) FROM sync_queue") > 0 and "รอส่ง" in D.mode())
fake.down = False
D.notify()
check("กลับมาแล้วส่งที่ค้างได้", count(conn, "SELECT COUNT(*) FROM sync_queue") == 0
      and any("เขียนตอนเน็ตล่ม" in json.dumps(r["data"], ensure_ascii=False) for r in fake.t["app_rows"].values()))

print("แถวเสีย 1 แถว ไม่ทำให้คิวค้าง")
fake.reject = "แถวเสีย"
call(S.h_create_journal, conn, {"mood": 3, "content": "แถวเสีย"}, uid)
call(S.h_create_journal, conn, {"mood": 5, "content": "แถวดี"}, uid)
fake.reject = None
check("ข้ามแถวเสีย แถวอื่นส่งได้ คิวว่าง", count(conn, "SELECT COUNT(*) FROM sync_queue") == 0
      and any("แถวดี" in json.dumps(r["data"], ensure_ascii=False) for r in fake.t["app_rows"].values()))
conn.close()

print("ยังไม่มีตาราง app_rows (รัน SQL v65 อย่างเดียว)")
fake.rows_missing = True
conn = restart("d")
check("health บอก data ยังไม่มีตาราง แต่บัญชียังใช้ได้",
      D.mode().startswith("supabase-no-tables") and A.mode() == "supabase"
      and call(S.h_login, conn, {"email": "mek@test.th", "password": "pass-1234"})[0] == 200)
st, _ = call(S.h_create_journal, conn, {"mood": 4, "content": "เขียนก่อนมีตาราง"}, uid)
check("ระหว่างนั้นยังเขียนบันทึกได้", st == 200)
fake.rows_missing = False
D._state["last_try"] = 0.0
check("รัน SQL แล้ว เชื่อมเองไม่ต้อง Restart", S.h_health(conn, None, {}, {})["data"] == "supabase")
check("ข้อมูลที่เขียนระหว่างรอ ขึ้น Supabase แล้ว",
      any("เขียนก่อนมีตาราง" in json.dumps(r["data"], ensure_ascii=False) for r in fake.t["app_rows"].values()))
conn.close()

print("ไม่ได้ตั้ง Supabase")
os.environ.pop("SUPABASE_URL")
n = fake.posts
conn = restart("e")
st, out = call(S.h_register, conn, {"display_name": "ฝน", "email": "fon@test.th", "password": "pass-1234", "consent": True})
call(S.h_create_journal, conn, {"mood": 4, "content": "local"}, out["user"]["user_id"])
check("health data = local และไม่ส่งอะไรออกไป", D.mode() == "local" and fake.posts == n)
conn.close()
os.environ["SUPABASE_URL"] = "https://fake.supabase.test"

print("ไฟล์ SQL / server")
root = Path(__file__).resolve().parent.parent
sql = (root / "supabase_accounts.sql").read_text(encoding="utf-8")
check("SQL มีตาราง app_rows + RLS + grant service_role",
      "create table if not exists app_rows" in sql and "alter table app_rows enable row level security" in sql
      and "app_rows to service_role" in sql and "to anon" not in sql)
src = (root / "backend" / "server.py").read_text(encoding="utf-8")
check("server ส่งข้อมูลหลังทุกคำขอที่แก้ข้อมูล", "data_store.notify()" in src and "conn.total_changes" in src)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
