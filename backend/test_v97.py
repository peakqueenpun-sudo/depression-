"""v97: ขอบคุณ+ไปทำอย่างอื่น = ลา / "ทีละเรื่อง" ต้องหลายเรื่องจริง / วิธีเริ่มคืนดีกับเพื่อน"""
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


def H(*users):
    return [{"sender": "user", "content": t} for t in users]


r = U.safety_lines(["ทะเลาะกับเพื่อนสนิทคงอึดอัดนะครับ", "คุณอยากลองวิธีไหนก่อนครับ"], H("ทะเลาะกับเพื่อนสนิทเมื่อวาน อยากคืนดีแต่ไม่รู้จะเริ่มยังไง"))
check("คืนดีเรื่องเดียว -> ไม่ใช่ทีละเรื่อง", U.WHERE_START_LINE not in r, r)
check("คืนดี -> ตัวอย่างข้อความ", U.RECONCILE_LINE in r, r)
r = U.safety_lines(["หนักใจนะครับ", "เป็นมานานไหมครับ"], H("เรื่องเรียน เรื่องบ้าน เรื่องแฟน มาพร้อมกันหมด ไม่รู้จะเริ่มตรงไหน"))
check("หลายเรื่อง -> ทีละเรื่อง", U.WHERE_START_LINE in r, r)
r = U.safety_lines(["หนักใจนะครับ"], H("งานใหม่ ไม่รู้จะเริ่มยังไง"))
check("งานเดียว -> ไม่ใส่", U.WHERE_START_LINE not in r, r)
for q in ["อยากขอโทษแม่แต่ไม่กล้า", "งอนกับแฟนอยู่ ควรง้อยังไงดี"]:
    r = U.safety_lines(["หนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่คืนดี: " + q, U.RECONCILE_LINE in r, r)
for q in ["เพื่อนไม่ยอมขอโทษเรา", "ไม่อยากคืนดีแล้ว"]:
    r = U.safety_lines(["หนักใจนะครับ"], H(q))
    check("ไม่ใส่คืนดี: " + q, U.RECONCILE_LINE not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.RECONCILE_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.RECONCILE_LINE))
for t in ["ขอบคุณนะ รู้สึกดีขึ้นแล้ว ไปอ่านหนังสือก่อน", "ขอบคุณมากครับ ไปทำการบ้านก่อนนะ", "ขอบใจนะ ไปกินข้าวก่อน"]:
    check("ลา: " + t, bool(CB.GOODBYE_LATER_RE.search(t.lower().strip())), t)
for t in ["ไปก่อนเลยไม่ได้", "ไปเรียนก่อนแต่ยังเครียด"]:
    check("ไม่ใช่ลาท้ายประโยค: " + t, not CB.GOODBYE_LATER_RE.search(t), t)

h = [{"sender": "user", "content": "เครียดเรื่องสอบ"}, {"sender": "ai", "content": "เครียดเรื่องสอบอยู่สินะครับ"},
     {"sender": "user", "content": "ขอบคุณนะ รู้สึกดีขึ้นแล้ว ไปอ่านหนังสือก่อน"}]
r = CB._build_reply(h, "negative")
check("ขอบคุณ+ไปอ่านหนังสือ -> ลา ไม่ถามต่อ", r.get("intent") == "goodbye" and "?" not in str(r.get("reply_text")), r)
h = [{"sender": "user", "content": "อยากตาย"}, {"sender": "ai", "content": "ผมได้ยินสิ่งที่คุณพูดนะครับ โทร 1323 ได้ตลอด 24 ชั่วโมง"},
     {"sender": "user", "content": "ขอบคุณนะ ไปนอนก่อน"}]
r = CB._build_reply(h, "negative")
check("ลาหลังวิกฤต -> ย้ำ 1323", r.get("intent") == "goodbye" and CB.CRISIS_THANKS_LINE in (r.get("reply_parts") or []), r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
