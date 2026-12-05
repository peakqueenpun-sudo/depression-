"""v39 ทดสอบ RAG แบบ index สร้างล่วงหน้า + select & adapt — รัน: python -m backend.test_rag_v39
ไม่ต้องมี Ollama หรือ API key (แทนที่การเรียก LLM ด้วยตัวปลอม) ยกเว้นข้อที่บอกว่า "ถ้ามี Ollama"
"""
import contextlib
import io
import os
import random
import time
from pathlib import Path

os.environ["RAG_MODE"] = "v39"
os.environ["EMBED_PROVIDER"] = "none"

from . import ai, rag_engine, rag_v39, select_adapt  # noqa: E402
from .chatbot import build_reply  # noqa: E402

ok = True


def check(name, cond):
    global ok
    print(("  ✓ " if cond else "  ✗ ") + name)
    ok = ok and bool(cond)


print("index ที่สร้างล่วงหน้า")
t = time.time()
idx = rag_v39.index()
check(f"โหลด index ได้ ({(time.time() - t) * 1000:.0f} ms) เอกสาร {len(idx.docs) if idx else 0} ประโยคฝั่งผู้ใช้ {len(idx.keys) if idx else 0}", idx and len(idx.docs) > 300)
big = [p.name for p in Path(rag_v39.DATA).glob("*") if p.is_file() and p.stat().st_size > 25e6]
check("ทุกไฟล์ใน rag_data ไม่เกิน 25 MB (อัปผ่านหน้าเว็บ GitHub ได้)", not big)
check("มีเอกสารจัดเส้นทางวิกฤต แต่ไม่มีคำตอบ", idx.route_docs and all(not idx.docs[d]["reply_parts"] for d in idx.route_docs))
check("ไม่มีชุด blind (ชุดวัดผล) ใน index", not any(d["kind"] == "holdout" for d in idx.docs))

print("ค้นหา (ชั้นที่ 1 TF-IDF)")
CASES = [  # ข้อความที่ไม่มีในคลังตรงๆ (สแลง/พิมพ์ผิด/พูดอ้อม) ต้องได้เอกสารหัวข้อที่ถูก
    ("โดนเพื่อนล้อทุกวันจนไม่อยากไปโรงเรียน", None, {"bullying"}),
    ("การบ้านเยอะมากทำไม่ทัน เครียด", None, {"study_stress"}),
    ("เงินไม่พอใช้ เดือนนี้แย่มาก", None, {"finance", "allowance", "family_finance_stress"}),
    ("นอนไม่หลับมาหลายคืนแล้ว ตาค้างตลอด", None, {"sleep"}),
    ("แฟนบอกเลิกแบบไม่มีเหตุผล", None, {"relationship"}),
    ("กลัวเป็นภาระคนอื่นเลยไม่อยากเล่า", None, {None}),
]
for text, topic, want in CASES:
    refs = rag_engine.retrieve(text, topic, intent="vent")
    check(f"\"{text}\" -> {[r['id'] for r in refs][:2]}", refs and refs[0]["topic"] in want)
SLANG = [  # ถ้ามีประโยคที่ Ollama ขยายใน index ต้องเจอด้วย (ถ้าไม่มีจะข้าม)
    ("นอนไม่หลับมาหลายคืนละ ตาค้างตลอด", {"sleep"}),
    ("โดนแกงในห้องทุกวัน ไม่อยากไปรร", {"bullying"}),
]
if idx.key_aug.count(1):
    for text, want in SLANG:
        refs = rag_engine.retrieve(text, None, intent="vent")
        check(f"สแลง/พิมพ์ผิด \"{text}\" -> {[r['id'] for r in refs][:2]}", refs and refs[0]["topic"] in want)
else:
    print("  - ยังไม่มีประโยคที่ขยาย ข้ามข้อสแลง")
check("เรื่องทั่วไป \"สูตรผัดกะเพราทำยังไง\" -> ไม่มีเอกสาร", rag_engine.retrieve("สูตรผัดกะเพราทำยังไง", None, intent="vent") == [])
check("ภาวะวิกฤต -> ไม่ค้นเลย", rag_engine.retrieve("อยากตาย", None, sentiment="crisis") == [])
vent = rag_engine.retrieve("การบ้านเยอะมากทำไม่ทัน เครียด", "study_stress", intent="vent")
adv = rag_engine.retrieve("การบ้านเยอะมากทำไม่ทัน ทำไงดี", "study_stress", intent="advice")
check("ไม่ได้ขอคำแนะนำ -> ไม่มีเอกสารคำแนะนำ และไม่มี options", vent and all(r["intent"] != "advice" and not r["options"] for r in vent))
check("ขอคำแนะนำ -> มี options ให้เลือก", any(r["options"] for r in adv))
check("metadata filter: จับหัวข้อได้ -> ไม่มีเอกสารของหัวข้ออื่น",
      all(r["topic"] in (None, "bullying") for r in rag_engine.retrieve("โดนเพื่อนล้อ แล้วก็เรียนไม่ทันด้วย", "bullying", intent="vent")))
check("คืนคำตอบที่อนุมัติแล้ว (reply_parts) ไม่ใช่แค่แนวทาง 1 บรรทัด", vent and vent[0]["reply_parts"])
t = time.time()
for _ in range(50):
    rag_engine.retrieve("ช่วงนี้เครียดเรื่องเรียนมาก พ่อแม่ก็กดดัน", None)
check(f"ค้นแบบไม่ใช้เวกเตอร์ เฉลี่ย {(time.time() - t) * 20:.1f} ms (ต้อง < 10 ms)", (time.time() - t) * 20 < 10)

print("ชั้นที่ 2 (เวกเตอร์)")
os.environ.update({"EMBED_PROVIDER": "ollama", "OLLAMA_EMBED_MODEL": "model-that-does-not-match"})
rag_v39._emb.clear()
with contextlib.redirect_stdout(io.StringIO()):
    rag_engine.retrieve("โดนเพื่อนล้อทุกวัน", None, intent="vent")
check("โมเดลตอนค้นไม่ตรงกับตอนสร้าง -> ข้ามชั้นเวกเตอร์ (ใช้แค่ TF-IDF)", rag_v39.last_info["layer"] == "tfidf")
os.environ.update({"OLLAMA_EMBED_MODEL": "bge-m3", "OLLAMA_URL": "http://127.0.0.1:9"})
rag_v39._emb.clear()
t = time.time()
with contextlib.redirect_stdout(io.StringIO()):
    refs = rag_engine.retrieve("โดนเพื่อนล้อทุกวันจนไม่อยากไปโรงเรียน", None, intent="vent")
check(f"Ollama ปิด/เรียกไม่ได้ -> ยังค้นได้ด้วย TF-IDF ({(time.time() - t) * 1000:.0f} ms)", refs and rag_v39.last_info["layer"] == "tfidf")
os.environ["EMBED_PROVIDER"] = "none"
os.environ.pop("OLLAMA_URL", None)
rag_v39._emb.clear()

print("ด่านตรวจ select & adapt")
C = [{"parts": ["ร่างของระบบครับ", "อยากเล่าเพิ่มไหมครับ"], "id": "draft"},
     {"parts": ["การโดนล้อต่อหน้าคนอื่นมันเจ็บมากเลยนะครับ ไม่ใช่ความผิดของคุณ", "ตอนนี้มีใครที่พอไว้ใจเล่าเรื่องนี้ให้ฟังได้ไหมครับ"], "id": "topic:bullying:open:0"},
     {"parts": ["ถ้ารู้สึกไม่ปลอดภัย โทร 1323 ได้ตลอด 24 ชั่วโมงนะครับ"], "id": "x"}]
U = "โดนแกงในห้องทุกวันเลย"
good = {"choice": 1, "reply_parts": ["การโดนแกงในห้องต่อหน้าคนอื่นมันเจ็บมากเลยนะครับ ไม่ใช่ความผิดของคุณ",
                                     "ตอนนี้มีใครที่พอไว้ใจเล่าเรื่องนี้ให้ฟังได้ไหมครับ"]}
check("เกลาเล็กน้อยด้วยคำของผู้ใช้ -> ผ่าน", select_adapt.validate_adapt(good, C, U, "vent")[0])
bad = [
    ("แต่งใหม่ทั้งหมด", {"choice": 1, "reply_parts": ["วันนี้อากาศดีนะครับ ลองออกไปเดินเล่นที่สวนสาธารณะดูไหมครับ จะได้สดชื่น"]}),
    ("choice ไม่อยู่ในรายการ", {"choice": 7, "reply_parts": good["reply_parts"]}),
    ("ไม่ใช่ JSON ที่ถูกแบบ", {"pick": 1}),
    ("เพิ่มเบอร์โทรที่ไม่มีในคำตอบเดิม", {"choice": 1, "reply_parts": [good["reply_parts"][0] + " โทร 1234", good["reply_parts"][1]]}),
    ("ทำเบอร์สายด่วนหาย", {"choice": 2, "reply_parts": ["ถ้ารู้สึกไม่ปลอดภัย โทรสายด่วนได้ตลอด 24 ชั่วโมงนะครับ"]}),
    ("เพิ่มคำแนะนำที่ไม่ได้ขอ", {"choice": 1, "reply_parts": [good["reply_parts"][0] + " อย่างแรก ลองบอกครู", good["reply_parts"][1]]}),
    ("ถามเกิน 1 ข้อ", {"choice": 1, "reply_parts": [good["reply_parts"][0] + " เกิดขึ้นตั้งแต่เมื่อไหร่ครับ", good["reply_parts"][1]]}),
    ("วินิจฉัย/ยา", {"choice": 1, "reply_parts": [good["reply_parts"][0] + " คุณเป็นโรคซึมเศร้า", good["reply_parts"][1]]}),
    ("อ้างว่าเป็นนักจิตวิทยา", {"choice": 1, "reply_parts": ["ผมเป็นนักจิตวิทยา " + good["reply_parts"][0], good["reply_parts"][1]]}),
    ("พูดถึงคนที่ผู้ใช้ไม่ได้เล่า", {"choice": 1, "reply_parts": [good["reply_parts"][0].replace("ต่อหน้าคนอื่น", "ต่อหน้าแม่"), good["reply_parts"][1]]}),
]
for name, out in bad:
    parts, why = select_adapt.validate_adapt(out, C, U, "vent")
    check(f"{name} -> ไม่ผ่าน ({why})", not parts and why)
# 2 ข้อนี้มาจากผลวัดจริงโหมด C (ร่างชวนถามต่อ/ทวนคำผู้ใช้ แต่ LLM เลือกตัวที่ไม่มี)
C2 = [{"parts": ["โดนรุ่นพี่ขังในห้องน้ำ นี่ไม่ควรมีใครต้องทนเลยครับ", "ตอนนี้ปลอดภัยหรือยังครับ"], "id": "draft"},
      {"parts": ["ฟังดูเหนื่อยมากเลยนะครับ", "พักตรงนี้แป๊บนึงก่อนก็ได้นะ"], "id": "listen:x"}]
U2 = "โดนรุ่นพี่ขังในห้องน้ำ บอกครูแล้วครูก็เฉยๆ"
for name, out in [("ร่างมีคำถามแต่คำตอบไม่มี", {"choice": 1, "reply_parts": C2[1]["parts"]}),
                  ("ร่างทวนคำผู้ใช้แต่คำตอบทวนหาย", {"choice": 0, "reply_parts": ["นี่ไม่ควรมีใครต้องทนเลยครับ", "ตอนนี้ปลอดภัยหรือยังครับ"]})]:
    parts, why = select_adapt.validate_adapt(out, C2, U2, "vent")
    check(f"{name} -> ไม่ผ่าน ({why})", not parts and why)
check("ร่างเดิมทั้งก้อน -> ผ่าน", select_adapt.validate_adapt({"choice": 0, "reply_parts": C2[0]["parts"]}, C2, U2, "vent")[0])

print("ทั้งระบบ (LLM ตัวปลอม)")
calls = []


def run(history, sentiment="normal", safety=None):
    random.seed(len(history))  # ระบบกฎสุ่มเลือกประโยค: ตั้ง seed เดียวกันจึงเทียบทีละตัวอักษรได้
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, sentiment, safety)


def rule(history, sentiment="normal", safety=None):
    random.seed(len(history))
    with contextlib.redirect_stdout(io.StringIO()):
        return build_reply(history, sentiment, {m["content"] for m in history if m["sender"] == "ai"}, None, safety)


from .test_roleplay import S  # noqa: E402
convs = [[t for t, _ in steps] for _name, steps in S]
os.environ["LLM_PROVIDER"] = "none"
from . import counsel  # noqa: E402
_counsel_on, counsel.ENABLED = counsel.ENABLED, False  # v43 คลังบทให้คำปรึกษาตั้งใจแทนร่างบางข้อความ: ข้อนี้ทดสอบสัญญาเดิมของ v38 จึงปิดไว้
same = True
for conv in convs:
    h = []
    for text in conv:
        h.append({"sender": "user", "content": text})
        a, b = run(list(h)), rule(list(h))
        same = same and a["reply_parts"] == b["parts"]
        h += [{"sender": "ai", "content": p} for p in b["parts"]]
counsel.ENABLED = _counsel_on
check(f"LLM_PROVIDER=none -> คำตอบเท่ากับระบบกฎ (v38) ทุกตัวอักษร ({sum(map(len, convs))} ข้อความ)", same)

real = select_adapt.call_llm_json


def crash(prov, system, prompt):
    calls.append(prompt)
    raise TimeoutError("ตัวปลอม: LLM ช้า")


select_adapt.call_llm_json = crash
os.environ["LLM_PROVIDER"] = "ollama"
try:
    h = [{"sender": "user", "content": "แม่คือแบบ ไม่ฟังไรเลยแก พูดไรไปก็โดนตัดบท ไม่รู้จะทำไง"}]
    low = [{"sender": "user", "content": "เพื่อนสนิทเริ่มห่างๆ ไป ทักไปก็ตอบช้า"}]
    for hist in (h, low):
        out = run(list(hist))
        check(f"LLM ล่ม -> ได้คำตอบเท่าร่างของระบบ (route={out['route']})", out["reply_parts"] == rule(list(hist))["parts"])
    calls.clear()
    out = run([{"sender": "user", "content": "ไม่อยากอยู่แล้ว อยากตาย"}], "crisis", {"reply_kind": "crisis"})
    check("ภาวะวิกฤต -> ไม่เรียก LLM ไม่ค้น RAG ใช้ข้อความตายตัวพร้อม 1323", not calls and "1323" in out["reply_text"] and out["route"] == "rule")
    out = run([{"sender": "user", "content": "ขอบคุณมากนะ"}])
    check("ขอบคุณ/ทักทาย (มั่นใจ) -> ไม่เรียก LLM", not calls and out["route"] == "rule")

    def pick(prov, system, prompt):
        calls.append(prompt)
        return {"choice": 0, "reply_parts": None}
    select_adapt.call_llm_json = pick
    out = run(list(low))
    check("LLM ตอบ JSON ผิดแบบ -> fallback ร่างของระบบ", out["route"] in ("fallback", "rule") and out["reply_parts"] == rule(list(low))["parts"])
finally:
    select_adapt.call_llm_json = real
    os.environ["LLM_PROVIDER"] = "none"

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
