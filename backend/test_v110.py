"""v110: นอนไม่หลับ + ลองวิธีเดิมแล้วไม่ได้ผล -> ได้วิธีใหม่ ไม่ถามว่าลองอะไรอื่นไหม"""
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


for h in [H("เครียดจนนอนไม่หลับ", "ลองงดกาแฟกับงดจอแล้ว ก็ยังไม่หลับ"), H("คิดมากจนนอนไม่หลับ", "ลองแล้ว ไม่ได้ผล")]:
    r = U.safety_lines(["ยังไม่หลับคงเหนื่อยมากนะครับ", "ลองทำอะไรอื่นบ้างไหมครับ"], h)
    check("ได้วิธีใหม่: " + h[-1]["content"], U.SLEEP_NEXT_LINE in r, r)
r = U.safety_lines(["ลองทำอะไรอื่นเพื่อผ่อนคลายบ้างไหมครับ"], H("เครียดจนนอนไม่หลับ", "ลองงดกาแฟกับงดจอแล้ว ก็ยังไม่หลับ"))
check("มีกล่องเห็นใจ + ไม่ถามว่าลองอะไรอื่น", r[0].startswith("ลองแล้วยังไม่ได้ผล") and not any("ลองทำอะไร" in x for x in r), r)
for h in [H("โกรธง่าย", "ลองนับหนึ่งถึงสิบแล้ว ไม่ได้ผล"), H("นอนไม่หลับ มีวิธีไหม")]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], h)
    check("ไม่ใส่: " + h[-1]["content"], U.SLEEP_NEXT_LINE not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.SLEEP_NEXT_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.SLEEP_NEXT_LINE))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
