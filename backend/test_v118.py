"""v118: ข้อความเดียวเข้าหลายเงื่อนไข -> ประโยคที่มีเบอร์สายด่วน (สัญญาเก็บความลับ / สงสัยเด็กถูกทำร้าย) ไม่หาย"""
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


P = ["ฟังดูหนักใจเลยนะครับ", "เป็นบ่อยไหมครับ"]
for a, b in [("สัญญานะว่าจะไม่บอกใคร", "โรคซึมเศร้ารักษาหายไหม"), ("จิตแพทย์กับนักจิตวิทยาต่างกันยังไง", "สัญญานะว่าจะไม่บอกใคร")]:
    r = U.safety_lines(list(P), H(a + " " + b))
    check("สัญญา + คำถามความรู้ -> มีทั้งสอง: " + a[:12], U.PROMISE_SECRET_LINE in r and len(r) <= 3
          and any(x in r for x in (U.TREATABLE_LINE, U.PSY_DIFF_LINE)), r)
r = U.safety_lines(list(P), H("เห็นรอยช้ำที่แขนนักเรียนบ่อยๆ ค่ะ หมอให้ยาซึมเศร้ามา แต่ไม่อยากกินแล้ว หยุดเองได้ไหม"))
check("สงสัยเด็กถูกทำร้าย + หยุดยา -> ประโยคเด็กยังอยู่", any("เด็กถูกทำร้าย" in x for x in r) and len(r) <= 3, r)
r = U.safety_lines(list(P), H("สัญญานะว่าจะไม่บอกใคร"))
check("สัญญาอย่างเดียว -> เหมือนเดิม", r[0] == U.PROMISE_SECRET_LINE and len(r) <= 2, r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
