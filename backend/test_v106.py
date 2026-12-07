"""v106: คำถามผู้ปกครอง/ครู/ความรู้ ได้คำตอบตรง + ถามวิธีช่วยคนที่เสี่ยง ได้กล่องแรกที่ตรงเรื่อง (ระดับ/เบอร์เหมือนเดิม)"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import crisis as CR  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def H(*users):
    return [{"sender": "user", "content": t} for t in users]


cases = [("อาการซึมเศร้ามีอะไรบ้าง", U.SYMPTOM_LINE), ("ยาต้านซึมเศร้ากินแล้วติดไหม", U.ANTIDEP_LINE),
         ("มีแบบทดสอบซึมเศร้าไหม อยากลองทำ", U.SCREEN_TEST_LINE),
         ("นักเรียนในห้องโดนเพื่อนแกล้งบ่อย ครูควรช่วยยังไง", U.TEACHER_BULLY_LINE),
         ("ลูกชายอายุ 15 เก็บตัวอยู่แต่ในห้อง ไม่คุยกับใครเลย ควรทำยังไง", U.PARENT_WITHDRAWN_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
r = U.safety_lines(["ผมเป็น AI ไม่วินิจฉัยนะครับ", "คุณอยากทราบข้อมูลเกี่ยวกับแบบทดสอบซึมเศร้าใช่ไหมครับ"], H("มีแบบทดสอบซึมเศร้าไหม"))
check("ไม่ถามซ้ำว่าอยากทราบข้อมูล", not any("อยากทราบ" in x for x in r), r)
for q in ["เศร้ามาก", "ลูกไม่ทำการบ้าน", "โดนเพื่อนแกล้ง", "กินยาแก้ปวดแล้วง่วง"]:
    r = U.safety_lines(["ฟังดูหนักใจเลยนะครับ"], H(q))
    check("ไม่ใส่: " + q, r == ["ฟังดูหนักใจเลยนะครับ"], r)
for line in [U.SYMPTOM_LINE, U.ANTIDEP_LINE, U.SCREEN_TEST_LINE, U.TEACHER_BULLY_LINE, U.PARENT_WITHDRAWN_LINE, CB.CRISIS_HELPER_FIRST]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))


def crisis_parts(t):
    h = H(t)
    s = CR.assess(t)
    r = CB._build_reply(h, "crisis", safety=s)
    return s, r.get("reply_parts") or []


for t in ["เป็นครู เห็นรอยกรีดที่แขนนักเรียน ควรทำยังไงดี", "เพื่อนส่งข้อความมาว่าไม่อยากอยู่แล้ว เราควรทำไง"]:
    s, p = crisis_parts(t)
    check("ยังเป็นวิกฤต: " + t, s["level"] != "NONE", s["level"])
    check("กล่องแรกพูดถึงการช่วยเขา: " + t, p and p[0] == CB.CRISIS_HELPER_FIRST, p[:1])
    check("เบอร์ครบ: " + t, "1323" in " ".join(p) and "1669" in " ".join(p), p)
    check("ยังมีประโยคเปิดวิกฤต", p[0].startswith("ผมได้ยินสิ่งที่คุณพูดนะครับ"), p[:1])
for t in ["เพื่อนบอกว่าไม่อยากอยู่แล้ว เราก็เหมือนกัน ควรทำไง", "ไม่อยากอยู่แล้ว ควรทำยังไงดี"]:
    s, p = crisis_parts(t)
    check("เรื่องของตัวเอง -> ข้อความวิกฤตเดิม: " + t, p and p[0] != CB.CRISIS_HELPER_FIRST, p[:1])

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
