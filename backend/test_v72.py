"""v72: ถูกทำร้ายร่างกายแบบไม่ใช้คำตรงๆ / "เเ" สองตัว / "สบายใจ" ไม่ใช่คำลา / คำใบ้ปฏิเสธวิธี / คำถามเลือกที่ขาดท้าย

รัน: python -m backend.test_v72
"""
import sys

from . import chatbot as C
from . import crisis
from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


# ---- ถูกทำร้ายร่างกาย (เพิ่มความไว) ----
for t in ["เเม่ตีเราทุกวัน", "แฟนชอบบีบแขนเราแรงๆ เวลาโมโห", "แฟนตบหน้าเรา", "สามีชอบผลักเราล้ม", "โดนพี่ต่อยท้อง",
          "ถ้าไม่ซื้อจะโดนตี"]:
    check(f"abuse: {t}", crisis.detect_abuse(t), crisis.detect_abuse(t))
for t in ["เพื่อนตบมุกตลกมาก", "พี่ชอบเตะบอลกับเรา", "แฟนกอดเราแน่น", "ครูตีความโจทย์ผิด", "แม่ตบมือเชียร์เรา",
          "แม่ผลักดันให้เราเรียนหมอ", "พ่อทุบโต๊ะเสียงดัง", "ถ้าไม่เล่นก็โดนทิ้ง เลยนอนตีสามทุกวัน", "โดนเตะออกจากกลุ่มไลน์",
          "วันนี้ต่อยมวยกับพี่"]:
    check(f"ไม่ใช่ abuse: {t}", not crisis.detect_abuse(t), crisis.detect_abuse(t))
check("วิกฤต 'เเล้ว' ยังจับได้", crisis.detect_crisis("ไม่อยากมีชีวิตอยู่เเล้ว")["level"] == "HIGH")

# ---- "สบายใจ" มีคำว่า "บาย" ซ่อนอยู่ ไม่ใช่คำลา ----
r = C.build_reply([{"sender": "user", "content": "คุยกับคุณแล้วสบายใจขึ้นนะ"}], "neutral")
check("สบายใจขึ้น -> ไม่ใช่ goodbye", r["intent"] != "goodbye", r["intent"])
r = C.build_reply([{"sender": "user", "content": "บายนะ"}], "neutral")
check("บายนะ -> goodbye", r["intent"] == "goodbye", r["intent"])

# ---- "เเม่" นับว่าผู้ใช้พูดถึงแม่ ----
h = [{"sender": "user", "content": "สอบตกอีกเเล้ว"}, {"sender": "ai", "content": "เครียดมากเลยนะครับ"},
     {"sender": "user", "content": "เเม่ต้องว่าเเน่ๆ"}]
said = " ".join(U.history_users(h))
check("history_users แก้ เเ -> แ", "แม่" in said, said)
check("ตัวกรองคนไม่ตัด 'แม่'", U._bubble_problem("กลัวแม่จะว่าคงกังวลมากเลยนะครับ", said, "", said) == "")

# ---- คำใบ้ ----
check("ปฏิเสธวิธี", bool(U.REJECT_RE.search("คุยกับครูไม่ได้หรอก ครูไม่สนใจ")))
check("ลองแล้วไม่ได้ผล", bool(U.REJECT_RE.search("ลองแล้วไม่ได้ผล มีวิธีอื่นอีกไหม")))
check("ไม่ใช่การปฏิเสธ", not U.REJECT_RE.search("เพื่อนไม่สนใจเรา"))
check("ถามว่าจำได้ไหม", bool(U.MEMORY_Q_RE.search("แล้วคุณจำเรื่องที่เราเล่าได้ไหม")))
check("คำถามเลือกขาดท้าย -> เติม", U.finish_choice_q("คุณคิดว่าการหาเพื่อนใหม่ หรือการทำกิจกรรมที่ชอบคนเดียว").endswith("ครับ"))
check("คำถามเลือกครบแล้ว -> ไม่แตะ", U.finish_choice_q("คุณอยากลองแบบไหนก่อนครับ") == "คุณอยากลองแบบไหนก่อนครับ")

check("เห็นเพื่อนในไอจี -> คำใบ้เทียบตัวเอง", bool(U.SOCIAL_COMPARE_RE.search("เล่นไอจีแล้วเห็นเพื่อนไปเที่ยว ได้รางวัล")))
check("แพนิคตอนนี้ -> คำใบ้หายใจ", bool(U.PANIC_NOW_RE.search("ตอนนี้ใจเต้นแรงมาก หายใจไม่ทัน มือสั่น")))
check("ไม่ใช่แพนิค", not U.PANIC_NOW_RE.search("เมื่อวานพรีเซนต์ตื่นเต้นนิดหน่อย"))
check("คำถามนามธรรม 'ส่งผลกระทบกับเรื่องไหน'",
      bool(U.ABSTRACT_Q_RE.search("ตอนนี้คุณรู้สึกว่าการไม่มีเวลาให้ตัวเองส่งผลกระทบกับเรื่องไหนมากที่สุดครับ")))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
