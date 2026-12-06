"""v85: LLM บอกว่าเป็นโมเดลของบริษัทไหน -> ใช้ตัวตน "ใจดี" แทน

รัน: python -m backend.test_v85
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


r = U.no_model_leak(["ผมเป็นแบบจำลองภาษาขนาดใหญ่ที่พัฒนาโดย Google ครับ ไม่ใช่คนจริงๆ", "มีอะไรอยากเล่าไหมครับ"])
check("โมเดล Google -> ใจดี", r == [U.IDENTITY_LINE, "มีอะไรอยากเล่าไหมครับ"], r)
r = U.no_model_leak(["ผมเป็นโมเดลภาษาครับ", "ผมถูกฝึกมาให้ช่วยเหลือ"])
check("หลายกล่อง -> ใส่ IDENTITY ครั้งเดียว", r == [U.IDENTITY_LINE], r)
r = U.no_model_leak(["ลองทำ Mind Map สรุปเนื้อหาดูครับ", "ค้นใน Googleไม่เจอเหรอครับ"])
check("ไม่มีการบอกตัวตน (Mind Map, ค้นใน Google) -> คงไว้", len(r) == 2, r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
