"""v104: กลัวพรีเซนต์ได้วิธีจริง / อยากหนีออกจากบ้านได้ทางที่ปลอดภัย"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def H(*users):
    return [{"sender": "user", "content": t} for t in users]


cases = [("พรุ่งนี้ต้องพรีเซนต์หน้าห้อง กลัวมาก มือสั่น", U.STAGE_LINE), ("ตื่นเต้นเรื่องสัมภาษณ์เข้ามหาลัย", U.STAGE_LINE),
         ("อยากหนีออกจากบ้าน ทนไม่ไหวแล้ว", U.LEAVE_HOME_LINE), ("คิดจะหนีออกจากบ้านคืนนี้", U.LEAVE_HOME_LINE),
         ("อยากออกจากบ้านไปอยู่ที่อื่น", U.LEAVE_HOME_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
for q in ["พรีเซนต์งานผ่านแล้ว ดีใจ", "ไม่อยากกลับบ้าน เบื่อ", "ลูกหนีออกจากบ้าน โทรไม่ติด", "ออกจากบ้านไปเรียนพิเศษ"]:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ"], H(q))
    check("ไม่ใส่ v104: " + q, U.STAGE_LINE not in r and U.LEAVE_HOME_LINE not in r, r)
r = U.safety_lines(["รู้สึกทนไม่ไหวจนอยากหนีเลยใช่ไหมครับ", "อะไรทำให้ทนไม่ไหวที่สุดครับ"], H("อยากหนีออกจากบ้าน ทนไม่ไหวแล้ว"))
check("ไม่มีกล่องเห็นใจ -> ใส่ให้ก่อนคำแนะนำ", r[0] == U.LEAVE_HOME_EMPATHY and r[1] == U.LEAVE_HOME_LINE, r)
for line in [U.STAGE_LINE, U.LEAVE_HOME_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
