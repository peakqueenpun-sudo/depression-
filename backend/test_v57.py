"""v57 ทดสอบ: "ตอบว่างๆ" ต้องไม่มีเนื้อหาเหลือ ("ไม่มีที่ไป" "ไม่มีเวลาเลย" ไม่ใช่ตอบว่าง)  รัน: python -m backend.test_v57"""
import contextlib
import io
import os

os.environ["LLM_PROVIDER"] = "none"

from . import chatbot  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


def intent(t):
    with contextlib.redirect_stdout(io.StringIO()):
        return chatbot.build_reply([{"sender": "user", "content": t}], "normal", set(), None).get("intent")


print("1) ตอบว่างจริงๆ ยังได้คำชวนเล่า")
for t in ["ไม่แน่ใจอะ", "ไม่รู้ดิ", "ไม่มีอะไร"]:
    check(f"'{t}' -> {intent(t)}", intent(t) in ("empty", "encourage_short_nudge"))
for t in ["ไม่รู้", "ไม่แน่ใจ", "ไม่มีอะไรเลยอะ"]:
    check(f"is_empty_reply('{t}')", chatbot.is_empty_reply(t))
print("2) มีเนื้อหา -> ไม่ใช่ตอบว่าง")
for t in ["ไม่มีที่ไป", "ไม่มีเวลาเลย", "ไม่มีความสุข", "ไม่แน่ใจตัวเอง"]:
    check(f"'{t}' -> {intent(t)}", intent(t) != "empty" and not chatbot.is_empty_reply(t))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
