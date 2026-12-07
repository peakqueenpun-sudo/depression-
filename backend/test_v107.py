"""v107: ต่อจากข้อความวิกฤตแบบช่วยคนอื่น -> ตอบเรื่องความลับ/บอกผู้ปกครอง และถามความปลอดภัยของคนนั้น"""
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


def H(first, second):
    h = [{"sender": "user", "content": first}]
    h += [{"sender": "ai", "content": p} for p in [CB.CRISIS_HELPER_FIRST] + CB.CRISIS_REPLY[1:]]
    h.append({"sender": "user", "content": second})
    return h


r = U.after_crisis(["คุณคงกังวลมากนะครับ", "ควรทำตามที่เขาขอไหมครับ"], H("เพื่อนส่งข้อความมาว่าไม่อยากอยู่แล้ว เราควรทำไง", "แต่เพื่อนขอไม่ให้บอกใคร"))
check("เพื่อนขอให้เก็บความลับ", U.HELPER_SECRET_LINE in r and U.OTHER_SAFE_Q in r and not any("ทำตามที่เขาขอ" in x for x in r), r)
r = U.after_crisis(["เรื่องนี้ต้องระวังนะครับ"], H("เป็นครู เห็นรอยกรีดที่แขนนักเรียน ควรทำยังไงดี", "แล้วต้องบอกผู้ปกครองเขาไหม"))
check("ครูถามว่าบอกผู้ปกครองไหม", U.HELPER_TELL_LINE in r and U.OTHER_SAFE_Q in r, r)
r = U.after_crisis(["เข้าใจครับ", "ตอนนี้คุณปลอดภัยไหมครับ"], H("ลูกสาวพูดว่าอยากตาย แม่ควรทำยังไง", "เขาร้องไห้อยู่ในห้อง"))
check("ไม่ถามผู้ใช้ว่าปลอดภัยไหม -> ถามถึงเขา", U.OTHER_SAFE_Q in r and "ตอนนี้คุณปลอดภัยไหมครับ" not in r, r)
for line in [U.HELPER_SECRET_LINE, U.HELPER_TELL_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))
check("เครื่องหมายตรงกับกล่องแรก", U.HELPER_MARK in CB.CRISIS_HELPER_FIRST)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
