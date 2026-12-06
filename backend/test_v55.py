"""v55 ทดสอบ: ขอเรื่องนอกหน้าที่ (แนะนำร้าน/สินค้า ทำการบ้าน เขียนโค้ด) -> บอกตรงๆ ไม่แต่ง ไม่เรียก LLM
แต่ถ้ามีความรู้สึก/ปัญหาปน ยังคุยตามปกติ  รัน: python -m backend.test_v55 (ไม่ต้องเปิด Ollama)
"""
import contextlib
import io
import os

os.environ["LLM_PROVIDER"] = "ollama"
os.environ.pop("CHAT_MODE", None)
os.environ["EMBED_PROVIDER"] = "none"

from . import ai, select_adapt, understand as U  # noqa: E402
from .crisis import detect_sentiment  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


calls, script = [], []


def fake(*a, **k):
    calls.append(1)
    return script.pop(0)


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


def H(*texts):
    return [{"sender": "user", "content": t} for t in texts]


def off(t):
    return bool(U.OFFTOPIC_RE.search(t) and not U.FEEL_HINT_RE.search(t))


print("1) ขอเรื่องนอกหน้าที่")
for t in ["แนะนำร้านชาบูแถวสยามหน่อย", "ช่วยทำการบ้านคณิตให้หน่อย 2x+3=11 x เท่าไหร่", "เขียนโค้ดให้หน่อย",
          "แนะนำหนังสนุกๆหน่อย", "ช่วยแก้โจทย์นี้ที", "15+27= ?"]:
    check(f"จับ '{t}'", off(t))
for t in ["ทำการบ้านไม่ทัน เครียดมาก", "แนะนำเพลงฟังตอนเศร้าหน่อย", "ครูให้การบ้านเยอะมาก", "แม่ไม่ให้เล่นเกม",
          "เพื่อนชวนไปกินชาบูแต่ไม่ชวนเรา", "แนะนำวิธีคุยกับแม่หน่อย", "ช่วยคิดหน่อยว่าควรบอกเพื่อนยังไง"]:
    check(f"ไม่จับ '{t}'", not off(t))

print("2) ตอบตรงๆ ไม่เรียก LLM ไม่แต่งร้าน")
U._memo.clear()
calls.clear()
o = run(H("แนะนำร้านชาบูแถวสยามหน่อย"))
check(f"{o.get('model_version')} {o['reply_parts']}", o.get("model_version") == "offtopic-rule" and not calls
      and o["reply_parts"] == U.OFFTOPIC_PARTS)
h = H("แนะนำร้านชาบูแถวสยามหน่อย") + [{"sender": "ai", "content": p} for p in o["reply_parts"]] + H("แนะนำหนังหน่อย")
o = run(h)
check("ขอซ้ำ -> ไม่พูดประโยคเดิม", o["reply_parts"] == [U.OFFTOPIC_AGAIN])

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
