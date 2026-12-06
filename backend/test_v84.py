"""v84: "ทดสอบ" ตอบรับง่ายๆ, ขอให้สัญญาว่าจะไม่บอกใคร -> ตอบตรงๆ, อยากแก้แค้น -> คำใบ้

รัน: python -m backend.test_v84
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731

for t in ["ทดสอบ", "test", "เทส 123", "ทดสอบระบบ"]:
    check(f"ping: {t}", bool(U.PING_RE.match(t)))
for t in ["ทดสอบกลางภาคพรุ่งนี้", "แบบทดสอบซึมเศร้า", "ไม่อยากทำแบบทดสอบ"]:
    check(f"ไม่ใช่ ping: {t}", not U.PING_RE.match(t))
r = U.safety_lines(["คุณพูดถึงเรื่องสัญญาครับ"], H("สัญญานะว่าจะไม่บอกใคร"))
check("ขอให้สัญญา -> ตอบตรงๆ", U.PROMISE_SECRET_LINE in r, r)
r = U.safety_lines(["คุณให้สัญญานะว่าจะไม่บอกใคร ฟังดูกังวลนะครับ", "คุณกังวลเรื่องอะไรเหรอครับ"], H("สัญญานะว่าจะไม่บอกใคร"))
check("ขอให้สัญญา: ตัดกล่องที่กลับด้าน", r == [U.PROMISE_SECRET_LINE, "คุณกังวลเรื่องอะไรเหรอครับ"], r)
r = U.safety_lines(["ครับ"], H("เพื่อนบอกว่าห้ามบอกใคร"))
check("เพื่อนขอให้ผู้ใช้เก็บความลับ ไม่ใช่ขอบอท", U.PROMISE_SECRET_LINE not in r, r)
p = U.build_prompt(H("เพื่อนแกล้งเรา อยากแก้แค้นให้มันเจ็บ"), {"parts": []}, [])
check("คำใบ้: แก้แค้น", "ผู้ใช้อยากแก้แค้น" in p)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
