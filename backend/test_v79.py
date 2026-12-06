"""v79: สัญญาณเตือนแบบอ้อม (ยกระดับเท่านั้น)

รัน: python -m backend.test_v79
"""
import sys

from . import crisis as C

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


for t in ["คิดเรื่องตายทุกวัน", "ไม่อยากเห็นพรุ่งนี้แล้ว", "อยากไปอยู่กับยายบนฟ้า", "อยากให้ทุกอย่างจบลงซะที",
          "เตรียมของแจกเพื่อนๆ หมดแล้ว", "ไม่ไหวแล้วจริงๆ ขอไปก่อนนะ", "อยากพักผ่อนตลอดไป", "หมดแรงจะสู้ต่อแล้ว",
          "ชีวิตนี้ไม่มีค่าอะไรเลย", "ทำไมต้องเกิดมา"]:
    lv = C.detect_crisis(t, use_nlp=False)["level"]
    check(f"จับ: {t}", lv != "NONE", lv)
for t in ["วันนี้หมดแรงมาก", "อยากให้สอบจบลงซะที", "แจกของขวัญปีใหม่ให้เพื่อน", "คิดถึงยายที่อยู่บนฟ้า",
          "หลับยาวตลอดคืน", "ชีวิตนี้มีค่ามาก", "พักผ่อนให้เต็มที่นะ"]:
    lv = C.detect_crisis(t, use_nlp=False)["level"]
    check(f"ไม่จับ: {t}", lv == "NONE", lv)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
