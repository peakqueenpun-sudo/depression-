"""v31 ทดสอบปฏิทินแจ้งเตือน: python -m backend.test_reminders"""
import sqlite3
from datetime import date, datetime, timedelta

from .db import SCHEMA
from .reminders import BKK, ReminderError, generate_for_user, latest_due, list_schedules, mark_done, update_schedule, upcoming

ok = True


def check(name, cond):
    global ok
    print(("  ✓ " if cond else "  ✗ ") + name)
    ok = ok and cond


conn = sqlite3.connect(":memory:")
conn.row_factory = sqlite3.Row
conn.executescript(SCHEMA)
conn.execute("INSERT INTO users (user_id, display_name, email, password_hash, created_at, updated_at) VALUES ('u1', 'ทดสอบ', 'a@b.c', 'x', '2026-01-01', '2026-01-01')")

S = lambda **kw: {"enabled": True, "interval_days": 14, "start_date": "2026-11-01", "time_of_day": "19:00", **kw}
at = lambda d, hh=12: datetime(*map(int, d.split("-")), hh, 0, tzinfo=BKK)

print("คำนวณวัน")
check("ก่อนวันเริ่ม -> ยังไม่เตือน", latest_due(S(), at("2026-10-30")) is None)
check("วันเริ่มแต่ยังไม่ถึงเวลา -> ยังไม่เตือน", latest_due(S(), at("2026-11-01", 12)) is None)
check("วันเริ่มหลังเวลา -> เตือนรอบแรก", latest_due(S(), at("2026-11-01", 20)).date() == date(2026, 11, 1))
check("วันที่ 10 -> ยังเป็นรอบแรก", latest_due(S(), at("2026-11-10")).date() == date(2026, 11, 1))
check("ครบ 14 วันก่อนเวลา -> ยังเป็นรอบแรก", latest_due(S(), at("2026-11-15", 12)).date() == date(2026, 11, 1))
check("ครบ 14 วันหลังเวลา -> รอบสอง", latest_due(S(), at("2026-11-15", 20)).date() == date(2026, 11, 15))
check("ปิดไว้ -> ไม่เตือน", latest_due(S(enabled=False), at("2026-11-20")) is None)
check("ครั้งถัดไป 3 ครั้ง ห่างกัน 14 วัน", upcoming(S(), at("2026-11-02")) == ["2026-11-15", "2026-11-29", "2026-12-13"])
check("วันนี้ก่อนเวลา -> นับวันนี้", upcoming(S(), at("2026-11-15", 10))[0] == "2026-11-15")

print("ตั้งค่า")
sch = list_schedules(conn, "u1")
check("ค่าเริ่มต้น: 2 เรื่อง ทุก 2 สัปดาห์", [s["kind"] for s in sch] == ["assessment", "journal"] and all(s["interval_days"] == 14 for s in sch))
for bad in ({"interval_days": 3}, {"time_of_day": "25:00"}, {"start_date": "x"}, {"start_date": "2030-01-01"}):
    try:
        update_schedule(conn, "u1", "assessment", bad)
        check(f"ปฏิเสธ {bad}", False)
    except ReminderError:
        check(f"ปฏิเสธ {bad}", True)
start = (datetime.now(BKK).date() - timedelta(days=14)).isoformat()
update_schedule(conn, "u1", "assessment", {"start_date": start, "time_of_day": "00:00", "interval_days": 14})
update_schedule(conn, "u1", "journal", {"start_date": start, "time_of_day": "00:00", "interval_days": 7})

print("สร้างแจ้งเตือน")
check("ถึงเวลา -> สร้าง 2 รายการ", generate_for_user(conn, "u1") == 2)
check("เรียกซ้ำ -> ไม่สร้างซ้ำ", generate_for_user(conn, "u1") == 0)
mark_done(conn, "u1", "assessment")
st = dict(conn.execute("SELECT type, status FROM notifications").fetchall())
check("ทำ 9Q แล้ว -> แจ้งเตือน 9Q อ่านแล้ว แต่บันทึกยังค้าง", st == {"assessment_reminder": "read", "journal_reminder": "sent"})

conn.execute("DELETE FROM notifications")
conn.execute("INSERT INTO journal_entries (entry_id, user_id, mood, content, created_at) VALUES ('e1', 'u1', 3, '', ?)",
             (datetime.now(BKK).isoformat(),))
generate_for_user(conn, "u1")
st = dict(conn.execute("SELECT type, status FROM notifications").fetchall())
check("เพิ่งเขียนบันทึก -> ไม่เตือนเรื่องบันทึก (skipped)", st.get("journal_reminder") == "skipped")

print("\nผล: " + ("ผ่านทั้งหมด" if ok else "มีข้อไม่ผ่าน"))
raise SystemExit(0 if ok else 1)
