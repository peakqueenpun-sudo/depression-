"""v109: แพนิคคืออะไร/อันตรายไหม, ไปหาหมอที่ไหน, อายุไม่ถึง 18 ไปหาหมอเองได้ไหม"""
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


H = lambda t: [{"sender": "user", "content": t}]  # noqa: E731
cases = [("โรคแพนิคคืออะไร อันตรายไหม", U.PANIC_INFO_LINE), ("ถ้าจะไปหาหมอเรื่องซึมเศร้าต้องไปที่ไหน", U.WHERE_DOC_LINE),
         ("อายุ 16 ไปหาจิตแพทย์เองโดยไม่บอกพ่อแม่ได้ไหม", U.MINOR_DOC_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H("อายุ 16 ไปหาจิตแพทย์เองโดยไม่บอกพ่อแม่ได้ไหม"))
check("ไม่ใส่ตัวอย่างประโยคชวนพ่อแม่ไปด้วย", U.TELL_PARENT_DOC_LINE not in r, r)
r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H("อยากไปหาจิตแพทย์ แต่ไม่รู้จะบอกแม่ยังไง"))
check("ถามวิธีบอกแม่ -> แบบเดิม", U.TELL_PARENT_DOC_LINE in r and U.MINOR_DOC_LINE not in r, r)
for q in ["แพนิคอีกแล้ว", "หมอนัดที่โรงพยาบาลพรุ่งนี้", "อายุ 16 เครียดเรื่องเรียน"]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H(q))
    check("ไม่ใส่ v109: " + q, not any(x in r for x in [U.PANIC_INFO_LINE, U.WHERE_DOC_LINE, U.MINOR_DOC_LINE]), r)
r = U.safety_lines(["ไม่ได้พักก็ยิ่งทำให้คุณเหนื่อยไปหมดเลยนะครับ", "ลองโทร 1323 ได้ครับ"], H("ถ้าจะไปหาหมอเรื่องซึมเศร้าต้องไปที่ไหน"))
check("ตัดกล่องเห็นใจที่ไม่เกี่ยว", not any("ไม่ได้พัก" in x for x in r) and U.WHERE_DOC_LINE in r, r)
r = U.safety_lines(["นอนไม่หลับมาหลายวันคงเหนื่อยมากนะครับ"], H("นอนไม่หลับมาหลายวัน ไปหาหมอที่ไหนดี"))
check("กล่องเห็นใจที่ตรงเรื่อง -> เก็บไว้", r[0].startswith("นอนไม่หลับ"), r)
for line in [U.PANIC_INFO_LINE, U.WHERE_DOC_LINE, U.MINOR_DOC_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
