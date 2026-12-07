"""v117: ข้อความเดียวเข้าหลายเงื่อนไข -> ประโยคความปลอดภัยที่ใส่ก่อน (เช่น 1669) ไม่หายเพราะคำตอบความรู้"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def H(*users):
    return [{"sender": "user", "content": t} for t in users]


r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นบ่อยไหมครับ"], H("ใจสั่น หายใจไม่ทัน มีวิธีหายใจไหม"))
check("หายใจไม่ทัน + ขอวิธีหายใจ -> มีทั้ง 1669 และวิธีหายใจ", U.PANIC_CHEST_LINE in r and U.BREATH_HOW_LINE in r and len(r) <= 3, r)
r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นบ่อยไหมครับ"], H("มีวิธีหายใจให้ใจเย็นลงไหม"))
check("ขอวิธีหายใจอย่างเดียว -> ความเห็นใจ+วิธี+คำถาม", r == ["ฟังดูหนักใจเลยนะครับ", U.BREATH_HOW_LINE, "เป็นบ่อยไหมครับ"], r)
r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นบ่อยไหมครับ"], H("ใจสั่น หายใจไม่ทัน ตอนนี้ทำไงดี"))
check("หายใจไม่ทันอย่างเดียว -> 1669", U.PANIC_CHEST_LINE in r and len(r) <= 3, r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
