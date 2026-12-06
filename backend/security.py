"""เข้ารหัสรหัสผ่านและจัดการ session token — ใช้ hashlib/hmac/secrets ที่มากับ
Python อยู่แล้วทั้งหมด (ไม่ต้อง pip install bcrypt หรือ PyJWT)
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

PBKDF2_ITERATIONS = 200_000
SESSION_LIFETIME_DAYS = 7
REMEMBER_DAYS = 30  # v63 ติ๊ก "จดจำฉันไว้"
SHORT_DAYS = 1  # v63 ไม่ติ๊ก


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest_hex = stored.split("$", 1)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS)
    return hmac.compare_digest(check.hex(), digest_hex)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_session(conn, user_id: str, days: int | None = None) -> str:
    """v63 เก็บแค่ hash ของ token (ทั้งในไฟล์ .db และ Supabase) คืน token จริงให้หน้าเว็บเก็บไว้
    days: อายุการล็อกอิน (ติ๊ก "จดจำฉันไว้" = REMEMBER_DAYS, ไม่ติ๊ก = SHORT_DAYS)"""
    from . import account_store
    token = secrets.token_urlsafe(32)
    created = datetime.now(timezone.utc)
    expires = created + timedelta(days=days or SESSION_LIFETIME_DAYS)
    th = account_store.token_hash(token)
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (th, user_id, created.isoformat(), expires.isoformat()),
    )
    account_store.try_(account_store.push_session, user_id, th, created.isoformat(), expires.isoformat())
    return token


def get_user_id_from_token(conn, token: str) -> str | None:
    if not token:
        return None
    from . import account_store
    row = conn.execute("SELECT user_id, expires_at FROM sessions WHERE token = ?", (account_store.token_hash(token),)).fetchone()
    if not row:
        return None
    expires_at = datetime.fromisoformat(row["expires_at"])
    if datetime.now(timezone.utc) > expires_at:
        return None
    return row["user_id"]
