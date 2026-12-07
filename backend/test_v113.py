"""v113: ซื้อยานอนหลับเอง / ติดเกม / ญาติชอบถาม -> ได้คำตอบที่ใช้ได้จริง"""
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
cases = [("นอนไม่หลับ ซื้อยานอนหลับกินเองได้ไหม", U.SLEEP_PILL_LINE), ("เล่นเกมทั้งคืนจนไปเรียนไม่ไหว เลิกไม่ได้", U.GAME_LINE),
         ("สงกรานต์นี้ไม่อยากกลับบ้าน ญาติชอบถามว่าทำงานอะไร เงินเดือนเท่าไหร่", U.RELATIVE_Q_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
r = U.safety_lines(["ฟังดูหนักใจนะครับ", U.MED_LINE], H("นอนไม่หลับ ซื้อยานอนหลับกินเองได้ไหม"))
check("ไม่ซ้อนกับประโยคเรื่องยาทั่วไป", U.MED_LINE not in r and U.SLEEP_PILL_LINE in r, r)
for q in ["เล่นเกมกับเพื่อนสนุกดี", "ญาติมาเยี่ยม", "หมอให้ยานอนหลับมา"]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H(q))
    check("ไม่ใส่ v113: " + q, r == ["ฟังดูหนักใจนะครับ"], r)
for line in [U.SLEEP_PILL_LINE, U.GAME_LINE, U.RELATIVE_Q_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
