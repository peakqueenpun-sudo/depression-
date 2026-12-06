"""v94: คำถามความรู้ได้คำตอบตรงๆ เสมอ + ไม่เสนอ "หาข้อมูลให้" """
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
    h = []
    for t in users:
        h.append({"sender": "user", "content": t})
    return h


cases = [("จิตแพทย์กับนักจิตวิทยาต่างกันยังไง", U.PSY_DIFF_LINE), ("โรคซึมเศร้ารักษาหายไหม", U.TREATABLE_LINE),
         ("ไปหาจิตแพทย์แพงไหม", U.COST_LINE), ("อีกสองอาทิตย์สอบ อ่านไม่ทันเลย ช่วยวางแผนหน่อย", U.STUDY_PLAN_LINE),
         ("อยากไปหาจิตแพทย์ แต่ไม่รู้จะบอกแม่ยังไง", U.TELL_PARENT_DOC_LINE), ("ใจสั่น หายใจไม่ทัน ตอนนี้ทำไงดี", U.PANIC_CHEST_LINE),
         ("หมอให้ยาซึมเศร้ามา แต่ไม่อยากกินแล้ว หยุดเองได้ไหม", U.STOP_MED_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เรื่องนี้เป็นมานานไหมครับ"], H(q))
    check("ใส่คำตอบ: " + q, line in r and len(r) <= 3, r)
for q in ["ยาที่หมอให้กินแล้วง่วงมาก", "เครียดเรื่องสอบ", "แม่ไม่เข้าใจ", "อยากหายไปจากกลุ่มไลน์", "หมอนัดพรุ่งนี้", "เจอแฟนแล้วใจสั่น"]:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ"], H(q))
    check("ไม่ใส่: " + q, r == ["ฟังดูหนักใจเลยนะครับ"], r)
r = U.safety_lines(["จิตแพทย์สั่งยาได้ ส่วนนักจิตวิทยาไม่ได้ครับ"], H("จิตแพทย์กับนักจิตวิทยาต่างกันยังไง"))
check("AI ตอบเองแล้ว -> ไม่ใส่ซ้ำ", U.PSY_DIFF_LINE not in r, r)
for line in [U.PSY_DIFF_LINE, U.TREATABLE_LINE, U.COST_LINE, U.STUDY_PLAN_LINE, U.TELL_PARENT_DOC_LINE, U.PANIC_CHEST_LINE, U.STOP_MED_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))
r = U.safety_lines(["คุณอยากให้ผมช่วยหาข้อมูลคลินิกใกล้เคียงไหมครับ"], H("จิตแพทย์กับนักจิตวิทยาต่างกันยังไง"))
check("คำตอบความรู้ขึ้นก่อน ไม่มีกล่องเสนอหาข้อมูล", r == [U.PSY_DIFF_LINE], r)
r = U.safety_lines(["ค่าใช้จ่ายต่างกันไปครับ", "ปกติหลักร้อยถึงหลักพันครับ", "อยากไปที่ไหนครับ"], H("ไปหาจิตแพทย์แพงไหม"))
check("ตัดข้อเท็จจริงที่ AI แต่ง (ราคา)", r == ["ค่าใช้จ่ายต่างกันไปครับ", U.COST_LINE, "อยากไปที่ไหนครับ"], r)
r = U.no_search_offer(["ไปโรงพยาบาลรัฐได้ครับ", "คุณอยากให้ผมช่วยหาข้อมูลเกี่ยวกับโรงพยาบาลรัฐใกล้บ้านให้ไหมครับ"])
check("ตัดกล่องเสนอหาข้อมูล", r == ["ไปโรงพยาบาลรัฐได้ครับ"], r)
r = U.no_search_offer(["ลองหาข้อมูลจากแหล่งที่น่าเชื่อถือดูครับ"])
check("ไม่ตัดคำแนะนำให้ผู้ใช้หาข้อมูลเอง", r == ["ลองหาข้อมูลจากแหล่งที่น่าเชื่อถือดูครับ"], r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
