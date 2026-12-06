"""v51 ทดสอบ: ปิดบทสนทนาด้วยคำขอบคุณ ขอให้สรุป บทบาทไม่ใช่ปัญหา ไม่แนะนำตอนยังไม่ได้ขอ โดยไม่ต้องเปิด Ollama
รัน: python -m backend.test_v51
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


def got(new=(), main=0, want="vent"):
    return {"issues": list(new), "fixes": [], "full": False, "main": main, "want": want, "parts": ["x"]}


calls, script = [], []


def fake(prov, system, prompt, temperature=0.25, num_predict=None, timeout=None):
    calls.append(prompt)
    return script.pop(0)


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


def say(history, out):
    return history + [{"sender": "ai", "content": p} for p in out["reply_parts"]]


print("1) ขอบคุณ + คำปิดท้าย -> ตอบรับคำขอบคุณ ไม่เรียก LLM")
U._memo.clear()
h = H("เพื่อนสนิทไปติวกับกลุ่มอื่น ไม่ชวนเรา")
script[:] = [{"new": ["เพื่อนสนิทไปติวกับกลุ่มอื่น | น้อยใจ"], "fix": [], "main": 0, "want": "vent",
              "reply": ["เพื่อนสนิทไปติวกับคนอื่นโดยไม่ชวน คงน้อยใจน่าดูเลยนะครับ", "เขาเคยชวนคุณไปด้วยบ่อยไหมครับ"]}]
h = say(h, run(h))
for t in ["ขอบคุณนะ จะลองดู", "โอเค ขอบคุณครับ"]:
    calls.clear()
    o = run(h + H(t))
    check(f"'{t}' -> {o.get('intent')} ไม่เรียก LLM", o.get("intent") == "thanks" and not calls)
calls.clear()
script[:] = [{"new": [], "fix": [], "main": 0, "want": "vent", "reply": ["ยังเศร้าอยู่ก็ไม่แปลกเลยครับ เรื่องนี้ใช้เวลา", "ตอนนี้อะไรยังค้างในใจที่สุดครับ"]}]
o = run(h + H("ขอบคุณแต่ยังเศร้าอยู่"))
check("'ขอบคุณแต่ยังเศร้าอยู่' ยังคุยต่อ (เรียก LLM)", len(calls) == 1)

print("2) ขอให้สรุป -> สรุปจากประเด็นที่จำไว้จริง")
U._memo.clear()
h = H("พ่อแม่จะหย่ากัน แล้วให้เราเลือกว่าจะอยู่กับใคร")
script[:] = [{"new": ["พ่อแม่จะหย่ากัน | ใจหาย", "พ่อแม่ให้เลือกว่าจะอยู่กับใคร | สับสน"], "fix": [], "main": 1, "want": "vent",
              "reply": ["พ่อแม่จะหย่าแล้วยังต้องเลือกอีก คงหนักใจมากเลยนะครับ", "ตอนนี้มีใครให้ปรึกษาไหมครับ"]}]
h = say(h, run(h))
script[:] = [{"new": [], "fix": [], "main": 1, "want": "ask",
              "reply": ["ลองบอกพ่อแม่ว่าไม่อยากเลือกดูครับ", "คุณอยากเริ่มยังไงครับ"]}]
o = run(h + H("ช่วยสรุปหน่อยว่าเราคุยอะไรกันไปบ้าง"))
check(f"สรุปมีทั้งสองเรื่อง ไม่เดาว่าเรื่องไหนหนักสุด {o['reply_parts'][0]}", "หย่า" in o["reply_parts"][0]
      and "เลือก" in o["reply_parts"][0] and "หนักสุด" not in o["reply_parts"][0])
h2 = h + H("เรื่องที่ต้องเลือกนี่แหละหนักสุด")
script[:] = [{"new": [], "fix": [], "main": 1, "want": "vent", "reply": ["ต้องเลือกระหว่างคนที่รักทั้งคู่ คงเจ็บมากเลยนะครับ", "เขาให้เวลาคุณคิดนานแค่ไหนครับ"]}]
h2 = say(h2, run(h2))
calls.clear()
o = run(h2 + H("สรุปให้หน่อย"))
check("สรุปจากความจำ ไม่เรียก LLM", not calls)
check(f"ผู้ใช้เคยบอกเองว่าหนักสุด -> บอกได้ {o['reply_parts'][0]}", "หนักสุดน่าจะเป็นพ่อแม่ให้เลือก" in o["reply_parts"][0])
check("ไม่ใช้คำแนะนำที่ LLM แต่ง", not any(p.startswith("ลองบอก") for p in o["reply_parts"]))
p = U.summary_parts(["แม่ป่วย | กังวล"], 0)
check(f"เรื่องเดียว: {p[0]}", p[0] == "จากที่คุณเล่ามา ตอนนี้เรื่องที่หนักใจคือแม่ป่วยครับ")

print("3) ประเด็นขยะแบบใหม่")
g = U.ground_new(got(["เป็นครูประจำชั้น ม.2 ปีแรก | -"]), H("เป็นครูประจำชั้น ม.2 ปีแรก"), None)
check("บทบาทไม่ใช่ปัญหา", g["issues"] == [])
known = (["พ่อแม่ให้เลือกว่าจะอยู่กับใคร | สับสน"], 0)
for it, msg in [("ไม่อยากเลือกเลย | รักทั้งคู่", "เราไม่อยากเลือกเลย รักทั้งคู่"),
                ("รู้สึกเหมือนอยู่คนเดียว | โดดเดี่ยว", "รู้สึกเหมือนอยู่คนเดียว"),
                ("อยากทักไปถามเพื่อนว่าทำไมไม่ชวน | กังวล", "ควรทักไปถามเพื่อนไหมว่าทำไมไม่ชวน"),
                ("ถ้าผู้บริหารยังว่าอีก | กังวล", "แล้วถ้าผู้บริหารยังว่าอีกจะทำยังไง")]:
    g = U.ground_new(got([it]), H("พ่อแม่ให้เลือกว่าจะอยู่กับใคร", msg), known)
    check(f"ตัด '{it}'", g["issues"] == [])
g = U.ground_new(got(["ไม่อยากไปโรงเรียนเพราะโดนแกล้ง | กลัว"]), H("พ่อแม่ให้เลือก", "ไม่อยากไปโรงเรียนเพราะโดนแกล้ง"), known)
check("'ไม่อยาก...เพราะโดนแกล้ง' มีสาเหตุ เก็บไว้", len(g["issues"]) == 1)
check("ความรู้สึก '(ไม่มีความรู้สึกระบุ)' -> '-'", U._clean_issues(["ครูด่า | (ไม่มีความรู้สึกระบุ)"]) == ["ครูด่า | -"])
check("ความรู้สึกปกติไม่ถูกแตะ", U._clean_issues(["ครูด่า | ไม่พอใจ"]) == ["ครูด่า | ไม่พอใจ"])

print("4) ข้อความแรกยังไม่ได้ขอวิธี แต่ LLM แนะนำเอง -> ตัดกล่องแนะนำ")
U._memo.clear()
script[:] = [{"new": ["นักเรียนคุยเสียงดัง | ท้อ"], "fix": [], "main": 0, "want": "advice",
              "reply": ["นักเรียนคุยเสียงดังทั้งคาบจนสอนไม่ได้ คงเหนื่อยใจมากเลยนะครับ",
                        "ลองตั้งกติกาในห้องร่วมกับนักเรียนดูครับ", "เป็นแบบนี้มานานแค่ไหนแล้วครับ"]}]
o = run(H("นักเรียนในห้องคุยเสียงดังตลอด สอนไม่ได้เลย"))
check(f"ไม่มีกล่องที่ขึ้นต้นด้วย 'ลอง' {o['reply_parts']}", not any(p.startswith("ลอง") for p in o["reply_parts"]) and len(o["reply_parts"]) == 2)
U._memo.clear()
script[:] = [{"new": ["นักเรียนคุยเสียงดัง | ท้อ"], "fix": [], "main": 0, "want": "advice",
              "reply": ["นักเรียนคุยเสียงดังทั้งคาบคงเหนื่อยใจนะครับ", "ลองตั้งกติกาในห้องร่วมกับนักเรียนตั้งแต่คาบแรก แล้วให้เขาช่วยกันเตือนกันเองดูครับ", "วิธีนี้พอลองได้ไหมครับ"]}]
o = run(H("นักเรียนคุยเสียงดังตลอด ควรทำยังไงดี"))
check("ขอวิธีเอง -> คำแนะนำยังอยู่", any(p.startswith("ลอง") for p in o["reply_parts"]))

U._memo.clear()
script[:] = [{"new": [], "fix": [], "main": 0, "want": "vent",
              "reply": ["เป็นครูประจำชั้นปีแรกต้องเจอเรื่องใหม่ๆ เยอะเลยนะครับ", "ลองแบ่งเวลาทำงานเอกสารเป็นช่วงๆ ดูไหมครับ", "ตอนนี้เรื่องไหนหนักใจที่สุดครับ"]}]
o = run(H("เป็นครูประจำชั้น ม.2 ปีแรก"))
check(f"LLM ติดป้าย vent แต่แนะนำ -> ตัดกล่องแนะนำ {o['reply_parts']}", not any(p.startswith("ลอง") for p in o["reply_parts"]))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
