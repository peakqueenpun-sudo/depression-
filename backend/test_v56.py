"""v56 ทดสอบ: คำลาที่ยาวกว่า 12 ตัว + "ไม่อยากคุยแล้ว" -> ไม่ซักต่อ  รัน: python -m backend.test_v56 (ไม่ต้องเปิด Ollama)"""
import contextlib
import io
import os

os.environ["LLM_PROVIDER"] = "ollama"
os.environ.pop("CHAT_MODE", None)
os.environ["EMBED_PROVIDER"] = "none"

from . import ai, chatbot, select_adapt  # noqa: E402
from .crisis import detect_sentiment  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


calls = []
select_adapt.call_llm_json = lambda *a, **k: calls.append(1) or {"new": [], "fix": [], "main": 0, "want": "vent",
                                                                  "reply": ["เรื่องสอบคงกดดันนะครับ", "ตอนนี้หนักใจตรงไหนที่สุดครับ"]}
BASE = [{"sender": "user", "content": "เครียดเรื่องสอบ"}, {"sender": "ai", "content": "เรื่องสอบคงกดดันมากนะครับ"}]


def run(t):
    calls.clear()
    h = BASE + [{"sender": "user", "content": t}]
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(h, detect_sentiment(t))


print("1) ไม่อยากคุยแล้ว -> ไม่ซักต่อ + เปิดประตูไว้ + 1323")
for t in ["ไม่อยากคุยแล้ว", "ไม่อยากคุยแล้วนะ", "ไม่คุยละ"]:
    o = run(t)
    check(f"'{t}' -> {o.get('intent')}", o.get("intent") == "goodbye" and not calls and "1323" in o["reply_text"]
          and "?" not in o["reply_text"])
print("2) คำลายาวกว่า 12 ตัว")
for t in ["ไว้คุยกันใหม่นะ", "ไปนอนแล้วนะครับ", "ขอตัวก่อนนะ"]:
    o = run(t)
    check(f"'{t}' -> {o.get('intent')}", o.get("intent") == "goodbye" and not calls)
print("3) ไม่ใช่การลา -> คุยตามปกติ")
for t in ["ขอระบายหน่อยนะ", "ขอระบาย", "อยากระบายเรื่องที่บ้าน", "ไม่อยากคุยกับใครแล้ว", "ไม่อยากไปนอนเลย กลัวฝันร้าย", "บายนะ แต่ยังเครียดอยู่", "ไม่อยากคุยกับแม่แล้ว"]:
    o = run(t)
    check(f"'{t}' -> {o.get('intent')}", o.get("intent") != "goodbye")

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
