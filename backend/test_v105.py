"""v105: "ดีขึ้นแล้ว ขอบคุณ" -> ไม่ถามกลับว่ารู้สึกยังไง"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def reply(*msgs):
    h = []
    for i, t in enumerate(msgs):
        h.append({"sender": "user" if i % 2 == 0 else "ai", "content": t})
    r = CB._build_reply(h, "neutral")
    return " ".join(r.get("reply_parts") or [r.get("reply_text", "")])


for t in ["ดีขึ้นแล้ว ขอบคุณมากนะ", "สบายใจขึ้นเยอะ ขอบคุณครับ", "โล่งขึ้นแล้ว ขอบใจนะ"]:
    r = reply("เศร้าเรื่องแฟน", "ฟังดูเหนื่อยใจนะครับ เรื่องไหนหนักที่สุดครับ", t)
    check("ดีขึ้น+ขอบคุณ: " + t, CB.BETTER_THANKS_REPLY in r and "รู้สึกยังไงบ้าง" not in r, r)
r = reply("เศร้าเรื่องแฟน", "ฟังดูเหนื่อยใจนะครับ เรื่องไหนหนักที่สุดครับ", "ขอบคุณนะ")
check("ขอบคุณเฉยๆ -> แบบเดิม", CB.BETTER_THANKS_REPLY not in r, r)
check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}", len(CB.BETTER_THANKS_REPLY) <= CB.MAX_BUBBLE_CHARS)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
