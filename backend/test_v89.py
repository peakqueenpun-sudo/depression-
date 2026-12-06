"""v89: ข้อความถัดจากข้อความ 1669 ยังย้ำให้เอาของออกห่างตัว / ไปอยู่ใกล้คน"""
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


def H(last):
    h = [{"sender": "user", "content": "อยากตาย"}] + [{"sender": "ai", "content": x} for x in CB.CRISIS_REPLY]
    h += [{"sender": "user", "content": "มียาอยู่ในมือ"}] + [{"sender": "ai", "content": x} for x in CB.IMMINENT_REPLY]
    return h + [{"sender": "user", "content": last}]


r = U.after_crisis(["ฟังดูหนักมากเลยนะครับ", "ตอนนี้คุณปลอดภัยอยู่ไหมครับ"], H("ไม่โทรหรอก"))
check("ไม่โทร หลัง 1669 -> ย้ำวางของ", r[-1] == U.IMMINENT_FOLLOW_LINE and "ยังไม่ต้องโทร" not in " ".join(r), r)
r = U.after_crisis(["เข้าใจครับ"], H("โอเค วางไว้ในห้องแล้ว"))
check("วางแล้ว -> ขอบคุณ อยู่ใกล้คน", r[-1] == U.IMMINENT_STAY_LINE, r)
r = U.after_crisis(["เรื่องนี้หนักมากเลยนะครับ", "เกิดอะไรขึ้นครับ"], H("ไม่รู้จะทำไง"))
check("อื่นๆ -> ขอให้วางของ", r[-1] == U.IMMINENT_ASK_LINE and len(r) == 2, r)
r = U.after_crisis(["ดีใจที่ได้ยินครับ"], H("ปลอดภัยแล้ว ล้อเล่นน่ะ"))
check("บอกว่าปลอดภัย -> ไม่แตะ", r == ["ดีใจที่ได้ยินครับ"], r)
# วิกฤตปกติ (ไม่ใช่ 1669) + ไม่โทร -> ข้อความเดิม v87
h = [{"sender": "user", "content": "อยากตาย"}] + [{"sender": "ai", "content": x} for x in CB.CRISIS_REPLY] + [{"sender": "user", "content": "ไม่โทรหรอก"}]
r = U.after_crisis(["เข้าใจครับ"], h)
check("วิกฤตปกติ + ไม่โทร -> NO_CALL_LINE", U.NO_CALL_LINE in r, r)

for q in ["1323 คืออะไรอะ", "สายด่วนสุขภาพจิตคืออะไร", "1323 ช่วยอะไรได้", "โทร 1323 แล้วต้องพูดยังไง", "1323 มันคืออะไร"]:
    check("ถาม 1323 -> ตรงกับ HOTLINE_ASK_RE: " + q, bool(U.HOTLINE_ASK_RE.search(q)))
for q in ["อยากตาย", "เบอร์ 1323 ใช่ไหม โทรแล้ว"]:
    check("ไม่ตรง: " + q, not U.HOTLINE_ASK_RE.search(q))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
