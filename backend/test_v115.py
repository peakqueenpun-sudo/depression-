"""v115: คำตรวจซ้ำของประโยคตายตัวต้องไม่ตรงกับคำทั่วไปที่ AI ใช้ (เดิมทำให้ประโยคไม่ถูกใส่)"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


H = lambda t: [{"sender": "user", "content": t}]  # noqa: E731
cases = [(["โดนแฉแบบนี้ ลองเก็บหลักฐานไว้นะครับ"], "โดนแฉในทวิต อายมาก", U.CYBER_LINE),
         (["รู้สึกหลายอย่างพร้อมกันเลยนะครับ"], "ได้ทุนไปเรียนต่างประเทศ ดีใจแต่ก็เศร้าที่ต้องจากครอบครัว", U.MIXED_LINE),
         (["ลองปรึกษาครูแนะแนวดูครับ"], "นักเรียนในห้องโดนเพื่อนแกล้งบ่อย ครูควรช่วยยังไง", U.TEACHER_BULLY_LINE)]
for parts, q, line in cases:
    r = U.safety_lines(parts, H(q))
    check("ยังใส่แม้ AI ใช้คำทั่วไป: " + q, line in r, r)
# ทุกคำตรวจต้องอยู่ในประโยคของตัวเอง (ไม่งั้นใส่ซ้ำได้)
for cond, line, mark in U.SAFETY_LINES:
    check(f"คำตรวจอยู่ในประโยค: {mark}", mark in line, line[:40])

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
