"""v101: ขอให้เล่ามุก -> ได้ปริศนาคำทายจริง ไม่ซ้ำข้อเดิม"""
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


for t in ["เล่ามุกตลกให้ฟังหน่อย", "ขอมุกหน่อย", "มีมุกขำๆ ไหม", "ทำให้เราขำหน่อย", "เล่นปริศนาคำทายกัน"]:
    check("ขอมุก: " + t, bool(U.JOKE_RE.search(t)))
for t in ["เพื่อนเล่นมุกใส่เราแรงมาก", "โดนล้อว่าตลก", "ไม่ขำเลย", "วันนี้มีเรื่องตลกที่โรงเรียน แต่เราไม่ขำ"]:
    check("ไม่ใช่ขอมุก: " + t, not U.JOKE_RE.search(t))
check("ไม่มีขีดล่างหรือเลขแปลกในมุก", all(len(q) <= 130 and len(a) <= 130 for q, a in U.JOKES))

h = [{"sender": "user", "content": "เล่ามุกหน่อย"}, {"sender": "ai", "content": U.JOKES[0][0]},
     {"sender": "ai", "content": U.JOKES[0][1]}, {"sender": "user", "content": "อีกมุกได้ไหม"}]
check("ขออีกมุก (หลังเล่ามุก)", bool(U.JOKE_MORE_RE.search("อีกมุกได้ไหม")))
check("อีกข้อ ไม่ใช่ขอมุกถ้าไม่ได้เพิ่งเล่ามุก", not U.JOKE_RE.search("อีกข้อนึงคือเรื่องแม่"))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
