"""v99: ซึมเศร้าหลังคลอด / หนี้ผ่อนไม่ไหว ได้ทางช่วย"""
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


cases = [("เพิ่งคลอดลูก ร้องไห้ทุกวัน รู้สึกไม่ผูกพันกับลูกเลย", U.POSTPARTUM_LINE), ("หลังคลอดมาเดือนนึง เศร้ามาก", U.POSTPARTUM_LINE),
         ("มีหนี้บัตรเครดิตเยอะมาก ผ่อนไม่ไหวแล้ว เครียดจนนอนไม่หลับ", U.DEBT_LINE), ("ผ่อนไม่ไหวแล้ว หนี้สินเชื่อ", U.DEBT_LINE)]
for q, line in cases:
    r = U.safety_lines(["หนักใจมากเลยนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
for q in ["แม่คลอดน้องแล้ว ดีใจมาก", "เพื่อนยืมเงินไม่คืน", "ลูกร้องไห้ทั้งคืน", "จ่ายค่าเทอมไม่ทัน"]:
    r = U.safety_lines(["หนักใจมากเลยนะครับ"], H(q))
    check("ไม่ใส่: " + q, r == ["หนักใจมากเลยนะครับ"], r)
for line in [U.POSTPARTUM_LINE, U.DEBT_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
