"""v31 ปฏิทินแจ้งเตือน (แบบ ooca): ตั้งได้แยก 2 เรื่อง
  - assessment: ทำแบบประเมิน 9Q ซ้ำ (ค่าเริ่มต้นทุก 2 สัปดาห์)
  - journal:    เขียนบันทึกความรู้สึก (ค่าเริ่มต้นทุก 2 สัปดาห์)

วันที่แจ้งเตือน = วันเริ่ม + (จำนวนวันต่อรอบ x n) เวลาตามที่ตั้ง (เวลาไทย)
แจ้งเตือนถูกสร้าง 2 ทาง (กันพลาดเมื่อ Render ฟรีหลับ):
  1) ตัวจัดตารางใน reminder.py วนทุก 60 วินาที
  2) ตอนผู้ใช้เปิดแอป (GET /api/notifications) สร้างของรอบล่าสุดที่ถึงเวลาแล้วให้ทันที
ถ้าทำเรื่องนั้นไปแล้วก่อนถึงเวลา (เช่น ทำ 9Q เมื่อวาน) จะไม่เตือนซ้ำ
"""
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone

from .security import now_iso

# ประเทศไทยไม่มีเวลาออมแสง ใช้ +7 ตายตัวได้ (ไม่ต้องพึ่ง zoneinfo ซึ่งบน Windows ต้องติดตั้งเพิ่ม)
BKK = timezone(timedelta(hours=7))

KINDS = {
    "assessment": {
        "label": "ทำแบบประเมิน 9Q",
        "intervals": (7, 14, 28),
        "default_interval": 14,
        "default_time": "19:00",
        "title": "ถึงเวลาทำแบบประเมิน 9Q แล้ว",
        "body": "ใช้เวลาประมาณ 2 นาที ทำซ้ำเพื่อดูว่าใจเราเปลี่ยนไปยังไงบ้างนะคะ",
        "skip_within": timedelta(days=3),  # ทำไปแล้วภายใน 3 วันก่อนถึงเวลา -> ไม่ต้องเตือน
    },
    "journal": {
        "label": "เขียนบันทึกความรู้สึก",
        "intervals": (1, 7, 14),
        "default_interval": 14,
        "default_time": "20:00",
        "title": "ช่วงนี้รู้สึกยังไงบ้าง?",
        "body": "แวะมาเลือกอารมณ์ของวันนี้ แล้วเขียนสั้นๆ สักบรรทัดก็ได้นะคะ",
        "skip_within": timedelta(hours=12),
    },
}
INTERVAL_LABEL = {1: "ทุกวัน", 7: "ทุกสัปดาห์", 14: "ทุก 2 สัปดาห์", 28: "ทุก 4 สัปดาห์"}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def now_bkk() -> datetime:
    return datetime.now(BKK)


def _row(r):
    return dict(r) if r is not None else None


def ensure_defaults(conn, user_id: str) -> None:
    today = now_bkk().date().isoformat()
    for kind, k in KINDS.items():
        conn.execute(
            "INSERT OR IGNORE INTO reminder_schedules (user_id, kind, enabled, interval_days, start_date, time_of_day, updated_at) "
            "VALUES (?, ?, 1, ?, ?, ?, ?)",
            (user_id, kind, k["default_interval"], today, k["default_time"], now_iso()),
        )


def occurrence_at(d: date, time_of_day: str) -> datetime:
    hh, mm = time_of_day.split(":")
    return datetime.combine(d, time(int(hh), int(mm)), tzinfo=BKK)


def latest_due(s: dict, now: datetime) -> datetime | None:
    """รอบล่าสุดที่ถึงเวลาแล้ว (<= ตอนนี้) หรือ None"""
    if not s["enabled"]:
        return None
    start = date.fromisoformat(s["start_date"])
    days = (now.date() - start).days
    if days < 0:
        return None
    k = days // s["interval_days"]
    occ = occurrence_at(start + timedelta(days=k * s["interval_days"]), s["time_of_day"])
    if occ > now:
        if k == 0:
            return None
        occ = occurrence_at(start + timedelta(days=(k - 1) * s["interval_days"]), s["time_of_day"])
    return occ


def upcoming(s: dict, now: datetime, n: int = 3) -> list[str]:
    """วันที่จะเตือนครั้งถัดไป n ครั้ง (YYYY-MM-DD เวลาไทย)"""
    if not s["enabled"]:
        return []
    start = date.fromisoformat(s["start_date"])
    k = max(0, -(-(now.date() - start).days // s["interval_days"]))  # ปัดขึ้น
    out = []
    while len(out) < n:
        d = start + timedelta(days=k * s["interval_days"])
        if occurrence_at(d, s["time_of_day"]) > now:
            out.append(d.isoformat())
        k += 1
    return out


def list_schedules(conn, user_id: str) -> list[dict]:
    ensure_defaults(conn, user_id)
    conn.commit()
    now = now_bkk()
    out = []
    for kind in KINDS:
        s = _row(conn.execute(
            "SELECT kind, enabled, interval_days, start_date, time_of_day FROM reminder_schedules WHERE user_id = ? AND kind = ?",
            (user_id, kind)).fetchone())
        s["enabled"] = bool(s["enabled"])
        s["label"] = KINDS[kind]["label"]
        s["interval_options"] = [{"days": d, "label": INTERVAL_LABEL[d]} for d in KINDS[kind]["intervals"]]
        s["next_dates"] = upcoming(s, now)
        out.append(s)
    return out


class ReminderError(ValueError):
    pass


def update_schedule(conn, user_id: str, kind: str, body: dict) -> None:
    if kind not in KINDS:
        raise ReminderError("ไม่รู้จักการแจ้งเตือนประเภทนี้")
    ensure_defaults(conn, user_id)
    cur = _row(conn.execute("SELECT * FROM reminder_schedules WHERE user_id = ? AND kind = ?", (user_id, kind)).fetchone())
    enabled = body.get("enabled", cur["enabled"])
    interval = body.get("interval_days", cur["interval_days"])
    start = body.get("start_date", cur["start_date"])
    tod = body.get("time_of_day", cur["time_of_day"])
    if not isinstance(enabled, (bool, int)):
        raise ReminderError("ค่าการเปิด/ปิดไม่ถูกต้อง")
    if isinstance(interval, bool) or interval not in KINDS[kind]["intervals"]:
        raise ReminderError("กรุณาเลือกความถี่ที่มีให้เลือก")
    if not isinstance(tod, str) or not TIME_RE.match(tod[:5]):
        raise ReminderError("กรุณาเลือกเวลาให้ถูกต้อง")
    try:
        start_d = date.fromisoformat(str(start)[:10])
    except ValueError:
        raise ReminderError("กรุณาเลือกวันเริ่มให้ถูกต้อง") from None
    if abs((start_d - now_bkk().date()).days) > 366:
        raise ReminderError("วันเริ่มต้องอยู่ภายใน 1 ปีจากวันนี้")
    conn.execute(
        "UPDATE reminder_schedules SET enabled = ?, interval_days = ?, start_date = ?, time_of_day = ?, updated_at = ? "
        "WHERE user_id = ? AND kind = ?",
        (int(bool(enabled)), interval, start_d.isoformat(), tod[:5], now_iso(), user_id, kind),
    )
    conn.commit()


def _done_since(conn, user_id: str, kind: str, since: datetime) -> bool:
    since_utc = since.astimezone(timezone.utc).isoformat()
    if kind == "assessment":
        q = "SELECT 1 FROM assessments WHERE user_id = ? AND status = 'completed' AND completed_at >= ? LIMIT 1"
    else:
        q = "SELECT 1 FROM journal_entries WHERE user_id = ? AND created_at >= ? LIMIT 1"
    return conn.execute(q, (user_id, since_utc)).fetchone() is not None


def generate_for_user(conn, user_id: str, now: datetime | None = None) -> int:
    """สร้างแจ้งเตือนของรอบล่าสุดที่ถึงเวลาแล้ว (ถ้ายังไม่มี) คืนจำนวนที่สร้าง"""
    now = now or now_bkk()
    ensure_defaults(conn, user_id)
    made = 0
    for s in conn.execute(
        "SELECT kind, enabled, interval_days, start_date, time_of_day FROM reminder_schedules WHERE user_id = ? AND enabled = 1",
        (user_id,),
    ).fetchall():
        s = _row(s)
        if s["kind"] not in KINDS:
            continue
        occ = latest_due(s, now)
        if occ is None:
            continue
        k = KINDS[s["kind"]]
        ntype = f"{s['kind']}_reminder"
        scheduled = occ.astimezone(timezone.utc).isoformat()
        if conn.execute("SELECT 1 FROM notifications WHERE user_id = ? AND type = ? AND scheduled_at = ?",
                        (user_id, ntype, scheduled)).fetchone():
            continue
        skipped = _done_since(conn, user_id, s["kind"], occ - k["skip_within"])
        conn.execute(
            "INSERT INTO notifications (notification_id, user_id, type, title, body, scheduled_at, sent_at, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, user_id, ntype, k["title"], k["body"], scheduled, now_iso(),
             "skipped" if skipped else "sent", now_iso()),
        )
        made += 0 if skipped else 1
    conn.commit()
    return made


def mark_done(conn, user_id: str, kind: str) -> None:
    """ทำเรื่องนั้นแล้ว -> แจ้งเตือนเรื่องนั้นที่ค้างอยู่ถือว่าอ่านแล้ว"""
    conn.execute("UPDATE notifications SET status = 'read' WHERE user_id = ? AND type = ? AND status IN ('sent', 'pending')",
                 (user_id, f"{kind}_reminder"))
