"""v116: อาการทางกายจากความเครียด -> แนะนำตรวจร่างกายถ้าเป็นบ่อย / PMS / กินเยอะตอนเครียด"""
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
cases = [("ปวดท้องทุกเช้าวันจันทร์ก่อนไปโรงเรียน", U.BODY_CHECK_LINE), ("เครียดจนปวดหัวทุกวัน", U.BODY_CHECK_LINE),
         ("เครียดจนผมร่วงเยอะมาก", U.BODY_CHECK_LINE), ("ช่วงนี้ใจสั่นมือสั่นบ่อยมาก ไม่รู้เป็นอะไร", U.BODY_CHECK_LINE),
         ("ช่วงก่อนเป็นเมนส์อารมณ์แปรปรวนมาก หงุดหงิดใส่ทุกคน", U.PMS_LINE),
         ("เวลาเครียดจะกินไม่หยุดเลย แล้วก็รู้สึกผิด", U.STRESS_EAT_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
for q in ["ปวดหัวนิดหน่อย", "ใจสั่น หายใจไม่ทัน ตอนนี้ทำไงดี", "กินเสร็จก็ไปล้วงคอทุกครั้ง กลัวอ้วน", "ไปกินข้าวกับเพื่อนบ่อย"]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H(q))
    check("ไม่ใส่ v116: " + q, not any(x in r for x in [U.BODY_CHECK_LINE, U.PMS_LINE, U.STRESS_EAT_LINE]), r)
for line in [U.BODY_CHECK_LINE, U.PMS_LINE, U.STRESS_EAT_LINE]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
