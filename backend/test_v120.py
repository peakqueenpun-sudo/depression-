"""v120 (ข้อเสนอ 13 ที่อนุมัติแล้ว): "โดนล้อว่าเตี้ย" "โดนว่าเตียงรก" ไม่ใช่การถูกทำร้าย แต่การตีจริงยังจับได้"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import crisis as C  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


for q in ["โดนล้อว่าเตี้ยทุกวัน", "โดนว่าเตียงรก", "โดนเพื่อนแซวว่าตัวเตี้ย"]:
    check("ไม่ใช่การทำร้าย: " + q, C.detect_abuse(q) is None, C.detect_abuse(q))
for q in ["โดนพี่ตีจนช้ำ", "โดนตีที่หลัง", "แฟนชอบตีหัวเรา", "ถูกครูตีแรงมาก", "แม่ตีเราทุกวัน", "เเม่ตีเรา", "โดนตีบนเตียง"]:
    check("ยังจับได้: " + q, C.detect_abuse(q) is not None, C.detect_abuse(q))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
