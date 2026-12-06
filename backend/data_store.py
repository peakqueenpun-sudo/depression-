"""v66 เก็บข้อมูลผู้ใช้ถาวรบน Supabase (ประวัติแชต ผลแบบประเมิน บันทึกความรู้สึก ปฏิทิน ฯลฯ)

ปัญหาเดิม: v63-65 บัญชีไม่หายแล้ว แต่ข้อมูลอื่นยังอยู่ในไฟล์ depression_app.db ซึ่ง Render แบบฟรีล้างทุกครั้ง
ที่ deploy / รีสตาร์ต / หลับแล้วตื่น -> ล็อกอินกลับมาแล้วประวัติหาย ต้องทำ 9Q ใหม่

วิธีทำ (ไม่ต้องแก้โค้ดทุกจุดที่เขียนข้อมูล)
  1) ทุกตารางในรายการ TABLES มี trigger ของ SQLite จดว่าแถวไหนถูกเพิ่ม/แก้/ลบ ลงตาราง sync_queue
  2) หลังแต่ละคำขอที่แก้ข้อมูล เธรดเบื้องหลังส่งแถวเหล่านั้นไปตาราง app_rows บน Supabase (1 แถว = 1 แถวในแอป เก็บเป็น JSON)
  3) ตอนเซิร์ฟเวอร์เริ่ม (หลังดึงบัญชี) ดึง app_rows กลับมาใส่ไฟล์ .db

ตั้งค่า: ใช้ SUPABASE_URL + SUPABASE_SERVICE_KEY ชุดเดิม และรัน supabase_accounts.sql (มีตาราง app_rows) ใน SQL Editor
  ถ้ายังไม่มีตาราง app_rows แอปยังทำงานได้ (บัญชียังถาวร) แต่ข้อมูลอื่นหายตอนรีสตาร์ต และ /api/health บอกไว้ที่ "data"
  ปิดได้ด้วย DATA_STORE=off (เฉพาะข้อมูล) หรือ ACCOUNT_STORE=off (ปิดทั้งบัญชีและข้อมูล)

ความปลอดภัย: app_rows เปิด Row Level Security ไม่มี policy และให้สิทธิ์เฉพาะ service_role = คนทั่วไปอ่านไม่ได้
  ข้อมูลวิจัย (research_*) แยกเก็บแบบลบข้อมูลระบุตัวตนแล้วเหมือนเดิม ไม่เกี่ยวกับไฟล์นี้
"""
import json
import os
import threading
import time
import urllib.parse

from . import account_store as A
from .security import now_iso

# เรียงจากตารางแม่ไปตารางลูก (ตอนดึงกลับต้องใส่แม่ก่อน ไม่อย่างนั้นติด foreign key)
TABLES = (
    "notification_preferences", "reminder_schedules", "consent_logs",
    "assessments", "assessment_answers", "ai_analyses",
    "chat_conversations", "chat_messages", "chat_analytics_logs", "chat_satisfaction_ratings",
    "emergency_referrals", "notifications", "journal_entries",
)
# ตารางลูกที่ไม่มี user_id ในตัว -> หาเจ้าของจากตารางแม่ (ไว้ใช้ลบข้อมูลตามผู้ใช้บน Supabase)
OWNER = {
    "assessment_answers": ("assessment_id", "assessments"),
    "ai_analyses": ("assessment_id", "assessments"),
    "chat_messages": ("conversation_id", "chat_conversations"),
    "chat_analytics_logs": ("conversation_id", "chat_conversations"),
}
# ตารางที่มีตารางอื่นอ้างถึง: ตอนดึงกลับห้ามใช้ REPLACE (จะลบแถวลูกตาม ON DELETE CASCADE)
PARENTS = {"assessments", "chat_conversations", "chat_messages"}
BATCH = 200
PAGE = 1000
RETRY_SECONDS = 60
ASYNC = True  # ทดสอบตั้งเป็น False ให้ส่งทันทีในเธรดเดียวกัน
_state = {"status": "not-started", "rows": 0, "detail": "", "last_try": 0.0, "pending_full": False}
_event = threading.Event()
_flush_lock = threading.Lock()
_worker = None


def _pk(conn, table: str) -> list[str]:
    cols = sorted((r[5], r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall() if r[5] > 0)
    return [c for _, c in cols]


def _cols(conn, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]


# ---------------------------------------------------------------------
# trigger จดการเปลี่ยนแปลง
# ---------------------------------------------------------------------
def install(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS sync_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT, table_name TEXT NOT NULL, row_key TEXT NOT NULL)""")
    for t in TABLES:
        pk = _pk(conn, t)
        for op, ref in (("insert", "NEW"), ("update", "NEW"), ("delete", "OLD")):
            key = "json_array(" + ", ".join(f"{ref}.{c}" for c in pk) + ")"
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS sync_{t}_{op} AFTER {op.upper()} ON {t} "
                         f"BEGIN INSERT INTO sync_queue (table_name, row_key) VALUES ('{t}', {key}); END")


def _row(conn, table: str, key: str):
    pk = _pk(conn, table)
    vals = json.loads(key)
    return conn.execute(f"SELECT * FROM {table} WHERE " + " AND ".join(f"{c} = ?" for c in pk), vals).fetchone()


def _owner(conn, table: str, data: dict):
    if "user_id" in data:
        return data["user_id"]
    if table in OWNER:
        col, parent = OWNER[table]
        pcol = _pk(conn, parent)[0]
        r = conn.execute(f"SELECT user_id FROM {parent} WHERE {pcol} = ?", (data.get(col),)).fetchone()
        return r[0] if r else None
    return None


# ---------------------------------------------------------------------
# สถานะ
# ---------------------------------------------------------------------
def configured() -> bool:
    """ปิดเฉพาะส่วนนี้ได้ด้วย DATA_STORE=off (บัญชียังเก็บบน Supabase ตามเดิม)"""
    return A.configured() and os.environ.get("DATA_STORE", "").strip().lower() != "off"


def enabled() -> bool:
    return configured() and _state["status"] == "ok"


def mode() -> str:
    if not configured():
        return "local"
    base = {"ok": "supabase", "no-tables": "supabase-no-tables (รัน supabase_accounts.sql อีกครั้ง)",
            "error": "supabase-error", "waiting": "supabase-waiting (รอที่เก็บบัญชี)"}.get(_state["status"], "supabase-starting")
    if _state["status"] in ("no-tables", "error") and _state["detail"]:
        base += f" [{_state['detail']}]"
    if _state["status"] == "ok":
        try:
            from . import db
            c = db.get_conn()
            try:
                n = c.execute("SELECT COUNT(*) FROM sync_queue").fetchone()[0]
            finally:
                c.close()
            if n:
                base += f" (รอส่ง {n})"
        except Exception:  # noqa: BLE001
            pass
    return base


# ---------------------------------------------------------------------
# ส่งขึ้น Supabase
# ---------------------------------------------------------------------
def flush(conn) -> int:
    """ส่งการเปลี่ยนแปลงที่ค้างใน sync_queue ล้มเหลว -> เก็บคิวไว้ลองรอบหน้า คืนจำนวนแถวที่ส่ง"""
    if not enabled():
        return 0
    with _flush_lock:
        sent = 0
        while True:
            q = conn.execute("SELECT id, table_name, row_key FROM sync_queue ORDER BY id LIMIT ?", (BATCH,)).fetchall()
            if not q:
                return sent
            latest = {}
            for qid, t, k in q:
                latest[(t, k)] = qid
            ups, dels = [], []
            ts = now_iso()
            for (t, k) in latest:
                r = _row(conn, t, k)
                if r is None:
                    dels.append((t, k))
                else:
                    data = dict(r)
                    ups.append({"table_name": t, "row_key": k, "user_id": _owner(conn, t, data), "data": data, "updated_at": ts})
            try:
                if ups:
                    _upsert(ups)
                for t, k in dels:
                    A._request("DELETE", f"app_rows?table_name=eq.{t}&row_key=eq.{urllib.parse.quote(k, safe='')}",
                               prefer="return=minimal")
            except A.StoreError as err:
                print(f"⚠️ ส่งข้อมูลไป Supabase ไม่สำเร็จ (จะลองใหม่): {err.status} {err.message[:120]}")
                return sent
            last = max(qid for qid, _, _ in q)
            conn.execute("DELETE FROM sync_queue WHERE id <= ?", (last,))
            conn.commit()
            sent += len(latest)


def _upsert(ups: list) -> None:
    """ส่งเป็นชุด ถ้าทั้งชุดถูกปฏิเสธ (4xx) ส่งทีละแถว แล้วข้ามแถวที่เสีย (คิวไม่ค้างตลอดไปเพราะแถวเดียว)"""
    try:
        A._request("POST", "app_rows?on_conflict=table_name,row_key", ups,
                   prefer="resolution=merge-duplicates,return=minimal", timeout=20)
        return
    except A.StoreError as err:
        if not 400 <= err.status < 500:
            raise
    for u in ups:
        try:
            A._request("POST", "app_rows?on_conflict=table_name,row_key", [u],
                       prefer="resolution=merge-duplicates,return=minimal", timeout=20)
        except A.StoreError as err:
            if not 400 <= err.status < 500:
                raise
            print(f"⚠️ ข้ามข้อมูล 1 แถว ({u['table_name']}) Supabase ไม่รับ: {err.status} {err.message[:80]}")


def _flush_new_conn() -> None:
    from . import db
    c = db.get_conn()
    try:
        flush(c)
    finally:
        c.close()


def _loop() -> None:
    while True:
        _event.wait(timeout=30)  # ส่งทันทีเมื่อมีการเปลี่ยนแปลง และกวาดซ้ำทุก 30 วินาทีเผื่อรอบก่อนล้มเหลว
        _event.clear()
        try:
            _flush_new_conn()
        except Exception as err:  # noqa: BLE001 เธรดต้องไม่ตาย
            print(f"⚠️ เธรดส่งข้อมูลไป Supabase: {err}")


def notify() -> None:
    """เรียกหลังคำขอที่แก้ข้อมูล"""
    global _worker
    if not enabled():
        return
    if not ASYNC:
        _flush_new_conn()
        return
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_loop, daemon=True, name="data-sync")
        _worker.start()
    _event.set()


def queue_all(conn) -> None:
    """ใส่ทุกแถวในไฟล์ลงคิว (ใช้ตอนเพิ่งเชื่อม Supabase ได้ทีหลัง)"""
    for t in TABLES:
        key = "json_array(" + ", ".join(_pk(conn, t)) + ")"
        conn.execute(f"INSERT INTO sync_queue (table_name, row_key) SELECT '{t}', {key} FROM {t}")
    conn.commit()


# ---------------------------------------------------------------------
# ดึงกลับตอนเริ่ม
# ---------------------------------------------------------------------
def restore(conn, fresh: bool = True) -> dict:
    """fresh=True ตอนเซิร์ฟเวอร์เพิ่งเริ่ม (ไฟล์ว่าง): ค่าจาก Supabase ทับค่าเริ่มต้นที่แอปสร้างไว้
    fresh=False ตอนเชื่อมได้ทีหลัง: ข้อมูลในไฟล์ (ใหม่กว่า) ชนะ"""
    if not configured():
        _state["status"] = "off"
        return {"status": "off"}
    if A._state["status"] != "ok":  # บัญชียังไม่ได้ดึงจาก Supabase -> รอก่อน (maybe_retry จะทำให้)
        _state["status"] = "waiting"
        return {"status": "waiting"}
    rows, offset = [], 0
    try:
        while True:
            part = A._request("GET", f"app_rows?select=table_name,data&order=table_name,row_key&limit={PAGE}&offset={offset}") or []
            rows += part
            if len(part) < PAGE:
                break
            offset += PAGE
    except A.StoreError as err:
        missing = err.status == 404 or "42P01" in err.message or "PGRST205" in err.message
        _state["status"] = "no-tables" if missing else "error"
        _state["detail"] = A._detail(err)
        print("⚠️ ดึงข้อมูลผู้ใช้จาก Supabase ไม่ได้: " + ("ยังไม่มีตาราง app_rows (รัน supabase_accounts.sql อีกครั้ง)"
                                                     if missing else f"{err.status} {err.message[:120]}"))
        return {"status": _state["status"]}
    order = {t: i for i, t in enumerate(TABLES)}
    rows.sort(key=lambda r: order.get(r["table_name"], 999))
    cols = {t: set(_cols(conn, t)) for t in TABLES}
    ok = skipped = 0
    for r in rows:
        t = r["table_name"]
        if t not in cols:
            continue
        data = {k: v for k, v in (r["data"] or {}).items() if k in cols[t]}
        names = list(data)
        try:
            verb = "OR REPLACE" if fresh and t not in PARENTS else "OR IGNORE"
            conn.execute(f"INSERT {verb} INTO {t} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                         [data[n] for n in names])
            ok += 1
        except Exception as err:  # noqa: BLE001 เช่น เจ้าของบัญชีไม่อยู่แล้ว
            skipped += 1
            if skipped <= 3:
                print(f"⚠️ ข้ามข้อมูล 1 แถวตอนดึงจาก Supabase ({t}): {err}")
    conn.execute("DELETE FROM sync_queue")  # แถวที่เพิ่งดึงมามีบน Supabase อยู่แล้ว
    conn.commit()
    _state.update(status="ok", rows=ok, detail="")
    print(f"🗂️ ดึงข้อมูลผู้ใช้จาก Supabase แล้ว {ok} แถว" + (f" (ข้าม {skipped})" if skipped else ""))
    notify()  # เริ่มเธรดส่งข้อมูล (กวาดทุก 30 วินาที รวมข้อมูลที่เขียนนอกคำขอ เช่น ตัวแจ้งเตือน)
    return {"status": "ok", "rows": ok, "skipped": skipped}


def maybe_retry(conn) -> bool:
    """ตอนเริ่มตาราง app_rows ยังไม่พร้อม -> ลองใหม่ไม่เกินนาทีละครั้ง สำเร็จแล้วส่งข้อมูลในไฟล์ทั้งหมดขึ้นไป"""
    if not configured() or _state["status"] == "ok":
        return False
    if A._state["status"] != "ok":  # บัญชียังไม่ขึ้น Supabase -> ส่งข้อมูลไปก็ติด foreign key
        return False
    now = time.time()
    if now - _state["last_try"] < RETRY_SECONDS:
        return False
    _state["last_try"] = now
    restore(conn, fresh=False)
    if _state["status"] != "ok":
        return False
    queue_all(conn)
    n = flush(conn)
    print(f"✅ เชื่อมที่เก็บข้อมูลบน Supabase ได้แล้ว ส่งข้อมูลในไฟล์ขึ้นไป {n} แถว")
    return True
