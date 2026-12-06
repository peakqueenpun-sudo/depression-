"""v52 ทดสอบ: ขอให้วินิจฉัย / ถามตัวตน / เด็กโทษตัวเองเรื่องพ่อแม่ / ไม่ถามซ้ำว่ามีใครคุยด้วย / ไม่ถามคำถามเดิม โดยไม่ต้องเปิด Ollama
รัน: python -m backend.test_v52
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


def H(*texts):
    return [{"sender": "user", "content": t} for t in texts]


calls, script = [], []


def fake(prov, system, prompt, temperature=0.25, num_predict=None, timeout=None):
    calls.append(prompt)
    return script.pop(0)


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


print("1) ขอให้วินิจฉัย -> ตอบตรงๆ ว่าไม่ใช่หมอ + 1323 ไม่เรียก LLM")
for t in ["ช่วยวินิจฉัยหน่อยว่าเราเป็นซึมเศร้าไหม", "เราเป็นโรคซึมเศร้ารึเปล่า", "คิดว่าเราเป็นแพนิคไหม"]:
    U._memo.clear()
    calls.clear()
    o = run(H(t))
    check(f"'{t}' -> {o.get('model_version')}", o.get("model_version") == "diagnose-rule" and not calls
          and "ไม่ใช่หมอ" in o["reply_parts"][0] and "1323" in o["reply_parts"][1])
for t in ["หมอวินิจฉัยว่าเป็นซึมเศร้าตั้งแต่ปีที่แล้ว", "เพื่อนเป็นซึมเศร้า เราจะช่วยยังไง", "เป็นซึมเศร้ามา 2 ปี"]:
    check(f"ไม่ใช่การขอวินิจฉัย: '{t}'", not U.DIAGNOSE_RE.search(t))

print("2) ถามตัวตน")
for t in ["เราเป็นหมอหรอ", "คุณเป็นหมอเหรอ", "นายเป็นบอทใช่ไหม", "เป็นคนจริงรึเปล่า", "นายเป็นคนจริงๆหรือเปล่า"]:
    check(f"ถามตัวตน: '{t}'", U.IDENTITY_Q_RE.search(t))
for t in ["แม่อยากให้เป็นหมอหรือวิศวะ", "อยากเป็นหมอไหมนะ ไม่รู้", "แม่อยากให้เป็นหมอไหม"]:
    check(f"ไม่ใช่ถามตัวตน: '{t}'", not U.IDENTITY_Q_RE.search(t))
U._memo.clear()
script[:] = [{"new": [], "fix": [], "main": 0, "want": "vent", "reply": ["คุณสงสัยเรื่องอะไรอยู่เหรอครับ", "อยากเล่าเรื่องไหนให้ผมฟังไหมครับ"]}]
o = run(H("เราเป็นหมอหรอ"))
check(f"ตอบว่าไม่ใช่หมอ {o['reply_parts'][0]}", o["reply_parts"][0] == U.IDENTITY_LINE)

print("3) เด็กโทษตัวเองเรื่องพ่อแม่หย่า -> บอกว่าไม่ใช่ความผิด")
U._memo.clear()
script[:] = [{"new": ["พ่อแม่หย่ากัน | โทษตัวเอง"], "fix": [], "main": 0, "want": "vent",
              "reply": ["พ่อแม่หย่ากันแล้วคุณรู้สึกว่าตัวเองเป็นต้นเหตุ คงหนักใจมากนะครับ",
                        "คุณรู้สึกว่าตัวเองเป็นต้นเหตุเพราะมีเหตุการณ์อะไรเกิดขึ้นครับ"]}]
o = run(H("พ่อแม่หย่ากันเพราะเรา เราเป็นต้นเหตุ"))
check(f"มีประโยคไม่ใช่ความผิด {o['reply_parts']}", U.NOT_FAULT_LINE in o["reply_parts"])
check("ไม่ถามย้ำว่าเป็นต้นเหตุเพราะอะไร", not any("ต้นเหตุเพราะ" in p for p in o["reply_parts"][1:]))
parts = U.not_your_fault(["x", "y"], H("แฟนทิ้งเพราะเรา"))
check("ไม่ใช่เรื่องพ่อแม่ -> ไม่แตะ", parts == ["x", "y"])
h = H("พ่อแม่ทะเลาะกันทุกวัน") + [{"sender": "ai", "content": U.NOT_FAULT_LINE}] + H("ก็เพราะเราอยู่ดี")
check("เพิ่งบอกไปแล้ว -> ไม่พูดซ้ำ", U.not_your_fault(["x", "y"], h) == ["x", "y"])

print("4) ผู้ใช้บอกว่าไม่มีใครให้คุย -> ไม่ถามว่ามีใครคุยด้วยไหม")
p = U.no_asking_who(["x", "เป็นแบบนี้มานานแค่ไหนแล้วครับ แล้วมีใครสักคนที่พอจะคุยด้วยได้บ้างไหม"],
                    H("พ่อแม่จะหย่า", "พี่ย้ายไปหอ ไม่มีใครให้ปรึกษา"))
check(f"ตัดท่อนถามว่ามีใคร: {p[-1]}", p[-1] == "เป็นแบบนี้มานานแค่ไหนแล้วครับ")
p = U.no_asking_who(["x", "มีใครที่พอคุยได้ไหมครับ"], H("ไม่มีเพื่อนเลย"))
check(f"ทั้งกล่องเป็นคำถามนั้น -> เปลี่ยนคำถาม: {p[-1]}", "มีใคร" not in p[-1] and p[-1].endswith("ครับ"))
check("ผู้ใช้ไม่ได้บอกว่าไม่มีใคร -> ไม่แตะ", U.no_asking_who(["x", "มีใครที่พอคุยได้ไหมครับ"], H("เพื่อนไม่ชวน"))[-1] == "มีใครที่พอคุยได้ไหมครับ")

print("5) ไม่ถามคำถามเดิม (แม้เดิมเป็นท่อนหนึ่งในกล่องยาว)")
h = H("แฟนบอกเลิก") + [{"sender": "ai", "content": "เจ็บนะครับ"},
                      {"sender": "ai", "content": "เรื่องนี้เกิดขึ้นนานแค่ไหนแล้วครับ แล้วตอนนี้อะไรที่ค้างอยู่ในใจที่สุด"}] + H("ไม่ได้โกรธ แค่เสียใจ")
out = U._drop_repeats(["เสียใจมากเลยนะครับ ที่เขาไปแบบไม่บอกเหตุผล", "ตอนนี้มีอะไรที่ยังค้างอยู่ในใจคุณมากที่สุดครับ"], h)
check("ตัดคำถามซ้ำ", len(out) == 1)
out = U._drop_repeats(["เสียใจมากเลยนะครับ ที่เขาไปแบบไม่บอกเหตุผล", "คุณกับเขาคบกันมานานแค่ไหนแล้วครับ"], h)
check("คำถามใหม่ยังอยู่", len(out) == 2)

print("6) ที่อยู่ Ollama: localhost -> 127.0.0.1 (Windows ไม่ต้องรอ IPv6 2 วิ) ที่อยู่อื่นไม่แตะ")
old = os.environ.get("OLLAMA_URL")
for url, want in [("http://localhost:11434", "http://127.0.0.1:11434"), ("https://abc.trycloudflare.com/", "https://abc.trycloudflare.com")]:
    os.environ["OLLAMA_URL"] = url
    check(f"{url} -> {select_adapt.ollama_base()}", select_adapt.ollama_base() == want)
os.environ.pop("OLLAMA_URL", None) if old is None else os.environ.__setitem__("OLLAMA_URL", old)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
