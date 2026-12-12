"""g9 จำกัดความถี่การแชทต่อผู้ใช้ กันคนส่งรัวจนโควตา Gemini ของทั้งเว็บหมด

หลักคิด (แอปสุขภาพใจ ห้ามปฏิเสธคนที่กำลังทุกข์):
  - เกิน "ระดับอ่อน" (CHAT_SOFT_PER_MIN ต่อนาที หรือ CHAT_SOFT_PER_DAY ต่อวัน) -> ยังตอบ แต่ตอบด้วยระบบกฎ ไม่เรียก LLM
  - เกิน "ระดับแข็ง" (CHAT_HARD_PER_MIN ต่อนาที) -> ตอบ 429 ให้รอสักครู่ (แบบนี้เป็นสคริปต์/บอท ไม่ใช่คนพิมพ์)
  - ข้อความวิกฤตไม่ถูกจำกัดเลย (server เช็กก่อนเรียก check()) และด่านตรวจวิกฤตด้วย Gemini ยังทำงานเหมือนเดิม
ตัวนับอยู่ในหน่วยความจำ (รีสตาร์ตแล้วเริ่มนับใหม่) พอสำหรับ Render เครื่องเดียว
"""
import os
import threading
import time

_lock = threading.Lock()
_hits: dict[str, list[float]] = {}
DAY = 24 * 3600


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def limits() -> tuple[int, int, int]:
    """(soft ต่อนาที, soft ต่อวัน, hard ต่อนาที) ตั้งเป็น 0 = ไม่จำกัดข้อนั้น"""
    return (_env_int("CHAT_SOFT_PER_MIN", 8), _env_int("CHAT_SOFT_PER_DAY", 200), _env_int("CHAT_HARD_PER_MIN", 20))


def check(user_id: str, now: float | None = None) -> str:
    """บันทึกข้อความ 1 ครั้ง แล้วคืน "ok" | "soft" (ตอบด้วยระบบกฎ) | "hard" (ให้รอ ไม่บันทึกครั้งนี้)"""
    now = time.time() if now is None else now
    soft_min, soft_day, hard_min = limits()
    with _lock:
        lst = [t for t in _hits.get(user_id, []) if now - t < DAY]
        last_min = sum(1 for t in lst if now - t < 60)
        if hard_min and last_min >= hard_min:
            _hits[user_id] = lst
            return "hard"
        lst.append(now)
        _hits[user_id] = lst
        if len(_hits) > 5000:  # กันหน่วยความจำโต: ทิ้งผู้ใช้ที่ไม่ได้ส่งมานานเกินวัน
            for k in [k for k, v in _hits.items() if not v or now - v[-1] >= DAY]:
                _hits.pop(k, None)
    if (soft_min and last_min + 1 > soft_min) or (soft_day and len(lst) > soft_day):
        return "soft"
    return "ok"


def reset() -> None:
    with _lock:
        _hits.clear()
