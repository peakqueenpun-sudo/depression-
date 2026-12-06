"""v77: ตัดท่อนซ้ำแล้วเหลือ "เลยนะครับ" ลอยๆ / ไม่ไล่ทวนเรื่องเก่าทุกรอบ

รัน: python -m backend.test_v77
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


h = [{"sender": "user", "content": "ไม่มีใครคุยด้วย"},
     {"sender": "ai", "content": "ไม่มีใครให้คุยด้วยทำให้คุณรู้สึกเหงามากๆ เลยนะครับ"},
     {"sender": "user", "content": "เพื่อนก็มีแต่ไม่สนิท"}]
out = U._drop_repeats(["เพื่อนมีอยู่แต่ไม่สนิท ทำให้คุณรู้สึกเหงามากๆ เลยนะครับ"], h)
check("ไม่เหลือ 'เลยนะครับ' ลอยๆ", out and not out[0].endswith(" เลยนะครับ") and out[0].endswith("ครับ"), out)
out = U._drop_repeats(["การไม่มีใครให้คุยด้วยทำให้คุณรู้สึกเหงามากๆ เลยนะครับ แล้วพอคุณบอกว่าไม่รู้จะทำอะไรต่อ คุณคงไม่รู้จะเริ่มยังไงใช่ไหมครับ"], h)
check("ไม่ขึ้นต้นกล่องด้วย 'เลยนะครับ'", not any(p.startswith("เลยนะครับ") for p in out), out)
check("คำสั่ง: ไม่ไล่ทวนเรื่องเก่า", "เรื่องเก่าที่คุยกันแล้วไม่ต้องไล่ทวนทุกรอบ" in U.SYSTEM)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
