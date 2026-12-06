"""v60 ทดสอบ: ผู้ใช้เล่าถึงพ่อแม่แล้ว บอทพูดว่า "ครอบครัว" ได้ (ไม่โดนตัดกล่อง)  รัน: python -m backend.test_v60"""
import os

os.environ["LLM_PROVIDER"] = "ollama"
os.environ["EMBED_PROVIDER"] = "none"

from . import understand as U  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


u = "อยากบอกพ่อแม่ว่าเราชอบผู้หญิง แต่กลัวเขารับไม่ได้"
check("พูดถึงพ่อแม่แล้ว -> 'ครอบครัว' ผ่าน", U._bubble_problem("การกลัวว่าครอบครัวจะรับไม่ได้เป็นเรื่องที่หนักใจมากเลยนะครับ", u, "", u) == "")
u2 = "ที่บ้านทะเลาะกันทุกวัน"
check("พูดถึงที่บ้านแล้ว -> 'ครอบครัว' ผ่าน", U._bubble_problem("เรื่องในครอบครัวแบบนี้คงทำให้เหนื่อยใจมากเลยนะครับ", u2, "", u2) == "")
check("พ่อแม่แล้ว แต่ 'เพื่อน' ยังโดนตัด", "เพื่อน" in U._bubble_problem("เพื่อนๆ ของคุณคงเข้าใจนะครับ", u, "", u))
u3 = "เพื่อนทิ้งเรา"
check("ไม่ได้พูดถึงครอบครัว -> 'ครอบครัว' ยังโดนตัด", "ครอบครัว" in U._bubble_problem("ครอบครัวคงเป็นห่วงคุณนะครับ", u3, "", u3))
u4 = "แม่ค้าที่ตลาดด่าเรา"
check("'แม่ค้า' ไม่นับเป็นครอบครัว", "ครอบครัว" in U._bubble_problem("ครอบครัวคงเป็นห่วงคุณนะครับ", u4, "", u4))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
