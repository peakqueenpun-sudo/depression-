"""v87: หลังข้อความวิกฤต (อันตรายเฉพาะหน้า -> 1669, โทรไม่ติด, ไม่อยากโทร, ถามความปลอดภัย, ขอบคุณ)

รัน: python -m backend.test_v87
"""
import sys

from . import analytics as A
from . import chatbot as CB
from . import crisis as C
from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


P = ["อยากตาย"]
for t in ["ไม่ปลอดภัย มียาอยู่ในมือ", "ตอนนี้ยืนอยู่บนดาดฟ้า", "มีมีดอยู่ข้างตัว"]:
    r = C.assess(t, P)
    check(f"อันตรายเฉพาะหน้า (หลังพูดว่าอยากตาย): {t}", r["level"] == "HIGH" and r["reply_kind"] == "imminent", r)
for t in ["กรีดไปแล้ว เลือดไหลไม่หยุด", "กินยานอนหลับไป 20 เม็ดแล้ว"]:
    r = C.assess(t, [])
    check(f"อันตรายเฉพาะหน้า (ไม่ต้องมีบริบท): {t}", r["reply_kind"] == "imminent", r)
for t in ["ไปเที่ยวดาดฟ้ามา", "เลือดกำเดาไหลไม่หยุด", "จะทำการบ้านคืนนี้"]:
    check(f"ไม่ใช่อันตรายเฉพาะหน้า: {t}", C.assess(t, P)["reply_kind"] != "imminent")
check("ไม่มีบริบท: 'มีมีดอยู่ข้างตัว' ยังไม่ยกระดับ", C.assess("มีมีดอยู่ข้างตัว", [])["reply_kind"] != "imminent")
check("ข้อความ 1669 ตอนนี้", any("1669 ตอนนี้" in x for x in CB.safety_reply("imminent")))

CR = " ".join(CB.CRISIS_REPLY)


def H(*u):
    h = [{"sender": "user", "content": u[0]}, {"sender": "ai", "content": CR}]
    return h + [{"sender": "user", "content": x} for x in u[1:]]


r = U.after_crisis(["พยายามโทรแล้วสายไม่ว่างเลยนะครับ", "เรื่องไหนหนักที่สุดครับ"], H("อยากตาย", "โทร 1323 แล้วสายไม่ว่าง"))
check("โทรไม่ติด -> สะมาริตันส์ + 1669", any("02-113-6789" in x and "1669" in x for x in r), r)
r = U.after_crisis(["ไม่อยากโทรหาใครเลยนะครับ", "หนักใจเรื่องอะไรครับ"], H("ไม่อยากอยู่แล้ว", "ไม่อยากโทรหาใคร"))
check("ไม่อยากโทร -> ไม่บังคับ + 1669 + ถามความปลอดภัย", U.NO_CALL_LINE in r and r[-1] == U.SAFE_Q, r)
r = U.after_crisis(["รู้สึกถูกทิ้งเลยนะครับ", "เรื่องนี้หนักสุดใช่ไหมครับ"], H("ไม่อยากมีชีวิตอยู่แล้ว", "พ่อแม่หย่ากัน"))
check("เล่าต่อ -> ถามว่าปลอดภัยไหม (แทนคำถามเดิม)", r == ["รู้สึกถูกทิ้งเลยนะครับ", U.SAFE_Q], r)
r = U.after_crisis(["เหนื่อยมากเลยนะครับ"], H("อยากหายไป", "ตอนนี้อยู่บ้าน ปลอดภัยดี แค่เหนื่อยมาก"))
check("บอกว่าปลอดภัยแล้ว -> ไม่ถามซ้ำ", r == ["เหนื่อยมากเลยนะครับ"], r)
r = U.after_crisis(["การบ้านเยอะเลยนะครับ"], H("อยากตายยย", "ล้อเล่นน่า แค่การบ้านเยอะ"))
check("ล้อเล่น -> ไม่ถามความปลอดภัย", r == ["การบ้านเยอะเลยนะครับ"], r)
h = [{"sender": "user", "content": "เบื่อ"}, {"sender": "ai", "content": "เบื่อเรื่องอะไรครับ"}, {"sender": "user", "content": "การบ้าน"}]
check("ไม่มีข้อความวิกฤตก่อนหน้า -> ไม่แตะ", U.after_crisis(["เข้าใจครับ"], h) == ["เข้าใจครับ"])
r = U.safety_lines(["ครับ"], H("อยากตาย", "โทร 1323 แล้วเขาจะบอกพ่อแม่ไหม"))
check("ถามว่า 1323 จะบอกพ่อแม่ไหม -> ไม่ต้องบอกชื่อ", any("ไม่ต้องบอกชื่อ" in x for x in r), r)

hist = H("อยากตาย", "ขอบคุณนะ")
out = CB._build_reply(hist, "neutral")
check("ขอบคุณหลังวิกฤต -> ย้ำ 1323", CB.CRISIS_THANKS_LINE in (out.get("reply_parts") or []), out)
out = CB._build_reply([{"sender": "user", "content": "ขอบคุณนะ"}], "neutral")
check("ขอบคุณทั่วไป -> ไม่ย้ำเบอร์", "1323" not in (out.get("reply_text") or "") + " ".join(out.get("reply_parts") or []), out)


# v87b: ข้อความวิกฤตถูกเก็บแยกกล่อง (กล่องสุดท้ายไม่มีคำนำ) ต้องยังจับได้
from backend import chatbot as _C
hh = [{"sender": "user", "content": "อยากตาย"}] + [{"sender": "ai", "content": x} for x in _C.CRISIS_REPLY] + [{"sender": "user", "content": "โทร 1323 แล้วสายไม่ว่าง"}]
r = U.after_crisis(["พยายามโทรแล้วนะครับ", "เรื่องไหนหนักที่สุดครับ"], hh)
check("แยกกล่อง: สายไม่ว่าง -> เบอร์สำรอง", "02-113-6789" in " ".join(r))
hh2 = hh[:-1] + [{"sender": "user", "content": "เรื่องอื่น"}, {"sender": "ai", "content": "ครับ"}, {"sender": "user", "content": "โทรไม่ติด"}]
check("วิกฤตเก่ากว่า 1 รอบ -> ไม่แตะ", U.after_crisis(["เข้าใจครับ"], hh2) == ["เข้าใจครับ"])

# v87b: เรื่องของคนอื่น -> ถามความปลอดภัยของเขา
for first in ("นักเรียนในที่ปรึกษาเขียนในสมุดว่าอยากตาย", "เห็นรอยกรีดที่แขนลูก", "เพื่อนกรีดแขนตัวเอง"):
    h3 = [{"sender": "user", "content": first}] + [{"sender": "ai", "content": x} for x in _C.CRISIS_REPLY] + [{"sender": "user", "content": "ควรทำยังไงดี"}]
    r = U.after_crisis(["เป็นห่วงมากเลยนะครับ", "คุณรู้สึกยังไงครับ"], h3)
    check("คนอื่น -> ถามความปลอดภัยของเขา: " + first, r[-1] == U.OTHER_SAFE_Q and U.SAFE_Q not in r, r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
