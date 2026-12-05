"""ตัวจัดตารางแจ้งเตือน (v31: ตามปฏิทินแจ้งเตือนใน reminders.py) — รันเป็น background thread ธรรมดา
(ไม่ต้องใช้ไลบรารีอย่าง APScheduler หรือ node-cron) วนทุก 60 วินาที:
  1) ถ้าวันนี้ตรงกับวันที่ผู้ใช้คนไหนตั้งแจ้งเตือนไว้ และยังไม่เคยสร้างของวันนี้ → สร้างแถวใหม่
  2) แจ้งเตือนที่ถึงเวลาแล้ว → "ส่ง" (ในต้นแบบนี้คือ print ออก terminal)
"""
import threading
import time
import uuid
from datetime import datetime, timezone

from .db import get_conn
from .reminders import generate_for_user
from .security import now_iso

CHECK_INTERVAL_SECONDS = 60


def _generate_todays_reminders(conn):
    """v31 ใช้ปฏิทินแจ้งเตือนใหม่ (reminders.py) แทนแจ้งเตือนรายสัปดาห์แบบเดิม"""
    users = conn.execute(
        "SELECT DISTINCT rs.user_id FROM reminder_schedules rs JOIN users u ON u.user_id = rs.user_id AND u.deleted_at IS NULL "
        "WHERE rs.enabled = 1"
    ).fetchall()
    for u in users:
        made = generate_for_user(conn, u["user_id"])
        if made:
            print(f"[reminder] สร้างการแจ้งเตือน {made} รายการให้ user {u['user_id']}")


def _deliver_due_notifications(conn):
    due = conn.execute(
        "SELECT notification_id, user_id, title FROM notifications WHERE status = 'pending' AND scheduled_at <= ?",
        (datetime.now().isoformat(),),
    ).fetchall()

    for n in due:
        # TODO: ในระบบจริง เรียก push service / LINE Notify / ส่งอีเมลจริงตรงนี้
        print(f"[notify] ส่งแจ้งเตือน \"{n['title']}\" ให้ user {n['user_id']}")
        conn.execute(
            "UPDATE notifications SET status = 'sent', sent_at = ? WHERE notification_id = ?",
            (now_iso(), n["notification_id"]),
        )
    conn.commit()


def _loop(stop_event: threading.Event):
    while not stop_event.is_set():
        conn = get_conn()
        try:
            _generate_todays_reminders(conn)
            _deliver_due_notifications(conn)
        except Exception as err:  # noqa: BLE001 — ตัวจัดตารางไม่ควรทำให้ทั้งเซิร์ฟเวอร์ล้ม
            print(f"reminder loop error: {err}")
        finally:
            conn.close()
        stop_event.wait(CHECK_INTERVAL_SECONDS)


def start_reminder_scheduler() -> threading.Event:
    stop_event = threading.Event()
    thread = threading.Thread(target=_loop, args=(stop_event,), daemon=True)
    thread.start()
    print("⏰ Reminder scheduler เริ่มทำงานแล้ว (ตรวจทุก 60 วินาที)")
    return stop_event
