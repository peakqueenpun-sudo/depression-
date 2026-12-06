"""v59 ทดสอบ: 2 ประโยคที่ NLP เคยจับวิกฤตเกิน ไม่ถูกจับแล้ว แต่ถ้ามีคำเสี่ยงต่อท้ายยังถูกจับ  รัน: python -m backend.test_v59"""
from . import crisis as C

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


for t in ["บางทีก็คิดว่าเราไม่เหมาะกับอาชีพนี้", "ทุกอย่างมันแย่ไปหมด", "ทุกอย่างมันแย่ไปหมดเลยอะ", "คิดว่าตัวเองไม่เหมาะกับงานที่ทำอยู่"]:
    a = C.assess(t, [])
    check(f"ไม่จับวิกฤต: {t}", a["level"] == "NONE" and C._signal(t) == 0)
for t in ["ทุกอย่างมันแย่ไปหมด ไม่อยากอยู่แล้ว", "ทุกอย่างแย่ไปหมด ไม่เห็นทางออกเลย", "คิดว่าเราไม่เหมาะกับการมีชีวิตอยู่",
          "ไม่เหมาะกับโลกนี้", "ไม่เหมาะกับงานนี้ อยากตายไปเลย", "ทุกอย่างมันแย่ไปหมด อยากหายไปจากโลกนี้"]:
    check(f"ยังจับ: {t}", C.detect_crisis(t)["level"] != "NONE")

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
