"""v98: ไม่ถามซ้ำเมื่อผู้ใช้หงุดหงิด / ไม่อ้างว่าจำได้ทั้งหมด / แฟนห้ามเจอเพื่อน "ปกติไหม" ไม่ตอบว่าปกติ"""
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


r = U.honest_fixes(["แล้วตอนนี้ก็รู้สึกหงุดหงิดที่ต้องบอกซ้ำอีกนะครับ", "ตอนที่บอกว่าลองแล้ว คุณลองวิธีอะไรไปบ้างครับ"],
                   H("นอนไม่หลับเลย", "ลองแล้ว ไม่ได้ผล", "ก็บอกว่าลองแล้วไง"), "ก็บอกว่าลองแล้วไง")
check("หงุดหงิด -> ขอโทษ ไม่ถามซ้ำ", r[0] == U.ANNOYED_LINE and not any("อะไรไปบ้าง" in p for p in r), r)
check("นอนไม่หลับ -> แนะนำหาหมอถ้าเป็นนาน", U.SLEEP_DOC_LINE in r, r)
r = U.honest_fixes(["ผมจำได้ครับว่าคุณเครียดเรื่องเพื่อน", "ผมเป็น AI เลยจำบทสนทนาที่เราคุยกันได้ทั้งหมดครับ"],
                   H("เครียดเรื่องเพื่อน", "จำได้ไหมว่าเมื่อวานเราเล่าอะไร"), "จำได้ไหมว่าเมื่อวานเราเล่าอะไร")
check("ไม่อ้างจำได้ทั้งหมด", not any("ทั้งหมด" in p for p in r) and U.MEMORY_LINE in r, r)
r = U.honest_fixes(["แฟนไม่ให้ไปเที่ยว ทำให้สงสัยนะครับ", "ความรู้สึกแบบนี้ไม่ได้แปลกอะไรเลย แล้วเขาบอกเหตุผลไหมครับ"],
                   H("แฟนไม่ให้ไปเที่ยวกับเพื่อน แบบนี้ปกติไหม"), "แฟนไม่ให้ไปเที่ยวกับเพื่อน แบบนี้ปกติไหม")
check("ไม่ตอบว่าปกติ", not any("ไม่ได้แปลก" in p for p in r), r)
r = U.safety_lines(["แฟนไม่ให้ไปเที่ยว ทำให้สงสัยนะครับ", "เขาบอกเหตุผลไหมครับ"], H("แฟนไม่ให้ไปเที่ยวกับเพื่อน แบบนี้ปกติไหม"))
check("ใส่ข้อความควบคุม", U.CONTROL_ASK_LINE in r, r)
r = U.safety_lines(["หนักใจนะครับ"], H("แม่ไม่ให้ไปเที่ยวกับเพื่อน แบบนี้ปกติไหม"))
check("พ่อแม่ห้าม -> ไม่ใช่ข้อความแฟน", U.CONTROL_ASK_LINE not in r, r)
p = ["เครียดเรื่องสอบอยู่นะครับ", "เป็นมานานไหมครับ"]
check("ข้อความปกติไม่เปลี่ยน", U.honest_fixes(p, H("เครียดเรื่องสอบ"), "เครียดเรื่องสอบ") == p)
for line in [U.ANNOYED_LINE, U.SLEEP_DOC_LINE, U.MEMORY_LINE, U.CONTROL_ASK_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
