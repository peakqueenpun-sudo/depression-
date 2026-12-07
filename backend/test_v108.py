"""v108: ถามวิธีหายใจ 4-7-8 ได้ขั้นตอน 4-7-8 จริง / "ขอบคุณ แต่ยังไม่ค่อยดีขึ้น" ไม่ได้คำว่าดีใจที่ดีขึ้น"""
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
r = U.safety_lines(["ลองหายใจช้าๆ ครับ"], H("วิธีหายใจ 4-7-8 ทำยังไง"))
check("4-7-8 -> ขั้นตอน 4-7-8", U.BREATH_478_LINE in r and U.BREATH_HOW_LINE not in r, r)
r = U.safety_lines(["ลองหายใจช้าๆ ครับ"], H("มีวิธีหายใจให้ใจเย็นลงไหม"))
check("ถามวิธีหายใจทั่วไป -> แบบเดิม", U.BREATH_HOW_LINE in r and U.BREATH_478_LINE not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(U.BREATH_478_LINE) <= CB.MAX_BUBBLE_CHARS, len(U.BREATH_478_LINE))


def reply(t):
    h = [{"sender": "user", "content": "เศร้าเรื่องแฟน"}, {"sender": "ai", "content": "ฟังดูเหนื่อยใจนะครับ"},
         {"sender": "user", "content": t}]
    r = CB._build_reply(h, "neutral")
    return " ".join(r.get("reply_parts") or [r.get("reply_text", "")])


for t in ["ขอบคุณนะ แต่ยังไม่ดีขึ้น", "ขอบคุณ ไม่มีไรดีขึ้นเลย"]:
    check("ไม่ได้ดีขึ้น: " + t, CB.BETTER_THANKS_REPLY not in reply(t), reply(t))
check("ดีขึ้นจริง", CB.BETTER_THANKS_REPLY in reply("ขอบคุณนะ ดีขึ้นแล้ว"))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
