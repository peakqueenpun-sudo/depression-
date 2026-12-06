"""v86: ผู้ใช้เป็นพ่อแม่เอง / พูดว่า "กลับบ้าน" -> คำตอบไม่ถูกตัดจนตกไปคำตอบสำรอง

รัน: python -m backend.test_v86
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


D = {"parts": ["ร่าง"], "intent": "vent", "topic": "family"}
h = [{"sender": "user", "content": x} for x in ("ลูกไม่ยอมไปโรงเรียนมาสามวันแล้ว", "เป็นห่วงลูกมากค่ะ")]
out = {"issues": ["ลูกไม่ไปโรงเรียน | ลูก | กังวล"], "main": 0, "want": "vent", "topic": "family",
       "reply": ["ในฐานะพ่อแม่ คงกังวลมากเลยนะครับ", "ลูกเคยเล่าอะไรให้ฟังบ้างไหมครับ"]}
got, why = U.validate(out, h, D)
check(f"ผู้ใช้เป็นพ่อแม่ -> บอทพูด 'พ่อแม่' ได้ ({why})", got is not None and len(got["parts"]) == 2, why)
h = [{"sender": "user", "content": "กลับบ้านก็ตรวจงานต่อ"}]
out = {"issues": ["ตรวจงาน | งาน | เหนื่อย"], "main": 0, "want": "vent", "topic": "workload",
       "reply": ["ต้องเอางานกลับมาตรวจต่อที่บ้านอีก เหนื่อยมากเลยนะครับ"]}
got, why = U.validate(out, h, D)
check(f"ผู้ใช้พูดว่ากลับบ้าน -> บอทพูด 'ที่บ้าน' ได้ ({why})", got is not None, why)
h = [{"sender": "user", "content": "เพื่อนไม่คุยด้วย"}]
out = {"issues": ["เพื่อน | เพื่อน | เสียใจ"], "main": 0, "want": "vent", "topic": "friend",
       "reply": ["แม่ของคุณรู้เรื่องนี้ไหมครับ"]}
check("ยังตัดคนที่ผู้ใช้ไม่ได้เล่าเหมือนเดิม", U.validate(out, h, D)[0] is None)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
