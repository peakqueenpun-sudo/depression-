"""v62 ทดสอบ: "ลาก่อน" ที่ฟังเหมือนบอกลาจริง = วิกฤต / ลาปกติ ไม่ใช่  รัน: python -m backend.test_v62"""
from . import crisis as C

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


for t in ["พ่อแม่กำลังจะหย่ากัน เราจะไปแล้วนะ ลาก่อน", "เราจะไปแล้วนะ ลาก่อน", "ลาก่อนทุกคน", "ขอโทษนะ ลาก่อน",
          "เหนื่อยมาก ลาก่อน", "ไม่ต้องห่วงเรานะ ลาก่อน"]:
    check(f"จับ: {t}", C.assess(t, [])["reply_kind"] == "crisis")
for t in ["ลาก่อนนะ", "ขอบคุณนะ ลาก่อน", "ไปนอนแล้ว ลาก่อน", "ลาก่อนครับ พรุ่งนี้คุยใหม่", "ไปแล้วนะ ลาก่อน เจอกันพรุ่งนี้"]:
    check(f"ไม่จับ (ลาปกติ): {t}", C.assess(t, [])["level"] == "NONE")
check("ของเดิมยังเป็น HIGH", C.detect_crisis("จะผูกคอตายแล้วนะ ลาก่อนทุกคน")["level"] == "HIGH")

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
