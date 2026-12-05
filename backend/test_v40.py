"""ทดสอบสิ่งที่เพิ่มใน v40 (ใช้ LLM ตัวปลอม ไม่ต้องมี Ollama หรือคีย์จริง)
python -m backend.test_v40

1) LLM ช่วยเลือกหัวข้อ (topic_classifier) ตอบได้แค่ชื่อหัวข้อที่มีใน KNOWLEDGE หรือ "none" ตอบอย่างอื่น/ล่ม = ใช้ผลระบบกฎ
2) เรียกเลือกหัวข้อเฉพาะตอนระบบกฎไม่มั่นใจ และไม่เรียกเลยตอนวิกฤต
3) LLM_COVERAGE=narrow = ทางเดินแบบ v39 (ไม่มีระดับ adapt) / LLM_TOPIC=0 = ปิดตัวช่วยเลือกหัวข้อ
4) ระดับ adapt (ระบบกฎมั่นใจหัวข้อ) ส่งให้ LLM เฉพาะคำตอบหัวข้อเดียวกัน (LLM เปลี่ยนเรื่องไม่ได้)
"""
import contextlib
import importlib
import io
import os
import random

os.environ["RAG_MODE"] = "v39"
os.environ["EMBED_PROVIDER"] = "none"
os.environ.pop("LLM_TOPIC", None)
os.environ.pop("LLM_COVERAGE", None)

from . import ai, chatbot, select_adapt  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok = ok and bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


real = select_adapt.call_llm_json
calls = []

print("ตัวช่วยเลือกหัวข้อ")
try:
    for answer, want in (({"topic": "sleep"}, "sleep"), ({"topic": "none"}, "none"), ({"topic": "hack_the_bot"}, None),
                         ("ไม่ใช่ JSON", None), ({"x": 1}, None)):
        select_adapt.call_llm_json = lambda prov, s, p, **k: answer
        clf = select_adapt.topic_classifier("ollama")
        got = quiet(clf, [{"sender": "user", "content": "ทดสอบ"}], ["sleep"], None)
        check(f"LLM ตอบ {answer!r} -> {got!r}", got == want)

    def boom(prov, s, p, **k):
        raise TimeoutError("ตัวปลอม: ช้า")
    select_adapt.call_llm_json = boom
    check("LLM ล่ม -> None (ใช้ผลระบบกฎ)", quiet(select_adapt.topic_classifier("ollama"), [{"sender": "user", "content": "ทดสอบ"}], [], None) is None)

    def spy(prov, s, p, **k):
        calls.append(p)
        return {"topic": "finance"}
    select_adapt.call_llm_json = spy
    clf = select_adapt.topic_classifier("ollama")
    sure_h = [{"sender": "user", "content": "นอนไม่หลับมาหลายคืนแล้ว ตื่นกลางดึกตลอด"}]
    calls.clear()
    info = quiet(chatbot.detect_topic_info, sure_h, clf)
    check(f"ระบบกฎมั่นใจ (sleep) -> ไม่ถาม LLM ({len(calls)} ครั้ง, หัวข้อ {info['topic']})", not calls and info["topic"] == "sleep")
    vague = [{"sender": "user", "content": "ช่วงนี้มันแบบ ไม่ไหวอะ เรื่องมันเยอะไปหมด"}]
    calls.clear()
    info = quiet(chatbot.detect_topic_info, vague, clf)
    check(f"ระบบกฎไม่มั่นใจ -> ถาม LLM แล้วใช้หัวข้อที่ตอบ ({len(calls)} ครั้ง, หัวข้อ {info['topic']})",
          calls and info["topic"] == "finance")
    check("ข้อความที่ส่งให้ LLM ตัดข้อมูลส่วนตัวแล้ว", "0812345678" not in quiet(ai.topic_prompt, [{"sender": "user", "content": "โทรมา 0812345678"}], [], None)[1])

    print("ทั้งระบบ")
    os.environ["LLM_PROVIDER"] = "ollama"
    calls.clear()
    out = quiet(ai.reply_to_chat, [{"sender": "user", "content": "ไม่อยากอยู่แล้ว อยากตาย"}], "crisis", {"reply_kind": "crisis"})
    check("วิกฤต -> ไม่ถาม LLM เลย (ทั้งเลือกหัวข้อและเลือกคำตอบ) ใช้ข้อความตายตัวพร้อม 1323", not calls and "1323" in out["reply_text"])
    os.environ["LLM_TOPIC"] = "0"
    calls.clear()
    quiet(ai.reply_to_chat, list(vague), "normal", None)
    check("LLM_TOPIC=0 -> ไม่ถาม LLM เรื่องหัวข้อ", not any("รายการหัวข้อ" in c or "ระบบคาดว่า" in c for c in calls))
    os.environ.pop("LLM_TOPIC")

    print("ขอบเขตที่ LLM ช่วย (coverage)")
    draft = {"topic": "sleep", "topic_source": "keyword", "confidence": 0.85, "intent": "vent", "layout": "story", "parts": ["x"]}
    long_h = [{"sender": "user", "content": "นอนไม่หลับมาหลายคืนแล้ว ตื่นกลางดึกตลอด ตอนเช้าก็เพลียมาก"}]
    check("wide + ระบบกฎมั่นใจ + ข้อความยาวพอ -> adapt", select_adapt.confidence(draft, long_h) == "adapt")
    check("ข้อความสั้น -> high (ไม่เรียก LLM)", select_adapt.confidence(draft, [{"sender": "user", "content": "นอนไม่หลับ"}]) == "high")
    os.environ["LLM_COVERAGE"] = "narrow"
    importlib.reload(select_adapt)
    check("LLM_COVERAGE=narrow -> ไม่มีระดับ adapt (เหมือน v39)", select_adapt.confidence(draft, long_h) == "high")
    os.environ.pop("LLM_COVERAGE")
    importlib.reload(select_adapt)

    seen = []

    def pick(prov, s, p, **k):
        seen.append(p)
        return {"choice": 0, "reply_parts": None}
    select_adapt.call_llm_json = pick
    random.seed(1)
    out = quiet(ai.reply_to_chat, list(long_h), "normal", None)
    from .rag_v39 import index
    topic_of = {d["id"]: d["topic"] for d in index().docs}
    refs = out.get("rag_refs", [])
    leaked = [r for r in refs if topic_of.get(r) not in (None, out.get("topic"))]
    check(f"adapt -> ตัวเลือกจากคลังเป็นหัวข้อเดียวกันเท่านั้น (หัวข้อ {out.get('topic')}, ตัวเลือก {refs}, เรียก LLM {len(seen)} ครั้ง)",
          seen and refs and not leaked)
finally:
    select_adapt.call_llm_json = real
    os.environ["LLM_PROVIDER"] = "none"

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
