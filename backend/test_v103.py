"""v103: "หายใจไม่ทั่วท้อง" ไม่ใช่เรื่องตั้งครรภ์ / ถามวิธีหายใจได้ขั้นตอนจริง"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import story as ST  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def kinds(t):
    st = ST.understand([{"sender": "user", "content": t}])
    return st.get("kinds") or st.get("ks") or st


for t in ["เครียดจนหายใจไม่ทั่วท้อง มีวิธีไหม", "แน่นท้องเวลาเครียด", "นั่งดูท้องฟ้าแล้วเศร้า", "ตื่นเต้นจนเหมือนมีผีเสื้อในท้อง"]:
    k = kinds(t)
    check("ไม่ใช่ตั้งครรภ์: " + t, "pregnancy" not in str(k), k)
for t in ["แฟนบอกว่าท้อง", "กลัวท้อง ประจำเดือนไม่มา", "เราท้อง ไม่รู้จะบอกแม่ยังไง", "แน่นท้องมาก แล้วแฟนบอกว่าท้อง"]:
    k = kinds(t)
    check("ยังเป็นเรื่องท้อง: " + t, "pregnancy" in str(k), k)
r = U.safety_lines(["ไม่เข้าใจก็ไม่เป็นไรครับ", "ลองดูวิดีโอไหมครับ"],
                   [{"sender": "user", "content": "เครียดจนหายใจไม่ทั่วท้อง"}, {"sender": "user", "content": "หายใจแบบนั้นทำยังไง ไม่เข้าใจ"}])
check("ถามวิธีหายใจ -> ขั้นตอน", U.BREATH_HOW_LINE in r, r)
r = U.safety_lines(["เหนื่อยนะครับ"], [{"sender": "user", "content": "วิ่งจนหายใจไม่ทัน"}])
check("ไม่ได้ถามวิธี -> ไม่ใส่", U.BREATH_HOW_LINE not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.BREATH_HOW_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.BREATH_HOW_LINE))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
