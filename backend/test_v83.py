"""v83: "แม่เคยตี" (มี "เคย" คั่น) -> ข้อความช่วยเหลือเรื่องถูกทำร้าย, ไม่เรียกสัตว์เลี้ยงว่า "คน"

รัน: python -m backend.test_v83
"""
import sys

from . import crisis as C
from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731

for t in ["แม่เคยตีตอนเกรดตก", "พ่อเคยตีจนช้ำ"]:
    r = C.assess(t, [])
    check(f"ถูกทำร้าย: {t}", r["level"] != "NONE" and r.get("reply_kind") == "abuse", r)
for t in ["แม่ตีเรา", "โดนพ่อตี"]:
    check(f"ยังจับได้เหมือนเดิม: {t}", C.assess(t, [])["level"] != "NONE")
r = U.pet_wording(["อยากเล่าเรื่องของเขาให้ฟังไหมครับ เขาเป็นคนยังไงสำหรับคุณ"], H("หมาที่บ้านเพิ่งตาย"))
check("สัตว์เลี้ยง: เป็นยังไง (ไม่ใช่ เป็นคนยังไง)", r == ["อยากเล่าเรื่องของเขาให้ฟังไหมครับ เขาเป็นยังไงสำหรับคุณ"], r)
r = U.pet_wording(["ตาเป็นคนยังไงครับ"], H("ตาเพิ่งเสีย"))
check("คน: คงคำว่า เป็นคนยังไง", r == ["ตาเป็นคนยังไงครับ"], r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
