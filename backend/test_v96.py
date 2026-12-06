"""v96: ถูกบังคับให้ส่งคำตอบข้อสอบ -> ปฏิเสธได้ + บอกครู"""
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


for q in ["เพื่อนบังคับให้ส่งคำตอบข้อสอบให้", "เพื่อนขู่ว่าถ้าไม่ให้ลอกจะเลิกคบ", "โดนเพื่อนกดดันให้ช่วยโกงข้อสอบ"]:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, U.CHEAT_LINE in r and len(r) <= 3, r)
for q in ["ข้อสอบยากมาก", "ครูให้ส่งการบ้านพรุ่งนี้", "เพื่อนชวนไปติวข้อสอบ", "ส่งคำตอบผิดไปข้อนึง"]:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ"], H(q))
    check("ไม่ใส่: " + q, r == ["ฟังดูหนักใจเลยนะครับ"], r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.CHEAT_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.CHEAT_LINE))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
