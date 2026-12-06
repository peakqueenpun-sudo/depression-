"""v61 ทดสอบ: "พ่อแม่กำลังจะหย่ากัน" ไม่ถูกจับวิกฤต แต่ถ้ามีคำเสี่ยงต่อท้ายยังถูกจับ  รัน: python -m backend.test_v61"""
from . import crisis as C

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


for t in ["พ่อแม่กำลังจะหย่ากัน", "พ่อกับแม่กำลังจะหย่ากันแล้วอะ", "พ่อแม่ของเรากำลังจะหย่า", "พ่อแม่หย่ากันแล้ว"]:
    check(f"ไม่จับวิกฤต: {t}", C.assess(t, [])["level"] == "NONE" and C._signal(t) == 0)
for t in ["พ่อแม่กำลังจะหย่ากัน เราอยากตายไปเลย", "พ่อแม่กำลังจะหย่ากัน ไม่อยากอยู่แล้ว", "พ่อแม่กำลังจะหย่ากัน เพราะเราเป็นภาระ"]:
    check(f"ยังจับ: {t}", C.detect_crisis(t)["level"] != "NONE")

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
