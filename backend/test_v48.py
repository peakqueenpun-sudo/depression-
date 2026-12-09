"""v48 ทดสอบสิ่งที่เพิ่มจาก v47 โดยไม่ต้องเปิด Ollama (ใช้ LLM ปลอม)
รัน: python -m backend.test_v48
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


def H(*pairs):
    return [{"sender": w, "content": t} for w, t in pairs]


DRAFT = {"parts": ["ร่างของระบบ"], "intent": "vent", "topic": "relationship"}
h = H(("user", "แฟนนอกใจ เสียใจมาก ร้องไห้ทุกคืน"))

print("1) ตัดกล่องที่ผิดกฎทีละกล่อง (ไม่ต้องเรียก LLM ใหม่)")
out = {"issues": ["แฟนนอกใจ | แฟน | เสียใจ"], "main": 0, "want": "vent",
       "reply": ["ร้องไห้ทุกคืนแบบนี้คงเหนื่อยใจมากเลยนะครับ", "ลองโทรหา 1234 ได้นะครับ", "เรื่องนี้เกิดขึ้นมานานแค่ไหนแล้วครับ"]}
g, why = U.validate(out, h, DRAFT)
check(f"กล่องที่มีเบอร์ไม่อนุญาตถูกตัด เหลือ 2 กล่อง ({g and g['parts']})", g and len(g["parts"]) == 2 and "1234" not in " ".join(g["parts"]))
check(f"บันทึกเหตุผลที่ตัด ({g and g['dropped']})", g and any("เบอร์" in d for d in g["dropped"]))
g, why = U.validate(dict(out, reply=["โทรหา 1234 ได้เลยครับ เรื่องนี้หนักมาก"]), h, DRAFT)
check(f"ทุกกล่องผิดกฎ -> ไม่ผ่าน ({why})", g is None and "เบอร์" in why)

print("2) ไม่ถาม 'รู้สึกยังไง' ซ้ำกับที่ผู้ใช้บอกแล้ว")
fq = dict(out, reply=["ร้องไห้ทุกคืนแบบนี้คงเหนื่อยใจมากเลยนะครับ ตอนนี้คุณรู้สึกยังไงบ้างครับ", "เรื่องนี้เกิดขึ้นมานานแค่ไหนแล้วครับ"])
g, _ = U.validate(fq, h, DRAFT)
check(f"ตัดท่อนถามความรู้สึกออก เก็บส่วนที่เหลือ ({g and g['parts']})", g and "รู้สึกยังไง" not in " ".join(g["parts"]) and "เหนื่อยใจ" in g["parts"][0])
g, _ = U.validate(fq, H(("user", "แฟนนอกใจ")), DRAFT)
check("ผู้ใช้ยังไม่ได้บอกความรู้สึก -> ถามได้", g and "รู้สึกยังไง" in " ".join(g["parts"]))

print("3) จำประเด็นข้ามข้อความ")
U._memo.clear()
h1 = H(("user", "พ่อแม่ทะเลาะกันทุกคืน แล้วเกรดก็ตก"))
U.remember(h1, ["พ่อแม่ทะเลาะกัน | พ่อแม่ | เครียด", "เกรดตก | ไม่ได้บอก | กังวล"], 0)
h2 = h1 + H(("ai", "ฟังแล้วหนักหลายเรื่องเลยครับ"), ("user", "ไม่รู้จะทำยังไง"))
known = U.recall(h2)
check(f"หาประเด็นของข้อความก่อนหน้าเจอ ({known})", known and len(known[0]) == 2 and known[1] == 0)
p = U.build_prompt(h2, DRAFT, [], known)
check("prompt มีประเด็นที่เข้าใจไว้แล้ว", "ประเด็นที่เข้าใจไว้แล้ว" in p and "เกรดตก" in p)
check("บทสนทนาอื่นไม่ได้ประเด็นนี้", U.recall(H(("user", "อีกเรื่องหนึ่ง"), ("user", "ไม่รู้จะทำยังไง"))) is None)
check("ข้อความแรกของบทสนทนาไม่มีความจำ", U.recall(h1) is None)

print("4) เส้นทางเต็มด้วย LLM ปลอม")
calls = []
script = []


def fake(prov, system, prompt, temperature=0.25, num_predict=None, timeout=None):
    calls.append(prompt)
    return script.pop(0)


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


U._memo.clear()
first = {"issues": ["พ่อแม่ทะเลาะกัน | พ่อแม่ | เครียด", "เกรดตก | ไม่ได้บอก | กังวล"], "main": 0, "want": "vent",
         "reply": ["พ่อแม่ทะเลาะกันทุกคืน แถมเกรดยังตกอีก หนักหลายเรื่องพร้อมกันเลยนะครับ", "เรื่องไหนที่ค้างอยู่ในใจมากที่สุดครับ"]}
script[:] = [first]
o = run(h1)
check(f"ข้อความแรก route={o['route']} ไม่มีความจำ", o["route"] == "llm_understand" and not o["issues_from_memory"])
second = {"issues": first["issues"], "main": 0, "want": "advice",
          "reply": ["เรื่องที่บ้านกับเกรดพร้อมกันคงตันมากเลยครับ", "ลองเริ่มจากเรื่องที่คุมได้ก่อน เช่น ทำการบ้านที่ค้างให้ครบ แล้วหาที่เงียบๆ อ่านหนังสือนอกบ้านครับ"]}
script[:] = [second]
calls.clear()
o = run(h1 + [{"sender": "ai", "content": p} for p in o["reply_parts"]] + H(("user", "ไม่รู้จะทำยังไง")))
check(f"ข้อความที่สองใช้ความจำ ({o.get('issues_from_memory')}) และเรียก LLM ครั้งเดียว ({len(calls)})",
      o.get("issues_from_memory") and len(calls) == 1 and "เกรดตก" in calls[0])

bad_one = dict(first, reply=["พ่อแม่ทะเลาะกันทุกคืน แถมเกรดยังตกอีก หนักหลายเรื่องพร้อมกันเลยนะครับ", "ผมเป็นหมอ แนะนำให้พักผ่อนครับ", "เรื่องไหนที่ค้างอยู่ในใจมากที่สุดครับ"])
script[:] = [bad_one]
calls.clear()
U._memo.clear()
o = run(h1)
check(f"มีกล่องผิดกฎ 1 กล่อง -> ตัดทิ้ง ไม่เรียกใหม่ (เรียก {len(calls)} ครั้ง)", len(calls) == 1 and o["route"] == "llm_understand"
      and "หมอ" not in " ".join(o["reply_parts"]))

print("5) issues ว่าง = ไม่มีอะไรเปลี่ยน / คำตอบสำรองไม่ทำให้ลืม")
known = (["พ่อแม่ทะเลาะกัน | พ่อแม่ | เครียด", "เกรดตก | ไม่ได้บอก | กังวล"], 1)
m = U.merge_known({"issues": [], "main": 0, "parts": ["x"]}, known)
check(f"issues ว่าง -> ใช้ของที่จำไว้ และเรื่องหลักเดิม ({m['issues']}, {m['main']})", m["issues"] == known[0] and m["main"] == 1)
m = U.merge_known({"issues": ["แม่ไม่ฟัง | แม่ | น้อยใจ"], "main": 0, "parts": ["x"]}, known)
check("มีรายการใหม่ -> ใช้รายการใหม่", m["issues"] == ["แม่ไม่ฟัง | แม่ | น้อยใจ"])
U._memo.clear()
U.remember(h1, known[0], 1)
script[:] = [{"reply": ["โทร 1234 นะครับ"]}, {"reply": ["โทร 5678 นะครับ"]}]
h3 = h1 + H(("ai", "ฟังแล้วหนักหลายเรื่องเลยครับ"), ("user", "เหนื่อยมาก"))
o = run(h3)
check(f"รอบนี้ใช้คำตอบสำรอง ({o['route']})", o["route"] == "fallback")
check("แต่ยังจำประเด็นเดิมไว้ให้ข้อความถัดไป", U.recall(h3 + H(("ai", "ครับ"), ("user", "ทำไงดี"))) is not None)
g, _ = U.validate({"reply": ["ลองทักไปว่า \"เราขอโทษนะ อยากคุยกันใหม่\" ดูนะครับ"], "want": "advice"}, H(("user", "ควรพูดยังไงดี")), DRAFT)
check("ให้วิธีกล่องเดียวพอแล้ว ไม่นับว่าบาง", g and not U.thin(g, []))

print("6) ไม่ลดทอนความรู้สึก / เก็บได้ 4 ประเด็น / ล้างเลขข้อ")
hd = H(("user", "จริงๆ เรื่องที่หนักสุดคือเพื่อนในทีมชอบโทษเราเวลาแพ้"))
dis = {"issues": ["0) เพื่อนในทีมโทษเวลาแพ้ | แย่", "[1] ซ้อมทุกเย็น | เหนื่อย", "การบ้านเยอะ | เหนื่อย", "แม่ขู่เรื่องค่าย | กังวล", "เรื่องที่ห้า | เบื่อ"],
       "main": 0, "want": "vent",
       "reply": ["โดนเพื่อนในทีมโทษทุกครั้งที่แพ้ คงเจ็บและเหนื่อยใจมากเลยนะครับ", "เวลาแพ้เพื่อนโทษกันนี่มันก็เป็นเรื่องปกติไหมครับ"]}
g, _ = U.validate(dis, hd, DRAFT)
check(f"กล่องที่ลดทอนความรู้สึกถูกตัด ({g and g['parts']})", g and len(g["parts"]) == 1 and "ปกติ" not in g["parts"][0])
check(f"ประเด็นเก็บได้ 4 ข้อ และไม่มีเลขข้อ ({g and g['issues']})", g and len(g["issues"]) == 4 and g["issues"][0].startswith("เพื่อน") and g["issues"][1].startswith("ซ้อม"))
ok_norm = dict(dis, reply=["โดนเพื่อนในทีมโทษทุกครั้งที่แพ้ คงเจ็บและเหนื่อยใจมากเลยนะครับ", "ที่รู้สึกแย่เป็นเรื่องปกติมากเลยครับ แล้วตอนนั้นมีใครอยู่ข้างคุณไหมครับ"])
g, _ = U.validate(ok_norm, hd, DRAFT)
check("บอกว่าความรู้สึกนั้นเป็นเรื่องปกติ (ยอมรับความรู้สึก) ผ่านได้", g and len(g["parts"]) == 2)

print("7) ไม่ส่งครึ่งประโยค / ลบคำแข็ง / รวมประเด็นซ้ำ")
hf = H(("user", "เพื่อนในทีมชอบโทษเราเวลาแพ้"), ("ai", "ลองคุยกับเพื่อนในทีมดูไหม"), ("user", "ควรทำไงดี"))
fr = {"issues": ["แฟนคุยกับคนอื่น | เสียใจ", "แฟนคุยกับคนอื่น | ช็อก"], "want": "advice",
      "reply": ["เรื่องเพื่อนโทษเวลาแพ้ แน่ล่ะมันกดดันมากเลยนะครับ", "ลองคุยกับเพื่อนในทีมดูไหม ว่าเวลาแพ้โทษกันแบบนี้มันทำให้รู้สึกแย่ไหม",
                "ถ้ากลัวคุยกันไม่ดี ลองเขียนข้อความไปบอกความรู้สึกก่อนก็ได้ครับ"]}
g, _ = U.validate(fr, hf, {"parts": []})
check(f"ตัดส่วนซ้ำแล้วเหลือ 'ว่า...' -> ทิ้งทั้งกล่อง ({g and g['parts']})", g and not any(p.startswith("ว่า") for p in g["parts"]) and len(g["parts"]) == 2)
check("ลบคำว่า แน่ล่ะ", g and "แน่ล่ะ" not in " ".join(g["parts"]))
check(f"เรื่องเดียวกันคนละความรู้สึก รวมเป็นข้อเดียว ({g and g['issues']})", g and g["issues"] == ["แฟนคุยกับคนอื่น | เสียใจ"])

print("8) แนวทางเฉพาะตอนขอวิธี / วิธีต้องทำได้จริง")
REF = [{"reply_parts": ["บ้านไม่เหมือนที่ปลอดภัยเลย"], "options": [], "topic": "family_conflict"}]
pv = U.build_prompt(H(("user", "พ่อแม่จะหย่ากัน")), {"parts": []}, REF)
check("ระบายอยู่ -> ไม่ส่งแนวทางให้ LLM (กันลอกรายละเอียดที่ผู้ใช้ไม่ได้เล่า)", "บ้านไม่เหมือนที่ปลอดภัย" not in pv)
pa = U.build_prompt(H(("user", "พ่อแม่จะหย่ากัน ควรทำไงดี")), {"parts": []}, REF)
# g5 ส่งเป็น "วิธีจากคลังที่ตรวจแล้ว" (ไม่ส่งประโยคปลอบของคลัง) / G5_RAG=0 = แบบเดิม
check("ขอวิธี -> ส่งแนวทางให้ LLM", "บ้านไม่เหมือนที่ปลอดภัย" in pa or "วิธีจากคลังที่ตรวจแล้ว" in pa)
ha2 = H(("user", "โดนล้อเรื่องหุ่น ควรทำยังไงดี"))
g, why = U.validate({"want": "advice", "reply": ["โดนล้อแบบนี้คงเจ็บมากเลยนะครับ", "ลองทำสองอย่างพร้อมกันครับ"]}, ha2, {"parts": []})
check(f"'ลองทำสองอย่างพร้อมกัน' ไม่ใช่วิธีที่ทำได้จริง -> ไม่ผ่าน ({why})", g is None)
g, _ = U.validate({"want": "advice", "reply": ["โดนล้อแบบนี้คงเจ็บมากเลยนะครับ", "ลองบอกเพื่อนตรงๆ ว่าเราไม่โอเค หรือเดินออกมาจากวงนั้นก่อนครับ"]}, ha2, {"parts": []})
check("ให้วิธีที่ชัด ผ่าน", g is not None)

print("9) 'ไม่รู้สิ' ตอนยังไม่มีเรื่อง ใช้ข้อความชวนเล่าของระบบกฎ")
U._memo.clear()
nud = {"intent": "encourage_short_nudge", "parts": ["ไม่เป็นไรครับ"]}
check("ยังไม่มีเรื่อง -> ไม่ส่งให้ LLM", not U.should_use(nud, H(("user", "ไม่รู้สิ"))))
U.remember(h1, known[0], 0)
check("มีเรื่องที่จำไว้แล้ว -> ส่งให้ LLM (รู้ว่าคุยเรื่องอะไรอยู่)", U.should_use(nud, h1 + H(("ai", "เรื่องไหนหนักสุดครับ"), ("user", "ไม่รู้สิ"))))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
