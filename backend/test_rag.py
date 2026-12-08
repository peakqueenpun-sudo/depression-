"""v38 ทดสอบ RAG แบบเบา + การคุม Gemini: python -m backend.test_rag
ไม่ต้องมี API key จริง (แทนที่การเรียก Gemini ด้วยตัวปลอมที่จดว่าระบบส่งอะไรไป)"""
import os
import time

from . import ai, rag_engine

# v39: ชุดนี้ทดสอบเส้นทางแบบ v38 (RAG_MODE=v38) ตามเดิมทุกข้อ ส่วน v39 อยู่ท้ายไฟล์ (test_rag_v39)
os.environ["RAG_MODE"] = "v38"
os.environ["CHAT_MODE"] = "v46"  # g1: Gemini ใช้เส้นทาง v47 เป็นค่าเริ่มต้นแล้ว ไฟล์นี้ทดสอบเส้นทาง v38 แบบเดิม
os.environ.pop("LLM_PROVIDER", None)
ok = True


def check(name, cond):
    global ok
    print(("  ✓ " if cond else "  ✗ ") + name)
    ok = ok and cond


ids = lambda refs: [r["id"] for r in refs]

print("ค้นแนวทาง (Top-3)")
t = time.time()
rag_engine.get_index()
check(f"สร้าง index เร็ว ({(time.time() - t) * 1000:.0f} ms) และมีเอกสารจาก 3 แหล่ง",
      {d["kind"] for d in rag_engine.get_index().docs} == {"topic", "fewshot", "listen"})
CASES = [
    ("โดนเพื่อนล้อทุกวันจนไม่อยากไปโรงเรียน", "bullying", "topic:bullying"),
    ("การบ้านเยอะมากทำไม่ทัน เครียด", "study_stress", "topic:study_stress"),
    ("พ่อแม่จะหย่ากัน", None, "fewshot:divorce"),
    ("แฟนนอกใจ", "relationship", "fewshot:cheating"),
    ("กลัวเป็นภาระคนอื่นเลยไม่อยากเล่า", None, "listen:hesitate_burden"),
    ("ไม่ต้องแนะนำนะ แค่อยากให้ฟัง", None, "listen:just_listen"),
    ("อืม", None, "listen:short_nudge"),
    ("เงินไม่พอใช้ เดือนนี้แย่มาก", "finance", "topic:finance"),
]
for text, topic, want in CASES:
    got = ids(rag_engine.retrieve(text, topic, intent="vent"))
    check(f"\"{text}\" -> อันดับ 1 = {want} (ได้ {got})", got[:1] == [want] and len(got) <= 3)
for text in ("วันนี้กินข้าวมันไก่", "ดูหนังกับเพื่อนมา"):
    check(f"เรื่องทั่วไป \"{text}\" -> ไม่มีแนวทาง (ตอบรับฟังเรียบๆ)", rag_engine.retrieve(text, None, intent="vent") == [])
refs = rag_engine.retrieve("โดนเพื่อนล้อ แล้วก็เรียนไม่ทันด้วย", "bullying", intent="vent")
check("metadata filter: จับหัวข้อได้ -> ไม่เอาแนวทางของหัวข้ออื่น", all(r["topic"] in (None, "bullying") for r in refs))
check("ภาวะวิกฤต -> ไม่ค้นเลย", rag_engine.retrieve("อยากตาย", None, sentiment="crisis") == [])
vent = rag_engine.retrieve("การบ้านเยอะมากทำไม่ทัน", "study_stress", intent="vent")[0]["guide"]
adv = rag_engine.retrieve("การบ้านเยอะมากทำไม่ทัน ทำไงดี", "study_stress", intent="advice")[0]["guide"]
check("ผู้ใช้ไม่ได้ขอคำแนะนำ -> แนวทางไม่มีทางเลือก/คำแนะนำ (ห้ามสั่งสอน)", "ทางเลือก" not in vent)
check("ผู้ใช้ขอคำแนะนำ -> มีทางเลือกเล็กๆ ให้เลือก", "ทางเลือก" in adv)
check("ไม่มีแนวทาง -> สั่งให้ตอบรับฟังเรียบๆ + ถามปลายเปิด", "ถามคำถามปลายเปิด" in rag_engine.format_block([]))
t = time.time()
for _ in range(50):
    rag_engine.retrieve("ช่วงนี้เครียดเรื่องเรียนมาก พ่อแม่ก็กดดัน", None)
check(f"ค้น 1 ครั้งใช้เวลาเฉลี่ย {(time.time() - t) * 20:.1f} ms (ไม่ถึง 20 ms)", (time.time() - t) * 20 < 20)

print("ส่งให้ Gemini (ตัวปลอม)")
calls = []


def fake(system, contents, max_tokens, temperature=0.7, timeout=30):
    calls.append({"text": contents[-1]["parts"][0]["text"], "temperature": temperature, "system": system})
    return ""  # คืนว่าง -> ระบบต้องถอยไปใช้ร่างของตัวเอง


real_call, real_key = ai._call_gemini, os.environ.get("GEMINI_API_KEY")
ai._call_gemini = fake
os.environ["GEMINI_API_KEY"] = "test-key"
try:
    h = [{"sender": "user", "content": "ช่วงนี้การบ้านเยอะมาก ทำไม่ทันเลย เครียดมาก"}]
    out = ai.reply_to_chat(h, "negative")
    chat_calls = [c for c in calls if "[Reference Guidelines]" in c["text"]]
    check("คำตอบที่ส่ง Gemini มี [Reference Guidelines] + กฎเหล็ก", bool(chat_calls) and "กฎเหล็ก" in chat_calls[-1]["text"])
    check("temperature = 0.25", bool(chat_calls) and chat_calls[-1]["temperature"] == ai.LLM_TEMPERATURE == 0.25)
    check("บันทึกว่าใช้แนวทางไหน (rag_refs) ไว้ทำ analytics", "topic:study_stress" in out.get("rag_refs", []))
    check("Gemini ตอบไม่ได้ -> ใช้ร่างของระบบ (ผู้ใช้ยังได้คำตอบ)", bool(out["reply_parts"]))
    calls.clear()
    out = ai.reply_to_chat([{"sender": "user", "content": "ไม่อยากอยู่แล้ว อยากตาย"}], "crisis")
    check("ภาวะวิกฤต -> ไม่ส่งให้ Gemini แต่งเลย ใช้ข้อความตายตัวพร้อม 1323",
          not [c for c in calls if "[Reference Guidelines]" in c["text"]] and "1323" in out["reply_text"])
finally:
    ai._call_gemini = real_call
    if real_key is None:
        os.environ.pop("GEMINI_API_KEY", None)
    else:
        os.environ["GEMINI_API_KEY"] = real_key

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
