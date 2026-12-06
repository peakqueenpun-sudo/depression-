"""v37 ระบบลืมรหัสผ่าน

มี 2 ทาง
  1) ส่งลิงก์ตั้งรหัสใหม่ไปที่อีเมล ผ่าน Brevo (บริการส่งอีเมลฟรีวันละ 300 ฉบับ)
     - Render แบบฟรีปิดการส่งอีเมลแบบ SMTP ไว้ จึงส่งผ่าน HTTPS API ของ Brevo แทน
     - ต้องตั้งค่าใน Render -> Environment:
         BREVO_API_KEY   คีย์ API จาก Brevo (ห้ามใส่ในโค้ดหรือ GitHub)
         MAIL_FROM       อีเมลผู้ส่งที่ยืนยันแล้วใน Brevo (เช่น Gmail ของผู้พัฒนา)
         APP_BASE_URL    ลิงก์แอป เช่น https://ชื่อแอป.onrender.com (ถ้าไม่ตั้ง ใช้ RENDER_EXTERNAL_URL ที่ Render ใส่ให้เอง)
     - ถ้ายังไม่ได้ตั้ง หน้าลืมรหัสจะบอกให้ติดต่อผู้ดูแลแทน
  2) ผู้ดูแลรีเซ็ตให้ในหน้า /admin ได้รหัสชั่วคราว ผู้ใช้ต้องเปลี่ยนรหัสใหม่ทันทีที่เข้าสู่ระบบ
  3) v64 รหัสกู้คืน (ไม่ต้องใช้อีเมล/Brevo): ได้ตอนสมัคร ผู้ใช้จดเก็บไว้ ลืมรหัสผ่านก็ใช้อีเมล + รหัสกู้คืน
     ตั้งรหัสใหม่ได้เอง ใช้แล้วได้รหัสกู้คืนชุดใหม่ทันที (ชุดเก่าใช้ไม่ได้) สร้างชุดใหม่ได้ในหน้าตั้งค่า
     เก็บแค่ hash แบบ PBKDF2 เหมือนรหัสผ่าน ลองผิดได้ไม่เกิน 5 ครั้งต่ออีเมลต่อชั่วโมง

ความปลอดภัย
  - ลิงก์ใช้ได้ครั้งเดียว หมดอายุใน 30 นาที เก็บแค่ค่า hash ของ token ในฐานข้อมูล
  - ตอบข้อความเดียวกันเสมอ ไม่ว่าอีเมลจะมีในระบบหรือไม่ (กันคนลองเดาว่าใครสมัครไว้)
  - ขอได้ไม่เกิน 3 ครั้งต่ออีเมลต่อชั่วโมง และรวมทั้งระบบไม่เกิน 60 ครั้งต่อชั่วโมง
  - ลิงก์สร้างจาก APP_BASE_URL เท่านั้น ไม่ใช้ Host header ที่ผู้ส่งคำขอปลอมได้
  - ตั้งรหัสใหม่แล้ว ทุกเครื่องที่ล็อกอินค้างไว้จะถูกออกจากระบบ
"""
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from . import account_store
from .security import hash_password, now_iso, verify_password

RESET_MINUTES = 30
PER_EMAIL_PER_HOUR = 3
GLOBAL_PER_HOUR = 60
MIN_PASSWORD = 8
_requests: dict[str, list[float]] = {}
_global: list[float] = []
_lock = threading.Lock()
# ตัวอักษรของรหัสชั่วคราว (ตัด 0 O 1 l I ออกเพราะอ่านสับสน)
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# v64 รหัสกู้คืน 12 ตัว (ตัวใหญ่+ตัวเลข ตัด 0 O 1 I ออก) แสดงเป็น XXXX-XXXX-XXXX
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 12
RECOVER_PER_EMAIL_PER_HOUR = 5
_recover_tries: dict[str, list[float]] = {}


class ResetError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def base_url() -> str:
    url = (os.environ.get("APP_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    return url if url.startswith("https://") or url.startswith("http://localhost") or url.startswith("http://127.0.0.1") else ""


def email_enabled() -> bool:
    key, sender = os.environ.get("BREVO_API_KEY", "").strip(), os.environ.get("MAIL_FROM", "").strip()
    return bool(key) and key.isascii() and "@" in sender and sender.isascii() and bool(base_url())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _rate_ok(email: str) -> bool:
    now = time.time()
    with _lock:
        _global[:] = [t for t in _global if now - t < 3600]
        lst = [t for t in _requests.get(email, []) if now - t < 3600]
        if len(lst) >= PER_EMAIL_PER_HOUR or len(_global) >= GLOBAL_PER_HOUR:
            _requests[email] = lst
            return False
        lst.append(now)
        _global.append(now)
        _requests[email] = lst
        return True


def check_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise ResetError(400, f"รหัสผ่านใหม่ต้องมีอย่างน้อย {MIN_PASSWORD} ตัวอักษร")
    if len(password) > 200:
        raise ResetError(400, "รหัสผ่านยาวเกินไป")


def new_recovery_code() -> tuple[str, str]:
    """คืน (รหัสที่แสดงให้ผู้ใช้, hash ที่เก็บ)"""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(CODE_LEN))
    return "-".join(raw[i:i + 4] for i in range(0, CODE_LEN, 4)), hash_password(raw)


def _norm_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def _set_password(conn, user_id: str, password: str, must_change: bool, recovery_hash: str | None = None) -> None:
    conn.execute("UPDATE users SET password_hash = ?, must_change_password = ?, updated_at = ? WHERE user_id = ?",
                 (hash_password(password), int(must_change), now_iso(), user_id))
    if recovery_hash:
        conn.execute("UPDATE users SET recovery_hash = ? WHERE user_id = ?", (recovery_hash, user_id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    ts = now_iso()
    conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (ts, user_id))
    try:  # v63 รหัสใหม่ต้องถึง Supabase ด้วย ไม่อย่างนั้นรีสตาร์ตแล้วรหัสเก่าจะกลับมา -> ยกเลิกทั้งหมด
        account_store.push_user(conn, user_id)
        account_store.drop_sessions(user_id)
        account_store.mark_resets_used(user_id, ts)
    except account_store.StoreError as err:
        conn.rollback()
        print(f"⚠️ เปลี่ยนรหัสผ่านไม่สำเร็จ บันทึกไป Supabase ไม่ได้: {err.status} {err.message[:120]}")
        raise ResetError(503, "ระบบบันทึกรหัสผ่านขัดข้องชั่วคราว กรุณาลองใหม่อีกครั้ง") from None


# ---------------------------------------------------------------------
# 1) ลิงก์ทางอีเมล
# ---------------------------------------------------------------------
def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _send_email(to_email: str, name: str, link: str) -> None:
    sender = os.environ["MAIL_FROM"].strip()
    text = (f"สวัสดีครับ {name}\n\nมีคำขอตั้งรหัสผ่านใหม่สำหรับบัญชี PSYNEST ของคุณ\n"
            f"กดลิงก์นี้เพื่อตั้งรหัสใหม่ (ใช้ได้ครั้งเดียว ภายใน {RESET_MINUTES} นาที):\n{link}\n\n"
            "ถ้าคุณไม่ได้ขอ ไม่ต้องทำอะไร รหัสเดิมยังใช้ได้ตามปกติ\n\n"
            "PSYNEST เป็นต้นแบบในโครงงานวิทยาศาสตร์ ถ้าตอนนี้รู้สึกไม่ปลอดภัย โทร 1323 หรือ 1669")
    html = (f"<p>สวัสดีครับ {_esc(name)}</p><p>มีคำขอตั้งรหัสผ่านใหม่สำหรับบัญชี PSYNEST ของคุณ</p>"
            f'<p><a href="{_esc(link)}" style="display:inline-block;background:#2f6f63;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none">ตั้งรหัสผ่านใหม่</a></p>'
            f"<p>ลิงก์ใช้ได้ครั้งเดียว ภายใน {RESET_MINUTES} นาที ถ้าคุณไม่ได้ขอ ไม่ต้องทำอะไร รหัสเดิมยังใช้ได้ตามปกติ</p>"
            "<p style=\"color:#666;font-size:13px\">PSYNEST เป็นต้นแบบในโครงงานวิทยาศาสตร์ ถ้าตอนนี้รู้สึกไม่ปลอดภัย โทร 1323 หรือ 1669</p>")
    body = {"sender": {"name": os.environ.get("MAIL_FROM_NAME", "PSYNEST").strip() or "PSYNEST", "email": sender},
            "to": [{"email": to_email}], "subject": "ตั้งรหัสผ่านใหม่ PSYNEST", "textContent": text, "htmlContent": html}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email", method="POST", data=json.dumps(body).encode(),
                                 headers={"api-key": os.environ["BREVO_API_KEY"].strip(), "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            res.read()
        print("📧 ส่งอีเมลตั้งรหัสใหม่แล้ว")
    except Exception as err:  # noqa: BLE001 ไม่บอกผู้ใช้ว่าส่งไม่สำเร็จ (กันเดาอีเมล) แต่บันทึกไว้ให้ผู้พัฒนาดูใน Render -> Logs
        print(f"⚠️ ส่งอีเมลตั้งรหัสใหม่ไม่สำเร็จ: {err}")


def request_reset(conn, email: str, send=None) -> dict:
    """คืนข้อความเดียวกันเสมอ (send ใช้แทนการส่งอีเมลจริงตอนทดสอบ)"""
    email = (email or "").strip().lower()
    out = {"ok": True, "email_enabled": email_enabled(),
           "message": "ถ้าอีเมลนี้มีบัญชีอยู่ เราส่งลิงก์ตั้งรหัสใหม่ไปให้แล้ว ลองดูในกล่องจดหมาย (และโฟลเดอร์จดหมายขยะ) ลิงก์ใช้ได้ 30 นาที"}
    if not out["email_enabled"] and send is None:
        out["message"] = "ตอนนี้ระบบยังส่งอีเมลไม่ได้ กรุณาติดต่อผู้พัฒนาโครงงานหรือครูที่ปรึกษาให้รีเซ็ตรหัสผ่านให้"
        return out
    if "@" not in email or len(email) > 254 or not _rate_ok(email):
        return out
    user = conn.execute("SELECT user_id, display_name, is_anonymous FROM users WHERE email = ? AND deleted_at IS NULL", (email,)).fetchone()
    if not user or user["is_anonymous"]:
        return out
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(minutes=RESET_MINUTES)
    ts = now_iso()
    conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (ts, user["user_id"]))
    conn.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                 (_hash(token), user["user_id"], ts, expires.isoformat()))
    conn.commit()
    # v63 ให้ลิงก์ยังใช้ได้แม้เซิร์ฟเวอร์รีสตาร์ตก่อนผู้ใช้กด (ไม่บังคับ ส่งไม่ได้ก็ยังส่งอีเมลตามปกติ)
    if account_store.try_(account_store.push_user, conn, user["user_id"]):
        account_store.try_(account_store.mark_resets_used, user["user_id"], ts)
        account_store.try_(account_store.push_reset, user["user_id"], _hash(token), ts, expires.isoformat())
    link = f"{base_url() or 'http://localhost:4000'}/?reset={token}"
    if send is not None:
        send(email, user["display_name"], link)
    else:  # ส่งเบื้องหลัง ให้เวลาตอบเท่ากันไม่ว่าอีเมลจะมีหรือไม่
        threading.Thread(target=_send_email, args=(email, user["display_name"], link), daemon=True).start()
    return out


def complete_reset(conn, token: str, password: str) -> dict:
    check_password(password)
    r = conn.execute("SELECT user_id, expires_at, used_at FROM password_resets WHERE token_hash = ?", (_hash(token or ""),)).fetchone()
    if not r or r["used_at"] or datetime.now(timezone.utc) > datetime.fromisoformat(r["expires_at"]):
        raise ResetError(400, "ลิงก์นี้หมดอายุหรือถูกใช้ไปแล้ว กรุณากด \"ลืมรหัสผ่าน\" เพื่อขอลิงก์ใหม่")
    _set_password(conn, r["user_id"], password, False)
    conn.commit()
    return {"ok": True, "message": "ตั้งรหัสผ่านใหม่แล้ว เข้าสู่ระบบด้วยรหัสใหม่ได้เลย"}


# ---------------------------------------------------------------------
# 3) v64 รหัสกู้คืน
# ---------------------------------------------------------------------
def _recover_rate_ok(email: str) -> bool:
    now = time.time()
    with _lock:
        _global[:] = [t for t in _global if now - t < 3600]
        lst = [t for t in _recover_tries.get(email, []) if now - t < 3600]
        _recover_tries[email] = lst
        if len(lst) >= RECOVER_PER_EMAIL_PER_HOUR or len(_global) >= GLOBAL_PER_HOUR:
            return False
        lst.append(now)
        _global.append(now)
        return True


def recover_with_code(conn, email: str, code: str, password: str) -> dict:
    """อีเมล + รหัสกู้คืนถูก -> ตั้งรหัสผ่านใหม่ ออกจากระบบทุกเครื่อง และได้รหัสกู้คืนชุดใหม่"""
    email = (email or "").strip().lower()
    check_password(password)
    if not _recover_rate_ok(email):
        raise ResetError(429, "ลองผิดหลายครั้งเกินไป รอ 1 ชั่วโมงแล้วลองใหม่ หรือติดต่อผู้ดูแลให้รีเซ็ตรหัสผ่านให้")
    user = conn.execute("SELECT user_id, recovery_hash FROM users WHERE email = ? AND deleted_at IS NULL", (email,)).fetchone()
    raw = _norm_code(code)
    if not user or not user["recovery_hash"] or len(raw) != CODE_LEN or not verify_password(raw, user["recovery_hash"]):
        raise ResetError(400, "อีเมลหรือรหัสกู้คืนไม่ถูกต้อง")
    shown, new_hash = new_recovery_code()
    _set_password(conn, user["user_id"], password, False, new_hash)
    conn.commit()
    with _lock:
        _recover_tries.pop(email, None)
    print("🔑 ผู้ใช้ตั้งรหัสผ่านใหม่ด้วยรหัสกู้คืน 1 บัญชี")
    return {"ok": True, "recovery_code": shown,
            "message": "ตั้งรหัสผ่านใหม่แล้ว รหัสกู้คืนชุดเดิมใช้ไม่ได้แล้ว จดรหัสกู้คืนชุดใหม่ด้านล่างเก็บไว้"}


def regenerate_code(conn, user_id: str, current: str) -> dict:
    """ผู้ใช้ที่ล็อกอินอยู่สร้างรหัสกู้คืนชุดใหม่ (ต้องใส่รหัสผ่านปัจจุบัน)"""
    r = conn.execute("SELECT password_hash FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not r or not verify_password(current or "", r["password_hash"]):
        raise ResetError(400, "รหัสผ่านปัจจุบันไม่ถูกต้อง")
    shown, new_hash = new_recovery_code()
    conn.execute("UPDATE users SET recovery_hash = ?, updated_at = ? WHERE user_id = ?", (new_hash, now_iso(), user_id))
    try:
        account_store.push_user(conn, user_id)
    except account_store.StoreError as err:
        conn.rollback()
        print(f"⚠️ สร้างรหัสกู้คืนไม่สำเร็จ บันทึกไป Supabase ไม่ได้: {err.status} {err.message[:120]}")
        raise ResetError(503, "ระบบบันทึกขัดข้องชั่วคราว กรุณาลองใหม่อีกครั้ง") from None
    conn.commit()
    return {"ok": True, "recovery_code": shown, "message": "สร้างรหัสกู้คืนชุดใหม่แล้ว ชุดเดิมใช้ไม่ได้แล้ว"}


# ---------------------------------------------------------------------
# 2) ผู้ดูแลรีเซ็ตให้ / ผู้ใช้เปลี่ยนรหัสเอง
# ---------------------------------------------------------------------
def admin_reset(conn, email: str) -> dict:
    email = (email or "").strip().lower()
    user = conn.execute("SELECT user_id FROM users WHERE email = ? AND deleted_at IS NULL", (email,)).fetchone()
    if not user:
        raise ResetError(404, "ไม่พบบัญชีที่ใช้อีเมลนี้ (ถ้าเซิร์ฟเวอร์เพิ่งรีสตาร์ต บัญชีบน Render แบบฟรีอาจหายไปแล้ว ให้ผู้ใช้สมัครใหม่)")
    temp = "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(10))
    _set_password(conn, user["user_id"], temp, True)
    conn.commit()
    print("🔑 ผู้ดูแลรีเซ็ตรหัสผ่านให้ผู้ใช้ 1 บัญชี")
    return {"ok": True, "temp_password": temp,
            "message": "ส่งรหัสชั่วคราวนี้ให้ผู้ใช้ (บอกตัวต่อตัว ไม่โพสต์ในกลุ่ม) ผู้ใช้จะต้องตั้งรหัสใหม่ทันทีที่เข้าสู่ระบบ"}


def change_password(conn, user_id: str, current: str, new: str) -> None:
    check_password(new)
    r = conn.execute("SELECT password_hash FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not r or not verify_password(current or "", r["password_hash"]):
        raise ResetError(400, "รหัสผ่านปัจจุบันไม่ถูกต้อง")
    if current == new:
        raise ResetError(400, "รหัสใหม่ต้องไม่ซ้ำกับรหัสเดิม")
    _set_password(conn, user_id, new, False)
