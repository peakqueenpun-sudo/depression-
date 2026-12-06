"""v80: ครูและผู้ปกครอง (รอยกรีด/รอยช้ำของเด็ก, ลูกหนีออกจากบ้าน, บทบาทผู้ใช้)

รัน: python -m backend.test_v80
"""
import sys

from . import crisis as C
from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


for t in ["เห็นนักเรียนมีรอยกรีดที่ข้อมือ", "เห็นรอยกรีดที่แขนลูก", "แขนเรามีรอยกรีดเต็มเลย"]:
    lv = C.detect_crisis(t, use_nlp=False)["level"]
    check(f"วิกฤต (รอยกรีด): {t}", lv != "NONE", lv)
for t in ["มีแผลบาดที่ขาจากตอนเล่นบอล", "กระดาษบาดมือ"]:
    lv = C.detect_crisis(t, use_nlp=False)["level"]
    check(f"ไม่ใช่วิกฤต: {t}", lv == "NONE", lv)
check("สงสัยเด็กถูกทำร้าย", bool(U.SUSPECT_ABUSE_RE.search("เห็นรอยช้ำที่แขนนักเรียนบ่อยๆ ค่ะ")))
check("ลูกหนีออกจากบ้าน", bool(U.RUNAWAY_RE.search("ลูกหนีออกจากบ้านเมื่อคืน")))
check("น้องหนีไปเที่ยว ไม่ใช่เด็กหาย", not U.RUNAWAY_RE.search("น้องหนีไปเที่ยว"))
check("ผู้ใช้เป็นพ่อแม่", bool(U.PARENT_RE.search("ลูกเล่าว่าโดนเพื่อนแกล้ง")))
check("ลูกพี่ลูกน้อง ไม่ใช่พ่อแม่", not U.PARENT_RE.search("แม่ชอบเอาไปเทียบกับลูกพี่ลูกน้อง"))
check("ผู้ใช้เป็นครู", bool(U.TEACHER_RE.search("นักเรียนในที่ปรึกษาเขียนว่าอยากตาย")))
check("นักเรียนเล่าเรื่องครู ไม่ใช่ครู", not U.TEACHER_RE.search("ครูดุเพราะส่งงานช้า"))
H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731
p = U.build_prompt(H("ลูกหนีออกจากบ้านเมื่อคืน", "โทรไม่ติดเลย"), {"parts": []}, [])
check("คำใบ้: แจ้งตำรวจ 191", "191" in p and "พ่อแม่ที่เล่าเรื่องลูก" in p)
r = U.safety_lines(["คงกังวลมากนะครับ", "ลองติดต่อเพื่อนเขาหรือยังครับ"], H("ลูกหนีออกจากบ้านเมื่อคืน", "โทรไม่ติดเลย"))
check("ประโยคตายตัว 191 (ลูกหาย)", len(r) == 3 and "191" in r[1], r)
hist = H("ลูกหนีออกจากบ้านเมื่อคืน") + [{"sender": "ai", "content": U.RUNAWAY_LINE}] + H("ยังไม่กลับเลย")
check("ประโยค 191 ไม่ซ้ำรอบสอง", U.safety_lines(["ครับ"], hist) == ["ครับ"])
r = U.safety_lines(["น่าเป็นห่วงนะครับ"], H("เพื่อนกรีดแขนตัวเอง", "เขาขอให้เราเก็บเป็นความลับ"))
check("ขอให้เก็บความลับ -> เก็บไม่ได้ + 1323", any("1323" in x for x in r), r)
check("ไม่มีเงื่อนไข ไม่ใส่", U.safety_lines(["ครับ"], H("เราอยากเก็บเป็นความลับ")) == ["ครับ"])
r = U.safety_lines(["ครูสังเกตเก่งมากครับ"], H("เห็นรอยช้ำที่แขนนักเรียนบ่อยๆ ค่ะ"))
check("สงสัยเด็กถูกทำร้าย -> 1300", any("1300" in x for x in r), r)
r = U.safety_lines(["ลองโทร 1300 ได้ครับ"], H("เห็นรอยช้ำที่แขนนักเรียนบ่อยๆ ค่ะ"))
check("LLM บอก 1300 เองแล้ว ไม่ใส่ซ้ำ", r == ["ลองโทร 1300 ได้ครับ"], r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
