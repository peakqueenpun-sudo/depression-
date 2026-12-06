"""ทดสอบสิ่งที่เพิ่มใน v41 (ใช้ LLM ตัวปลอม ไม่ต้องมี Ollama หรือคีย์จริง)
python -m backend.test_v41

1) ด่านเก็บกวาดหลัง LLM (polish): แก้คำแต่ไม่ได้เพิ่มรายละเอียดของผู้ใช้ -> ใช้คำเดิม / เรา->คุณ -> ใช้คำเดิม /
   เขา -> เค้า ตามผู้ใช้ / ตัด "ครับ" ที่เติมเกิน / กล่องขอบคุณของร่างไม่หาย
2) ระบบกฎมั่นใจหัวข้อแต่ไม่มีคำตอบที่คล้ายพอ -> ใช้คำตอบที่อนุมัติแล้วของหัวข้อเดียวกัน (topic_pool) ไม่ข้ามหัวข้อ
3) ตัวช่วยเลือกหัวข้อ: สแลง "...จะตาย" สั้นๆ ไม่ถาม LLM / ข้อความสั้น + LLM ตอบ none = ไม่ลบหัวข้อของระบบกฎ
4) แก้บั๊กระบบกฎ: "ล้า" ใน "ไม่กล้า" ไม่ใช่ความเหนื่อย / ผู้ใช้เล่าเรื่องยาวแล้ว ไม่ถาม "เรื่องเพื่อนเป็นยังไงบ้าง"
"""
import contextlib
import io
import os

os.environ["RAG_MODE"] = "v39"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["CHAT_MODE"] = "v46"  # v47: ทดสอบเส้นทางเลือก/เกลาคำตอบแบบ v41 (โหมด v47 มี test_v47 แยก)
os.environ.pop("LLM_TOPIC", None)
os.environ.pop("LLM_COVERAGE", None)
os.environ.pop("LLM_POLISH", None)
os.environ.pop("LLM_POOL", None)

from . import ai, chatbot, rag_v39, select_adapt  # noqa: E402
from .encourage import find_feeling  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok = ok and bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


print("ด่านเก็บกวาดหลัง LLM (polish)")
P = select_adapt.polish
base = {"parts": ["เพื่อนเอาความลับไปบอกคนอื่น มันทั้งเจ็บและอึดอัดนะครับ", "อยากให้ความสัมพันธ์เป็นแบบไหน?"]}
u = "เพื่อนเอาความลับเราไปบอกคนอื่น เสียใจมาก"
out, notes = P(["เพื่อนเอาความลับไปบอกคนอื่นจน มันทั้งเจ็บและอึดอัดนะครับ", "อยากให้ความสัมพันธ์เป็นแบบไหนครับ?"], base, u)
check(f"แก้คำเล็กน้อยโดยไม่ได้เพิ่มคำของผู้ใช้ -> ใช้คำเดิม ({notes})", out == base["parts"])
out, notes = P(["เพื่อนเอาความลับของคุณไปบอกคนอื่น เสียใจมาก มันทั้งเจ็บและอึดอัดนะครับ", base["parts"][1]], base, u)
check(f"ผู้ใช้พูด 'เรา' แต่ LLM เปลี่ยนเป็น 'คุณ' -> ใช้คำเดิม ({notes})", out == base["parts"])
b2 = {"parts": ["เปลี่ยนไปมีคนใหม่แล้ว มันเจ็บนะครับ", "เรื่องนี้นานแค่ไหนแล้วครับ"]}
out, notes = P(["เขาเปลี่ยนไปมีคนใหม่แล้ว แต่ยังลืมไม่ได้ มันเจ็บนะครับ", b2["parts"][1]], b2, "เค้าเปลี่ยนไปมีคนใหม่แล้ว แต่ยังลืมไม่ได้")
check(f"ผู้ใช้พูด 'เค้า' -> คงคำว่า 'เค้า' ({out[0]})", out[0].startswith("เค้าเปลี่ยนไป") and "แต่ยังลืมไม่ได้" in out[0])
b3 = {"parts": ["พ่อตกงาน ที่บ้านขัดสน เรื่องเงินแบบนี้หนักใจจริงๆ", "ตอนนี้เป็นยังไงบ้าง"]}
out, notes = P(["พ่อตกงาน ที่บ้านขัดสนมาก ต้องประหยัดทุกอย่าง เรื่องเงินแบบนี้หนักใจจริงๆ ครับ", "ตอนนี้เป็นยังไงบ้าง"], b3,
               "พ่อตกงาน ที่บ้านเลยขัดสนมาก ต้องประหยัดทุกอย่าง")
check(f"เพิ่มรายละเอียดของผู้ใช้ได้ แต่ตัด 'ครับ' ที่เติมเกิน ({out[0][-20:]})", "ต้องประหยัดทุกอย่าง" in out[0] and not out[0].endswith("ครับ"))
out, notes = P(["สั้นลง", "ตอนนี้เป็นยังไงบ้าง"], b3, "อะไรก็ได้")
check("ทำให้สั้นกระชับขึ้น -> ไม่ถอยกลับ (ให้ด่านตรวจเดิมตัดสิน)", out[0] == "สั้นลง")
b4 = {"parts": ["เพื่อนพูดจาไม่ดีใส่ต่อหน้าคนอื่น อายมาก แล้วก็ไม่ขอโทษ มันทั้งเจ็บนะครับ", "เรื่องไหนที่ทำให้เจ็บที่สุดครับ?"]}
out, notes = P(["เพื่อนพูดจาไม่ดีใส่ต่อหน้าคนอื่น แล้วก็ไม่ขอโทษด้วย มันทั้งเจ็บนะครับ", b4["parts"][1]], b4,
               "เพื่อนพูดจาไม่ดีใส่ต่อหน้าคนอื่น อายมาก แล้วก็ไม่ขอโทษด้วย")
check(f"LLM ตัดความรู้สึกที่ผู้ใช้บอก ('อายมาก') ออกจากกล่องทวน -> ใช้คำเดิม ({notes})", out == b4["parts"])

b5 = {"parts": ["ที่โรงเรียนโดนเพื่อนแกล้งฉีดน้ำใส่ในห้องน้ำจนเปียกหมดเลย มันทั้งเจ็บและไม่ปลอดภัยครับ", "ตอนนี้อยู่ในที่ปลอดภัยไหมครับ"]}
out, notes = P(["ที่โรงเรียนห้องน้ำจนเปียกหมดเลย มันทั้งเจ็บและไม่ปลอดภัยครับ", "ครูไม่ช่วยไม่ได้แปลว่าคุณผิด", "ตอนนี้อยู่ในที่ปลอดภัยไหมครับ"], b5,
               "ที่โรงเรียนโดนเพื่อนแกล้งฉีดน้ำใส่ในห้องน้ำจนเปียกหมดเลย ครูก็ไม่ช่วย")
check(f"จำนวนกล่องเปลี่ยน + ทวนคำหาย ('ฉีดน้ำ') -> ใช้ตัวที่เลือกทั้งชุด ({notes})", out == b5["parts"])

print("ด่านตรวจ v41")
c2 = [{"parts": ["อกหักอ่ะ ร้องไห้ทั้งคืน มันเจ็บนะครับ", "เรื่องนี้เกิดขึ้นนานแค่ไหนแล้วครับ"]}]
got, why = select_adapt.validate_adapt({"choice": 0, "reply_parts": ["อกหักอ่ะ ร้องไห้ทั้งคืน มันเจ็บนะครับ / เรื่องนี้เกิดขึ้นนานแค่ไหนแล้วครับ"]},
                                       c2, "อกหักอ่ะ ร้องไห้ทั้งคืน", None)
check(f"LLM ต่อกล่องด้วย ' / ' -> แยกกลับเป็น 2 กล่อง ({got})", got == c2[0]["parts"])
c3 = [{"parts": ["ยังทำใจไม่ได้ คงเสียใจและรู้สึกโง่ที่เชื่อใจเค้ามากเลยนะครับ", "ตอนนี้ได้คุยกับเขาหรือยังครับ"]}]
got, why = select_adapt.validate_adapt({"choice": 0, "reply_parts": ["ยังทำใจไม่ได้ คงเสียใจและรู้สึกโง่ที่เชื่อ [ชื่อ] มากเลยนะครับ", c3[0]["parts"][1]]},
                                       c3, "ยังทำใจไม่ได้ รู้สึกโง่ที่เชื่อใจเค้า", None)
check(f"มีช่องแม่แบบ [ชื่อ] -> ไม่ผ่าน ({why})", got == [] and "[ชื่อ]" in why)

print("ทั้งระบบ (LLM ตัวปลอม)")
real = select_adapt.call_llm_json
os.environ["LLM_PROVIDER"] = "ollama"
try:
    seen = []

    def pick_second(prov, s, p, **k):
        seen.append(p)
        if "ตัวเลือกคำตอบ" not in p:
            return {"topic": "none"}
        return {"choice": 1, "reply_parts": None}  # ขอแค่ดูตัวเลือก (reply_parts ผิดรูป -> ใช้ร่างของระบบ)

    select_adapt.call_llm_json = pick_second
    hist = [{"sender": "user", "content": "เพื่อนสนิทเอาความลับเราไปบอกทั้งห้อง ตอนนี้ไม่กล้าไว้ใจใครแล้ว"}]
    draft = quiet(chatbot.build_reply, list(hist), "normal")
    level, why = select_adapt.confidence_why(draft, hist)
    pool = rag_v39.topic_pool(hist[0]["content"], draft.get("topic"), "vent", 4)
    check(f"topic_pool คืนเฉพาะหัวข้อเดียวกัน ({draft.get('topic')}: {[r['topic'] for r in pool]})",
          pool and all(r["topic"] == draft.get("topic") for r in pool))
    check("topic_pool ไม่มีหัวข้อ -> ไม่คืนอะไร", rag_v39.topic_pool("อะไรก็ได้", None) == [])
    check("topic_pool ข้อความใกล้วิกฤต -> ไม่คืนอะไร", rag_v39.topic_pool("ไม่อยากอยู่แล้ว อยากตาย", "loneliness") == [])

    def no_ref(*a, **k):
        rag_v39.last_info = {"layer": "tfidf", "ms": 0.0, "blocked": None}
        return []
    real_retrieve = select_adapt.rag_engine.retrieve
    select_adapt.rag_engine.retrieve = no_ref
    seen.clear()
    long_h = [{"sender": "user", "content": "นอนไม่หลับมาหลายคืนแล้ว ตื่นกลางดึกตลอด ตอนเช้าก็เพลียมาก"}]
    out = quiet(ai.reply_to_chat, list(long_h), "normal", None)
    topic_of = {d["id"]: d["topic"] for d in rag_v39.index().docs}
    refs = out.get("rag_refs", [])
    check(f"ระบบกฎมั่นใจ + ค้นไม่เจอ -> ใช้คำตอบหัวข้อเดียวกัน ({out.get('conf_reason')}, {refs})",
          "topic_pool" in (out.get("conf_reason") or "") and refs and all(topic_of.get(r) == out.get("topic") for r in refs))
    os.environ["LLM_POOL"] = "0"
    import importlib
    importlib.reload(select_adapt)
    select_adapt.rag_engine.retrieve = no_ref
    select_adapt.call_llm_json = pick_second
    out = quiet(ai.reply_to_chat, list(long_h), "normal", None)
    check(f"LLM_POOL=0 -> แบบ v40 (ใช้ร่างของระบบ ไม่เรียก LLM) ({out.get('conf_reason')})", (out.get("conf_reason") or "").endswith("no_refs"))
    os.environ.pop("LLM_POOL")
    importlib.reload(select_adapt)
    select_adapt.rag_engine.retrieve = real_retrieve

    def thanks_drop(prov, s, p, **k):
        if "ตัวเลือกคำตอบ" not in p:
            return {"topic": "none"}
        return {"choice": 0, "reply_parts": ["เรียนมาหนักมากสามเดือนละ แบกเรื่องนี้มาสักพักแล้ว คงเหนื่อยไม่น้อยเลยนะครับ",
                                             "ในเรื่องนี้ ส่วนไหนที่ยังค้างอยู่ในใจคุณมากที่สุดครับ"]}
    select_adapt.call_llm_json = thanks_drop
    d = {"parts": ["ขอบคุณที่ยอมเล่าให้ผมฟังนะครับ", "เรียนมาหนักมากสามเดือนละ แบกเรื่องนี้มาสักพักแล้ว คงเหนื่อยไม่น้อยเลยนะครับ",
                   "ในเรื่องนี้ ส่วนไหนที่ยังค้างอยู่ในใจคุณมากที่สุดครับ"], "topic": "burnout", "topic_source": "keyword", "confidence": 0.9,
         "intent": "vent", "layout": "story"}
    res = quiet(select_adapt.reply, [{"sender": "user", "content": "เรียนมาหนักมากสามเดือนละ เหนื่อยมากเลยจริงๆ"}], d, "normal",
                {}, {"reply_text": "", "reply_parts": d["parts"]}, "ollama")
    check(f"LLM ตัดกล่องขอบคุณของร่าง -> ใส่กลับ ({res.get('polish')})", res["reply_parts"][0] == d["parts"][0])

    print("ตัวช่วยเลือกหัวข้อ")
    calls = []

    def spy(prov, s, p, **k):
        calls.append(p)
        return {"topic": "health_body"}
    select_adapt.call_llm_json = spy
    clf = select_adapt.topic_classifier("ollama")
    got = quiet(clf, [{"sender": "user", "content": "ปวดขาจะตาย"}], ["health_body"], None)
    check(f"สแลงสั้นๆ 'ปวดขาจะตาย' -> ไม่ถาม LLM ({len(calls)} ครั้ง)", got is None and not calls)

    select_adapt.call_llm_json = lambda prov, s, p, **k: {"topic": "none"}
    clf = select_adapt.topic_classifier("ollama")
    info = quiet(chatbot.detect_topic_info, [{"sender": "user", "content": "เหนื่อยจังเลย"}], clf)
    rule = quiet(chatbot.detect_topic_info, [{"sender": "user", "content": "เหนื่อยจังเลย"}], None)
    check(f"ข้อความสั้น + LLM ตอบ none -> ใช้หัวข้อของระบบกฎ ({info['topic']} = {rule['topic']})", info["topic"] == rule["topic"])
    longer = "ช่วงนี้มันแบบ ไม่ไหวอะ เรื่องมันเยอะไปหมด ไม่รู้จะเริ่มตรงไหนเลยจริงๆ"
    info = quiet(chatbot.detect_topic_info, [{"sender": "user", "content": longer}], clf)
    check(f"ข้อความยาว + LLM ตอบ none -> ยังเชื่อ LLM แบบ v40 (หัวข้อ {info['topic']}, จาก {info['source']})",
          info["source"] in ("gemini", "none", "keyword-weak", "keyword+nlp", "keyword") and (info["source"] != "gemini" or info["topic"] is None))
finally:
    select_adapt.call_llm_json = real
    os.environ["LLM_PROVIDER"] = "none"

print("บั๊กระบบกฎที่แก้")
check("'ไม่กล้าไว้ใจใคร' ไม่ใช่ความเหนื่อย", find_feeling("ไม่กล้าไว้ใจใคร") is None)
check("'ดื่มเหล้า' / 'หน้าคล้ายพ่อ' / 'ล้างจาน' ไม่ใช่ความเหนื่อย",
      not any(find_feeling(t) for t in ("ดื่มเหล้า", "หน้าคล้ายพ่อ", "ล้างจาน")))
check("'รู้สึกล้า' / 'เหนื่อยล้า' ยังเป็นความเหนื่อย", find_feeling("รู้สึกล้า") == find_feeling("เหนื่อยล้ามาก") == "เหนื่อย")
h = [{"sender": "user", "content": "เพื่อนเอาความลับเราไปบอกคนอื่น เสียใจมาก"}]
r1 = quiet(chatbot.build_reply, list(h), "normal")
h += [{"sender": "ai", "content": p} for p in r1["parts"]] + [{"sender": "user", "content": "คือแบบเค้าเป็นเพื่อนสนิทสุดอะ แต่ตอนนี้ไม่กล้าไว้ใจใครแล้ว"}]
r2 = quiet(chatbot.build_reply, list(h), "normal")
check(f"เล่าเรื่องยาวแล้ว -> ไม่ตอบ 'เหนื่อยมาทั้งวัน' และไม่ถาม 'เรื่องเพื่อนเป็นยังไงบ้าง' ({' / '.join(r2['parts'])[:60]})",
      not any("เหนื่อยมาทั้งวัน" in p or "เรื่องเพื่อนเป็นยังไงบ้าง" in p for p in r2["parts"]))

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
