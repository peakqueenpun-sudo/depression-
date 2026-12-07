"""v119: LLM ตอบไม่ผ่านตอนผู้ใช้แก้ความเข้าใจ -> คำตอบสำรองขอโทษแล้วชวนเล่าต่อ (ไม่พูดทวนแล้วเปลี่ยนเรื่อง)"""
import os
import sys
from unittest import mock

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


for q in ["ไม่ใช่พี่สาว น้องสาวต่างหาก", "คนละเรื่องเลย", "เพื่อนต่างหากที่ยืม"]:
    check("จับคำแก้: " + q, bool(U.FIX_FALLBACK_RE.search(q)))
for q in ["ไม่ได้นอนเลย", "ไม่อยากไปเรียน", "ผิดหวังมาก"]:
    check("ไม่จับ: " + q, not U.FIX_FALLBACK_RE.search(q))
check("สั้นพอ", all(len(p) <= 130 for p in U.FIX_FALLBACK))

H = [{"sender": "user", "content": "พี่สาวชอบยืมของแล้วไม่คืน"},
     {"sender": "ai", "content": "ฟังดูน่าหงุดหงิดนะครับ"},
     {"sender": "user", "content": "ไม่ใช่พี่สาว น้องสาวต่างหาก"}]
draft = {"parts": ["ไม่ใช่พี่สาว น้องสาวต่างหาก เรื่องเงินแบบนี้หนักใจจริงๆ ครับ"], "topic": None}
result = {"reply_text": "เดิม", "reply_parts": ["เดิม"]}


def run(hist):
    with mock.patch("backend.select_adapt.call_llm_json", side_effect=TimeoutError("x")), \
         mock.patch("backend.rag_engine.retrieve", return_value=[]):
        return U.reply(hist, draft, "neg", {}, dict(result), "ollama")


out = run(H)
check("คำตอบสำรองตอนแก้ความเข้าใจ", out and out.get("reply_parts") == list(U.FIX_FALLBACK), out and out.get("reply_parts"))
check("reply_text แยกกล่องด้วยบรรทัดว่าง", out and out.get("reply_text") == "\n\n".join(U.FIX_FALLBACK), out and out.get("reply_text"))
out = run(H[:2] + [{"sender": "user", "content": "ไม่ได้นอนเลยทั้งคืน"}])
check("ข้อความอื่นยังใช้ร่างเดิม", out and out.get("reply_parts") == ["เดิม"], out and out.get("reply_parts"))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
