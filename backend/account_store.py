"""v63 เก็บบัญชีผู้ใช้ถาวรบน Supabase (บัญชีไม่หายตอน deploy / Render หลับแล้วตื่น)

ปัญหาเดิม: บัญชีอยู่ในไฟล์ depression_app.db ซึ่ง Render แบบฟรีล้างทุกครั้งที่ deploy หรือรีสตาร์ต
  -> ผู้ใช้ล็อกอินด้วยรหัสเดิมไม่ได้, สมัครอีเมลเดิมซ้ำได้, ลิงก์ลืมรหัสผ่านใช้ไม่ได้หลังรีสตาร์ต

วิธีแก้: แอปยังใช้ไฟล์ .db เหมือนเดิม แต่ทุกครั้งที่บัญชีเปลี่ยน (สมัคร แก้โปรไฟล์ เปลี่ยน/ตั้งรหัสใหม่ ล็อกอิน)
จะเขียนสำเนาไปที่ Supabase ด้วย และตอนเซิร์ฟเวอร์เริ่มทำงานจะดึงบัญชีกลับมาใส่ไฟล์ .db

ตั้งค่า: ใช้ SUPABASE_URL กับ SUPABASE_SERVICE_KEY ชุดเดียวกับข้อมูลวิจัย (research_log.py)
  และต้องรันไฟล์ supabase_accounts.sql ใน Supabase -> SQL Editor หนึ่งครั้ง
  ถ้ายังไม่ได้ตั้ง/ยังไม่ได้รัน SQL แอปทำงานแบบเดิม (เก็บในไฟล์อย่างเดียว) และหน้า /api/health บอกสถานะไว้

ความปลอดภัย
  - รหัสผ่านเก็บแบบ hash (PBKDF2) เหมือนเดิม ไม่มีรหัสจริงออกจากเซิร์ฟเวอร์
  - token ล็อกอินและลิงก์ตั้งรหัสใหม่เก็บแค่ค่า hash ทั้งในไฟล์และบน Supabase
  - ตารางบน Supabase เปิด Row Level Security ไม่มี policy = เข้าถึงได้เฉพาะเซิร์ฟเวอร์ (service key)
  - Supabase บังคับอีเมลไม่ซ้ำ (ไม่สนตัวพิมพ์เล็กใหญ่) อีกชั้นหนึ่ง
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

USER_COLS = ("user_id", "display_name", "email", "password_hash", "birth_date", "gender", "emergency_contact_name",
             "emergency_contact_phone", "is_active", "is_anonymous", "created_at", "updated_at", "deleted_at",
             "research_consent", "age_band", "guardian_ack", "must_change_password", "recovery_hash")
NEW_COLS = ("recovery_hash",)  # v64 คอลัมน์ที่ตาราง Supabase รุ่น v63 ยังไม่มี
PAGE = 1000
_state = {"status": "not-started", "users": 0, "old_cols": False, "detail": "", "last_try": 0.0}
RETRY_SECONDS = 60  # v65 ตารางยังไม่พร้อม -> ลองใหม่เองทุก 1 นาที (ไม่ต้องกด Restart ใน Render)


def _detail(err: "StoreError") -> str:
    """แค่รหัส HTTP + รหัส error ของ Supabase (ไม่มีข้อมูลผู้ใช้) ไว้แสดงใน /api/health"""
    m = re.search(r'"code"\s*:\s*"([^"]+)"', err.message or "")
    return f"{err.status} {m.group(1)}" if m else str(err.status)


def _cols() -> tuple:
    """คอลัมน์ที่ส่งไป Supabase ได้ (ถ้ายังไม่ได้รัน SQL v64 ข้ามคอลัมน์ใหม่ไปก่อน แอปไม่พัง)"""
    return tuple(c for c in USER_COLS if not (_state["old_cols"] and c in NEW_COLS))


class StoreError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message

    @property
    def duplicate(self) -> bool:
        return self.status == 409 or "23505" in self.message


def _cfg():
    return (os.environ.get("SUPABASE_URL", "").strip().rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "").strip())


def configured() -> bool:
    url, key = _cfg()
    return bool(url and key) and os.environ.get("ACCOUNT_STORE", "").strip().lower() != "off"


def enabled() -> bool:
    """เขียนไป Supabase ไหม (ตั้งค่าแล้ว และตารางมีอยู่จริง)"""
    return configured() and _state["status"] != "no-tables"


def mode() -> str:
    if not configured():
        return "local"
    if _state["status"] == "ok" and _state["old_cols"]:
        return "supabase-old-tables (รัน supabase_accounts.sql อีกครั้ง)" + (f" [{_state['detail']}]" if _state["detail"] else "")
    base = {"ok": "supabase", "no-tables": "supabase-no-tables (รัน supabase_accounts.sql)",
            "error": "supabase-error"}.get(_state["status"], "supabase-starting")
    return base + (f" [{_state['detail']}]" if _state["status"] in ("no-tables", "error") and _state["detail"] else "")


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def _request(method: str, path: str, body=None, prefer: str | None = None, timeout: float = 10):
    url, key = _cfg()
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if prefer:
        headers["Prefer"] = prefer
    req = urllib.request.Request(f"{url}/rest/v1/{path}", method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        raise StoreError(err.code, detail) from None
    except Exception as err:  # noqa: BLE001 เน็ตหลุด/หมดเวลา
        raise StoreError(0, str(err)) from None
    return json.loads(raw) if raw.strip() else None


# ---------------------------------------------------------------------
# เขียน (เรียกหลังแก้ข้อมูลใน .db ด้วย connection เดียวกัน ก่อน commit)
# ---------------------------------------------------------------------
def push_user(conn, user_id: str) -> None:
    """ส่งข้อมูลบัญชีทั้งแถว (upsert) ล้มเหลว -> StoreError (ผู้เรียกตัดสินใจว่าจะยกเลิกหรือแค่บันทึก log)"""
    if not enabled():
        return
    cols = _cols()
    r = conn.execute(f"SELECT {', '.join(cols)} FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not r:
        return
    _request("POST", "app_users?on_conflict=user_id", {c: r[c] for c in cols},
             prefer="resolution=merge-duplicates,return=minimal")


def push_session(user_id: str, token_hash_: str, created_at: str, expires_at: str) -> None:
    if enabled():
        _request("POST", "app_sessions?on_conflict=token_hash",
                 {"token_hash": token_hash_, "user_id": user_id, "created_at": created_at, "expires_at": expires_at},
                 prefer="resolution=merge-duplicates,return=minimal")


def drop_sessions(user_id: str) -> None:
    if enabled():
        _request("DELETE", f"app_sessions?user_id=eq.{urllib.parse.quote(user_id)}", prefer="return=minimal")


def push_reset(user_id: str, token_hash_: str, created_at: str, expires_at: str) -> None:
    if enabled():
        _request("POST", "app_password_resets?on_conflict=token_hash",
                 {"token_hash": token_hash_, "user_id": user_id, "created_at": created_at, "expires_at": expires_at,
                  "used_at": None}, prefer="resolution=merge-duplicates,return=minimal")


def mark_resets_used(user_id: str, used_at: str) -> None:
    if enabled():
        _request("PATCH", f"app_password_resets?user_id=eq.{urllib.parse.quote(user_id)}&used_at=is.null",
                 {"used_at": used_at}, prefer="return=minimal")


def try_(fn, *args) -> bool:
    """เรียกแบบไม่บังคับ ล้มเหลวแค่บันทึก log (ดูใน Render -> Logs)"""
    try:
        fn(*args)
        return True
    except StoreError as err:
        print(f"⚠️ บันทึกบัญชีไป Supabase ไม่สำเร็จ ({fn.__name__}): {err.status} {err.message[:120]}")
        return False


# ---------------------------------------------------------------------
# ดึงกลับตอนเซิร์ฟเวอร์เริ่มทำงาน
# ---------------------------------------------------------------------
def _get_all(table: str, query: str) -> list[dict]:
    rows, offset = [], 0
    while True:
        part = _request("GET", f"{table}?{query}&limit={PAGE}&offset={offset}") or []
        rows += part
        if len(part) < PAGE:
            return rows
        offset += PAGE


def _future(ts: str | None) -> bool:
    try:
        return datetime.fromisoformat(ts) > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False


def restore(conn) -> dict:
    """ใส่บัญชี/ล็อกอิน/ลิงก์ตั้งรหัสที่ยังใช้ได้ จาก Supabase ลงไฟล์ .db (Supabase เป็นตัวจริง)"""
    if not configured():
        _state["status"] = "off"
        return {"status": "off"}
    try:
        users = _get_all("app_users", "select=*&order=created_at")
        sessions = _get_all("app_sessions", "select=*")
        resets = _get_all("app_password_resets", "select=*&used_at=is.null")
    except StoreError as err:
        missing = err.status == 404 or "42P01" in err.message or "PGRST205" in err.message
        _state["status"] = "no-tables" if missing else "error"
        _state["detail"] = _detail(err)
        print("⚠️ ดึงบัญชีจาก Supabase ไม่ได้: " + ("ยังไม่ได้สร้างตาราง (รัน supabase_accounts.sql ใน Supabase -> SQL Editor)"
                                                 if missing else f"{err.status} {err.message[:120]}"))
        return {"status": _state["status"]}
    try:  # v64 ตารางรุ่น v63 ยังไม่มีคอลัมน์ recovery_hash
        _request("GET", "app_users?select=" + ",".join(NEW_COLS) + "&limit=1")
        _state["old_cols"] = False
        _state["detail"] = ""
    except StoreError as err:
        _state["old_cols"] = True
        _state["detail"] = _detail(err)
        print("⚠️ ตาราง app_users บน Supabase ยังเป็นรุ่นเก่า รัน supabase_accounts.sql อีกครั้ง "
              f"(ระหว่างนี้รหัสกู้คืนจะหายตอนรีสตาร์ต): {err.status} {err.message[:80]}")
    use = _cols()
    cols = ", ".join(use)
    marks = ", ".join("?" for _ in use)
    updates = ", ".join(f"{c} = excluded.{c}" for c in use if c != "user_id")
    ok_users, skipped = set(), 0
    for u in users:
        try:
            conn.execute(f"INSERT INTO users ({cols}) VALUES ({marks}) ON CONFLICT(user_id) DO UPDATE SET {updates}",
                         tuple(u.get(c) for c in use))
            conn.execute("INSERT OR IGNORE INTO notification_preferences (user_id, updated_at) VALUES (?, ?)",
                         (u["user_id"], u.get("updated_at") or u.get("created_at")))
            ok_users.add(u["user_id"])
        except Exception as err:  # noqa: BLE001 เช่น อีเมลชนกับบัญชีในไฟล์ .db ที่ติดมากับโค้ด
            skipped += 1
            print(f"⚠️ ข้ามบัญชี 1 รายการตอนดึงจาก Supabase: {err}")
    n_sess = n_reset = 0
    for s in sessions:
        if s["user_id"] in ok_users and _future(s.get("expires_at")):
            conn.execute("INSERT OR REPLACE INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                         (s["token_hash"], s["user_id"], s["created_at"], s["expires_at"]))
            n_sess += 1
    for r in resets:
        if r["user_id"] in ok_users and _future(r.get("expires_at")):
            conn.execute("INSERT OR REPLACE INTO password_resets (token_hash, user_id, created_at, expires_at, used_at) "
                         "VALUES (?, ?, ?, ?, NULL)", (r["token_hash"], r["user_id"], r["created_at"], r["expires_at"]))
            n_reset += 1
    conn.commit()
    _state.update(status="ok", users=len(ok_users))
    print(f"👥 ดึงบัญชีจาก Supabase แล้ว {len(ok_users)} บัญชี, ล็อกอินค้าง {n_sess}, ลิงก์ตั้งรหัสใหม่ {n_reset}"
          + (f" (ข้าม {skipped})" if skipped else ""))
    return {"status": "ok", "users": len(ok_users), "sessions": n_sess, "resets": n_reset, "skipped": skipped}


# ---------------------------------------------------------------------
# v65 ลองใหม่เอง ถ้าตอนเริ่มเซิร์ฟเวอร์ตาราง Supabase ยังไม่พร้อม (เพิ่งรัน SQL ทีหลัง / สิทธิ์ยังไม่ครบ)
# ---------------------------------------------------------------------
def maybe_retry(conn) -> bool:
    """เรียกจาก /api/health สมัคร และล็อกอิน ลองไม่เกินนาทีละครั้ง
    สำเร็จแล้วส่งบัญชีที่สมัครไว้ในไฟล์ระหว่างนั้นขึ้น Supabase ด้วย คืน True ถ้าเพิ่งเชื่อมสำเร็จ"""
    if not configured():
        return False
    st = _state["status"]
    if st == "ok" and not _state["old_cols"]:
        return False
    now = time.time()
    if now - _state["last_try"] < RETRY_SECONDS:
        return False
    _state["last_try"] = now
    if st == "ok":  # มีตารางแล้ว แค่คอลัมน์ใหม่ยังไม่มี
        try:
            _request("GET", "app_users?select=" + ",".join(NEW_COLS) + "&limit=1")
        except StoreError as err:
            _state["detail"] = _detail(err)
            return False
        _state["old_cols"], _state["detail"] = False, ""
    else:
        restore(conn)
        if _state["status"] != "ok":
            return False
    ids = [r[0] for r in conn.execute("SELECT user_id FROM users WHERE deleted_at IS NULL AND is_anonymous = 0").fetchall()]
    sent = sum(try_(push_user, conn, uid) for uid in ids)
    print(f"✅ เชื่อมที่เก็บบัญชีบน Supabase ได้แล้ว ส่งบัญชีในไฟล์ขึ้นไป {sent}/{len(ids)} บัญชี")
    return True
