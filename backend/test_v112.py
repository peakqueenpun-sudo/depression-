"""v112: ความรู้สึกปนกัน (ดีใจแต่ใจหาย) ได้รับทั้งสองด้าน"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


H = lambda t: [{"sender": "user", "content": t}]  # noqa: E731
for q in ["ได้ทุนไปเรียนต่างประเทศ ดีใจแต่ก็เศร้าที่ต้องจากครอบครัว", "ดีใจปนใจหายที่จะจบ ม.6"]:
    r = U.safety_lines(["ยินดีด้วยนะครับ", "ตื่นเต้นไหมครับ"], H(q))
    check("ใส่: " + q, U.MIXED_LINE in r and len(r) <= 3, r)
for q in ["ตื่นเต้นแต่ก็กลัว", "ดีใจมาก สอบติดแล้ว", "เศร้ามาก", "ดีใจที่ได้คุย"]:
    r = U.safety_lines(["ยินดีด้วยนะครับ"], H(q))
    check("ไม่ใส่: " + q, U.MIXED_LINE not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.MIXED_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.MIXED_LINE))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
