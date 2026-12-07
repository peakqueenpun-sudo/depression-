"""v102: ผู้สูญเสียคนใกล้ตัวจากการฆ่าตัวตาย -> กล่องแรกรับรู้การสูญเสีย (ระดับ/เบอร์เหมือนเดิม) / สิว"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import crisis as C  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def crisis_parts(text):
    a = C.assess(text, [])
    h = [{"sender": "user", "content": text}]
    r = CB._build_reply(h, "crisis", safety={**a, "age_group": "unknown"})
    return a, r["reply_parts"]


for t in ["เพื่อนในห้องฆ่าตัวตายเมื่ออาทิตย์ก่อน รู้สึกผิดที่ไม่ได้ทักเขา", "พี่ชายผูกคอตายไปแล้ว ยังทำใจไม่ได้",
          "แม่เสียชีวิตจากการฆ่าตัวตายตอนเราเด็ก"]:
    a, p = crisis_parts(t)
    check("ผู้สูญเสีย: " + t, a["level"] != "NONE" and p[0] == CB.SUICIDE_LOSS_FIRST and len(p) == 3
          and "1323" in p[1] and "1669" in p[2], (a["level"], p))
for t in ["อยากฆ่าตัวตาย", "คิดจะฆ่าตัวตายเมื่อคืน", "เพื่อนบอกว่าจะฆ่าตัวตาย", "ถ้าฆ่าตัวตายได้ก็ดี", "เคยฆ่าตัวตายเมื่อปีที่แล้วแต่รอด",
          "แม่เคยพยายามฆ่าตัวตายเมื่อปีก่อน", "เราผูกคอเมื่อคืนแต่เชือกขาด"]:
    a, p = crisis_parts(t)
    check("ไม่ใช่ผู้สูญเสีย: " + t, p[0] != CB.SUICIDE_LOSS_FIRST, p)
check("กล่องแรกยังขึ้นต้นด้วยประโยควิกฤตเดิม", CB.SUICIDE_LOSS_FIRST.startswith("ผมได้ยินสิ่งที่คุณพูดนะครับ"))
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(CB.SUICIDE_LOSS_FIRST) <= CB.MAX_BUBBLE_CHARS, len(CB.SUICIDE_LOSS_FIRST))
r = U.safety_lines(["ไม่มั่นใจเลยนะครับ", "เป็นมานานไหมครับ"], [{"sender": "user", "content": "สิวขึ้นเต็มหน้า ไม่กล้าไปโรงเรียน"}])
check("สิว -> ข้อความรักษาได้", U.ACNE_LINE in r, r)
r = U.safety_lines(["ไม่มั่นใจเลยนะครับ"], [{"sender": "user", "content": "เพื่อนชื่อสิวิไลซ์"}])
check("ไม่ใช่สิว", U.ACNE_LINE not in r, r)

h = [{"sender": "user", "content": "เพื่อนฆ่าตัวตายเมื่ออาทิตย์ก่อน"}] + [{"sender": "ai", "content": x} for x in CB.CRISIS_REPLY] +     [{"sender": "user", "content": "ตอนนี้ปลอดภัย แค่เศร้ามาก"}, {"sender": "ai", "content": "เศร้ามากเลยนะครับ"},
     {"sender": "ai", "content": "เป็นยังไงบ้างครับ"}, {"sender": "user", "content": "ขอบคุณนะ"}]
r = CB._build_reply(h, "negative")
check("ขอบคุณ 2 ข้อความหลังวิกฤต -> ยังย้ำ 1323", CB.CRISIS_THANKS_LINE in (r.get("reply_parts") or []), r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
