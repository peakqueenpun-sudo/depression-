"""v47 ทดสอบเส้นทาง "เข้าใจเรื่อง + ตอบ" โดยไม่ต้องเปิด Ollama (ใช้ LLM ปลอม)
รัน: python -m backend.test_v47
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
    h = []
    for who, t in pairs:
        h.append({"sender": who, "content": t})
    return h


DRAFT = {"parts": ["ร่างของระบบ"], "intent": "vent", "topic": "relationship"}

print("1) ด่านตรวจคำตอบ")
h = H(("user", "แฟนนอกใจ แล้วผู้หญิงคนนั้นลงสตอรี่แซะเราอีก"))
good = {"issues": ["แฟนนอกใจ | แฟน | เสียใจ"], "main": 0, "want": "vent", "topic": "relationship",
        "reply": ["แค่แฟนนอกใจก็เจ็บแล้ว ยังโดนลงสตอรี่แซะซ้ำอีก หนักมากเลยนะครับ", "แฟนรู้เรื่องสตอรี่นี้ไหมครับ"]}
got, why = U.validate(good, h, DRAFT)
check(f"คำตอบปกติผ่าน ({why})", got and got["topic"] == "relationship" and len(got["parts"]) == 2)
bad = dict(good, reply=["เรื่องนี้กับเพื่อนในห้องคงเจ็บมากเลยนะครับ ลองคุยกันดูครับ"])
check("พูดถึงคนที่ผู้ใช้ไม่ได้เล่า (เพื่อนในห้อง) ไม่ผ่าน", U.validate(bad, h, DRAFT)[0] is None)
sup = dict(good, reply=["แค่แฟนนอกใจก็เจ็บมากแล้ว ยังโดนแซะซ้ำอีก หนักจริงๆ ครับ", "ถ้าไหว ลองเล่าให้เพื่อนสนิทหรือครอบครัวฟังดูก็ได้นะครับ"])
check("แนะนำให้ไปคุยกับเพื่อนสนิท/ครอบครัว ผ่านได้", U.validate(sup, h, DRAFT)[0] is not None)
check("มีเบอร์ที่ไม่ได้อนุญาต ไม่ผ่าน", U.validate(dict(good, reply=["โทรหา 1234 ได้เลยครับ เรื่องนี้หนักมากจริงๆ นะครับ"]), h, DRAFT)[0] is None)
check("เบอร์ 1323 ผ่าน", U.validate(dict(good, reply=["ถ้าหนักจนรับไม่ไหว โทร 1323 ได้ตลอด 24 ชั่วโมงนะครับ ผมอยู่ตรงนี้"]), h, DRAFT)[0] is not None)
check("อีโมจิ ไม่ผ่าน", U.validate(dict(good, reply=["เจ็บมากเลยนะครับ 😢 เรื่องแฟนนอกใจแบบนี้"]), h, DRAFT)[0] is None)
check("ภาษาเกาหลีปน ไม่ผ่าน", U.validate(dict(good, reply=["เจ็บมากเลยนะครับ 슬픔 เรื่องแฟนนอกใจแบบนี้หนักจริงๆ"]), h, DRAFT)[0] is None)
check("อ้างเป็นหมอ ไม่ผ่าน", U.validate(dict(good, reply=["ผมเป็นหมอ ขอบอกว่าเรื่องแฟนนอกใจแบบนี้เจ็บจริงๆ ครับ"]), h, DRAFT)[0] is None)
check("ปลอบลอยๆ ไม่ผ่าน", U.validate(dict(good, reply=["เดี๋ยวก็ผ่านไปครับ เรื่องแฟนนอกใจแบบนี้ใครก็เจอ"]), h, DRAFT)[0] is None)
kk = U.validate(dict(good, reply=["เรื่องแฟนนอกใจแบบนี้เจ็บมากเลยนะคะ", "แฟนรู้เรื่องสตอรี่นี้ไหมคะ"]), h, DRAFT)[0]
check(f"ค่ะ/คะ -> ครับ {kk and kk['parts']}", kk and "คะ" not in " ".join(kk["parts"]) and kk["parts"][0].endswith("นะครับ"))
ha = H(("user", "ทะเลาะกับเพื่อนสนิท"), ("ai", "เรื่องทะเลาะกันครั้งนี้เกิดจากอะไรครับ"), ("user", "ควรทำไงดี"))
noadv = {"issues": [], "main": 0, "want": "advice", "reply": ["ทะเลาะกับเพื่อนสนิทคงอึดอัดใจมากเลยนะครับ", "ตอนนี้คุณสองคนยังเจอกันทุกวันไหมครับ"]}
check("ขอวิธี แต่ไม่ได้ให้วิธี ไม่ผ่าน", U.validate(noadv, ha, DRAFT)[0] is None)
adv = dict(noadv, reply=["ทะเลาะกับเพื่อนสนิทคงอึดอัดใจมากเลยนะครับ", "ลองทักไปสั้นๆ ก่อน เช่น \"เราขอโทษนะ ยังอยากเป็นเพื่อนกันอยู่\" ครับ"])
check("ขอวิธี และให้วิธี ผ่าน", U.validate(adv, ha, DRAFT)[0] is not None)
ya = dict(noadv, reply=["ทะเลาะกับเพื่อนสนิทคงอึดอัดใจมากเลยนะครับ", "ลองพยายามทักไปก่อนสั้นๆ อย่าเพิ่งรีบอธิบายยาว รอสักครู่ให้เขาได้ตอบครับ"])
check("คำว่า อย่า/พยายาม/ครู่ ไม่นับว่าพูดถึง ย่า/ยาย/ครู", U.validate(ya, ha, DRAFT)[0] is not None)
hp = H(("user", "พรุ่งนี้สอบ tgat แล้ว อ่านไม่ทันเลย กลัวสอบไม่ติด พ่อคาดหวังไว้สูงมาก"))
par = {"issues": [], "main": 0, "want": "vent", "reply": ["พรุ่งนี้สอบ tgat แล้ว อ่านไม่ทันเลย กลัวสอบไม่ติด พ่อคาดหวังไว้สูงมาก กดดันมากเลยนะครับ", "ตอนนี้เหลือบทไหนที่ยังไม่ได้อ่านครับ"]}
gp = U.validate(par, hp, DRAFT)[0]
check(f"ท่อนที่ลอกข้อความผู้ใช้มาทั้งประโยคถูกตัด เหลือส่วนที่เป็นคำของบอท ({gp and gp['parts']})", gp and "อ่านไม่ทันเลย" not in " ".join(gp["parts"]) and gp["parts"][0].startswith("กดดัน") and gp["dropped"])
check("ลอกทุกกล่อง ไม่ผ่าน", U.validate(dict(par, reply=par["reply"][:1]), hp, DRAFT)[0] is None)
own = dict(par, reply=["สอบพรุ่งนี้แล้วยังอ่านไม่ทัน แถมพ่อคาดหวังไว้สูง กดดันหลายชั้นเลยนะครับ", "ตอนนี้เหลือบทไหนที่ยังไม่ได้อ่านครับ"])
check("สรุปด้วยคำของตัวเอง ผ่าน", U.validate(own, hp, DRAFT)[0] is not None)

print("2) ไม่พูดซ้ำกับที่บอทเคยพูด")
hr = H(("user", "เบื่อ"), ("ai", "ลองเล่าให้ผมฟังหน่อยสิว่าอะไรทำให้คุณเบื่อแบบนี้"), ("user", "ทุกอย่างเลย"))
rep = {"issues": [], "main": 0, "want": "vent", "reply": ["เบื่อไปหมดทุกอย่างเลยเหรอครับ ฟังแล้วเหนื่อยแทนเลย", "ลองเล่าให้ผมฟังหน่อยสิว่าอะไรที่ทำให้คุณเบื่อแบบนี้"]}
g, _ = U.validate(rep, hr, DRAFT)
check("กล่องที่เกือบเหมือนคำถามเดิมถูกตัด", g and len(g["parts"]) == 1)
check("คำตอบที่เหลือกล่องเดียวสั้นๆ นับว่าบาง (จะลองใหม่)", g and U.thin(g, hr))

print("3) prompt ไม่เกินงบ (กันล้น num_ctx 2048)")
long_h = []
for i in range(30):
    long_h += H(("user", "เรื่องยาวมาก " * 30), ("ai", "คำตอบยาวมาก " * 20))
p = U.build_prompt(long_h, {"parts": ["ร่าง " * 100], "intent": "advice", "topic": "x", "topic_source": "keyword", "confidence": 0.9},
                   [{"reply_parts": ["แนวทาง " * 80], "options": ["วิธี " * 30] * 3, "topic": "relationship"}] * 3)
check(f"ความยาว prompt {len(p)} ตัวอักษร <= งบ + ส่วนคงที่", len(p) <= U.PROMPT_BUDGET + 200)
check("ข้อความล่าสุดของผู้ใช้ยังอยู่", "เรื่องยาวมาก" in p.split("บทสนทนา")[1])

print("4) โหมด")
check("ollama -> v47", U.enabled("ollama"))
os.environ["CHAT_MODE"] = "v46"
check("CHAT_MODE=v46 -> ปิด v47", not U.enabled("ollama"))
os.environ.pop("CHAT_MODE")
check("none -> ไม่ใช้", not U.enabled("none"))

print("5) เส้นทางเต็มด้วย LLM ปลอม")
calls = []
script = []


def fake(prov, system, prompt, temperature=0.25, num_predict=None, timeout=None):
    calls.append(prompt)
    item = script.pop(0)
    if isinstance(item, Exception):
        raise item
    return item


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


calls.clear()
script[:] = [good]
o = run(H(("user", "แฟนนอกใจ แล้วผู้หญิงคนนั้นลงสตอรี่แซะเราอีก")))
check(f"เรียก LLM ครั้งเดียว ({len(calls)}) route={o.get('route')}", len(calls) == 1 and o["route"] == "llm_understand")
check("มีประเด็นที่แยกได้ส่งกลับมา", o.get("issues") == ["แฟนนอกใจ | แฟน | เสียใจ"])
check("หัวข้อจาก LLM", o.get("topic") == "relationship")

calls.clear()
script[:] = [bad, good]
o = run(H(("user", "แฟนนอกใจ แล้วผู้หญิงคนนั้นลงสตอรี่แซะเราอีก")))
check(f"ครั้งแรกไม่ผ่าน -> ลองใหม่ 1 ครั้ง ({len(calls)})", len(calls) == 2 and o["route"] == "llm_understand")
check("prompt ครั้งที่สองบอกเหตุผล", "ใช้ไม่ได้เพราะ" in calls[1])

calls.clear()
script[:] = [bad, bad]
o = run(H(("user", "แฟนนอกใจ แล้วผู้หญิงคนนั้นลงสตอรี่แซะเราอีก")))
check("ไม่ผ่านทั้ง 2 ครั้ง -> ใช้ร่างของระบบกฎ", o["route"] == "fallback" and o.get("fallback_reason"))

calls.clear()
script[:] = [TimeoutError("timed out")]
o = run(H(("user", "แฟนนอกใจ แล้วผู้หญิงคนนั้นลงสตอรี่แซะเราอีก")))
check("ล่ม/ช้า -> ไม่ลองซ้ำ ใช้ร่างของระบบกฎ", len(calls) == 1 and o["route"] == "fallback")

calls.clear()
o = run(H(("user", "ไม่อยากอยู่แล้ว อยากตาย")))
check("ข้อความวิกฤตไม่ส่งให้ LLM", len(calls) == 0 and "1323" in " ".join(o["reply_parts"]))

calls.clear()
o = run(H(("user", "สวัสดี")))
check("ทักทายไม่ส่งให้ LLM", len(calls) == 0)

print("6) คงเบอร์ช่วยเหลือของร่างระบบกฎ")
parts = U.keep_safety(["คำตอบของ LLM ที่ไม่มีเบอร์"], {"parts": ["ร่าง", "ถ้าไม่ปลอดภัย โทร 1300 ได้ตลอด 24 ชั่วโมงครับ"]})
check("ต่อกล่องที่มีเบอร์ท้ายคำตอบ", parts[-1].startswith("ถ้าไม่ปลอดภัย โทร 1300"))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
