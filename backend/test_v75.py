"""v75: ใครโกรธใคร ("โมโหน้องมาก") / คำถามให้วัดความอาย / "ปีนปีนหนึ่ง"

รัน: python -m backend.test_v75
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


out = U.fix_anger_direction(["น้องโมโหทำให้คุณรู้สึกไม่สบายใจเลยนะครับ"], "โมโหน้องมาก")
check("โมโหน้อง -> ไม่เขียนว่าน้องโมโห", not any("น้องโมโห" in p for p in out) and "คุณโมโหน้อง" in out[0], out)
out = U.fix_anger_direction(["น้องโมโหคงทำให้กลัวนะครับ"], "น้องโมโหใส่เรา")
check("ผู้ใช้พูดเองว่าน้องโมโห -> ไม่แตะ", out == ["น้องโมโหคงทำให้กลัวนะครับ"], out)
out = U.plain_question(["ตอนนี้ทุกคนหัวเราะกันดังแค่ไหนครับ"], [])
check("ไม่ถามว่าหัวเราะดังแค่ไหน", "ดังแค่ไหน" not in " ".join(out), out)
out = U.plain_question(["ตอนนี้คุณรู้สึกอายมากขนาดไหนครับ"], [])
check("ไม่ถามว่าอายมากขนาดไหน", "ขนาดไหน" not in " ".join(out), out)
check("ปีนปีนหนึ่ง -> ปีหนึ่ง", U._tidy("แอบชอบเพื่อนมาปีนปีนหนึ่งแล้วนะครับ") == "แอบชอบเพื่อนมาปีหนึ่งแล้วนะครับ")
check("คนคนหนึ่ง ไม่แตะ", U._tidy("เขาเป็นคนคนหนึ่งที่สำคัญนะครับ") == "เขาเป็นคนคนหนึ่งที่สำคัญนะครับ")
H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731
out = U.no_known_subject_q(["วิชาไหนที่กังวลที่สุดครับ"], H("พรุ่งนี้สอบฟิสิกส์ อ่านไม่ทันเลย"))
check("บอกวิชาแล้ว -> ไม่ถามวิชาไหน", "วิชาไหน" not in out[0] and "ฟิสิกส์" in out[0], out)
out = U.no_known_subject_q(["วิชาไหนที่กังวลที่สุดครับ"], H("การบ้านเยอะ", "ประมาณห้าวิชา"))
check("หลายวิชา -> ถามวิชาไหนได้", out == ["วิชาไหนที่กังวลที่สุดครับ"], out)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
