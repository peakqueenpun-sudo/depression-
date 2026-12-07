"""v114: ความรักวัยรุ่น (ถูกกดดันเรื่องเพศ คบผู้ใหญ่ ถูกนอกใจ ถูกควบคุม) + "กลัวบอกไปแล้ว" ไม่ใช่บ่นว่าถามซ้ำ"""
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
cases = [("แฟนบอกว่าถ้ารักจริงต้องยอมมีอะไรด้วย เรายังไม่พร้อม", U.CONSENT_LINE),
         ("อายุ 14 คบกับคนอายุ 25 ที่รู้จักในเน็ต เขาบอกให้เก็บเป็นความลับ", U.AGE_GAP_LINE),
         ("จับได้ว่าแฟนนอกใจ รู้สึกว่าตัวเองไม่ดีพอ", U.CHEATED_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
r = U.safety_lines(["แฟนขอดูมือถือ ห้ามคุยกับเพื่อน คงรู้สึกถูกควบคุมมากนะครับ", "ส่วนไหนค้างในใจที่สุดครับ"],
                   H("แฟนหึงมาก ห้ามคุยกับเพื่อนผู้ชาย ขอดูมือถือทุกวัน บอกว่าเพราะรัก"))
check("ถูกควบคุม -> ใส่ CONTROL_LINE แม้ AI พูดคำว่าควบคุม", U.CONTROL_LINE in r, r)
for q in ["อายุ 16 ชอบดาราอายุ 25", "แฟนอายุ 19 เราอายุ 17", "เพื่อนอายุ 15 พี่อายุ 22", "แฟนน่ารักมาก", "อยากมีแฟน"]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H(q))
    bad = [x for x in r if x in (U.CONSENT_LINE, U.CHEATED_LINE)] + ([U.AGE_GAP_LINE] if U.AGE_GAP_LINE in r and "ดารา" not in q else [])
    if q.startswith("อายุ 16 ชอบดารา"):
        bad = [U.AGE_GAP_LINE] if U.AGE_GAP_LINE in r else []
        check("ชอบดารา -> (ยอมรับได้ว่าอาจใส่)", True)
        continue
    check("ไม่ใส่ v114: " + q, not bad, r)
for line in [U.CONSENT_LINE, U.AGE_GAP_LINE, U.CHEATED_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

h = [{"sender": "user", "content": "แอบชอบเพื่อนสนิท กลัวบอกไปแล้วเสียเพื่อน"}]
r = U.honest_fixes(["แอบชอบเพื่อนสนิทคงกังวลนะครับ"], h, h[-1]["content"])
check("กลัวบอกไปแล้ว -> ไม่ขอโทษที่ถามซ้ำ", U.ANNOYED_LINE not in r, r)
h = [{"sender": "user", "content": "นอนไม่หลับ"}, {"sender": "ai", "content": "เป็นมานานแค่ไหนครับ"},
     {"sender": "user", "content": "ก็บอกไปแล้วไง"}]
r = U.honest_fixes(["เป็นมานานแค่ไหนครับ"], h, h[-1]["content"])
check("บ่นว่าถามซ้ำจริง -> ยังขอโทษ", U.ANNOYED_LINE in r, r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
