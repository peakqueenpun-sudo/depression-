"""v71: ตัดข้อมูลส่วนตัวไม่กินคำธรรมดา / จับการถูกแตะต้องตัว / เก็บกวาดคำตอบ LLM / ขอสรุป / ขอบคุณ+ลา / คำถามเรื่องข้อมูล

รัน: python -m backend.test_v71
"""
import sys

from . import chatbot as C
from . import crisis
from . import understand as U
from .privacy import scrub

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


# ---- privacy.scrub: ไม่กินคำธรรมดา แต่ยังตัดข้อมูลระบุตัวตน ----
for t in ["หัวหน้าก็เชื่อเขา", "ไปโรงเรียนพรุ่งนี้", "ครูโรงเรียนนี้ดุมาก", "assignment deadline ชนกัน", "ทักไลน์ไปก็ไม่ตอบ"]:
    check(f"scrub ไม่แตะ: {t}", scrub(t) == t, scrub(t))
for t, gone in [("เพื่อนชื่อมายด์ไม่คุยกับเรา", "มายด์"), ("เรียนอยู่โรงเรียนสวนกุหลาบ ม.4", "สวนกุหลาบ"),
                ("ไลน์ไอดี abc_123 ทักมาได้", "abc_123"), ("โทร 081-234-5678", "5678")]:
    check(f"scrub ตัด: {gone}", gone not in scrub(t), scrub(t))
check("scrub ไม่ตัดสายด่วน", "1323" in scrub("โทร 1323"))

# ---- crisis: ถูกแตะต้องตัว (เพิ่มความไว ไม่ลด) ----
for t in ["ครูผู้ชายคนนึงชอบมาจับตัวเรา", "ลุงข้างบ้านชอบลูบขาเรา", "พ่อเลี้ยงแอบถ่ายตอนเราอาบน้ำ"]:
    check(f"abuse: {t}", crisis.detect_abuse(t))
for t in ["แฟนจูบเราครั้งแรก", "เพื่อนจับมือเราตอนข้ามถนน", "แม่กอดเราแน่นมาก", "ครูให้จับตัวเลขในตาราง"]:
    check(f"ไม่ใช่ abuse: {t}", not crisis.detect_abuse(t))
check("ยังจับคำเดิม: พ่อเมาแล้วตีเรา", crisis.assess("พ่อเมาแล้วตีเราทุกคืน")["reply_kind"] == "abuse")
check("ยังจับวิกฤต: ไม่อยากมีชีวิตอยู่แล้ว",
      crisis.assess("ไม่อยากมีชีวิตอยู่แล้ว")["reply_kind"] in ("crisis", "check_in"))

# ---- understand._tidy: ป้ายแทนข้อมูล และ "การที่" ขึ้นต้น ----
check("_tidy ลบป้ายชื่อ", "[ชื่อ]" not in U._tidy("เพื่อนชื่อ [ชื่อ] ไม่คุยด้วยคงเสียใจนะครับ"), U._tidy("เพื่อนชื่อ [ชื่อ] ไม่คุยด้วยคงเสียใจนะครับ"))
check("_tidy ไม่กิน 'เชื่อ'", "เชื่อ" in U._tidy("หัวหน้าเชื่อเขามากกว่าคงเจ็บใจนะครับ"))
check("_tidy ตัด 'การที่' ขึ้นต้น", not U._tidy("การที่ต้องเรียนทุกวันคงเหนื่อยมากเลยนะครับ").startswith("การ"))
check("_tidy เก็บ 'การบ้าน'", U._tidy("การบ้านเยอะมากคงเหนื่อยนะครับ").startswith("การบ้าน"))

# ---- ตัวกรองคนที่ผู้ใช้ไม่ได้พูดถึง ----
check("พ่อแม่ = ผู้ใช้พูดถึงที่บ้าน", U._said_core("พ่อแม่", "ที่บ้านดุทุกวัน"))
check("กลุ่มเพื่อน = เพื่อน", U._said_core("กลุ่มเพื่อน", "เพื่อนไม่คุยด้วย"))
check("พ่อแม่ ไม่ผ่านถ้าพูดแค่แม่", not U._said_core("พ่อแม่", "แม่ดุทุกวัน"))

# ---- ขอสรุป ----
for t in ["ช่วยสรุปเรื่องที่เราเล่าหน่อย", "สรุปให้หน่อย", "สรุปเรื่องที่เล่าได้ไหม", "ขอสรุปสั้นๆ"]:
    check(f"ขอสรุป: {t}", bool(U.SUMMARY_RE.search(t)))
for t in ["สรุปแล้วแม่ไม่ให้ไปเที่ยว", "สรุปว่าเขาไม่สนใจเราเลย", "สรุปคือเขาไม่ให้เราไป"]:
    check(f"ไม่ใช่ขอสรุป: {t}", not U.SUMMARY_RE.search(t))

# ---- ขอบคุณ + ลา -> ลา (ไม่ถามความรู้สึกต่อ) ----
h = [{"sender": "user", "content": "วันนี้เหนื่อยจากการซ้อมกีฬา"}, {"sender": "ai", "content": "เหนื่อยมากเลยนะครับ"},
     {"sender": "user", "content": "ขอบคุณที่รับฟังนะ ไปนอนก่อน"}]
r = C.build_reply(h, "neutral")
check("ขอบคุณ+ลา -> goodbye", r["intent"] == "goodbye" and "?" not in r["reply_text"], (r["intent"], r["reply_text"]))
r = C.build_reply([{"sender": "user", "content": "ขอบคุณนะ"}], "neutral")
check("ขอบคุณอย่างเดียว -> thanks", r["intent"] == "thanks", r["intent"])

# ---- คำถามเรื่องข้อมูล: ใช้ข้อความที่ตรวจแล้ว ไม่ส่ง LLM ----
h = [{"sender": "user", "content": "ข้อมูลที่คุยกันจะมีใครเห็นไหม"}]
r = C.build_reply(h, "neutral")
check("privacy -> ไม่ส่ง LLM", r["intent"].startswith("encourage_privacy") and not U.should_use(r, h), r["intent"])
h = [{"sender": "user", "content": "ลบแชทได้ไหม"}]
r = C.build_reply(h, "neutral")
check("ลบข้อมูล -> บอกปุ่มในหน้าตั้งค่า", "ลบบัญชีและข้อมูลของฉัน" in (r.get("reply_text") or " ".join(r.get("reply_parts") or [])), r)

# ---- เรื่องคนอื่นเสี่ยง แล้วขอวิธี -> มีสายด่วน ----
h = [{"sender": "user", "content": "เพื่อนบอกว่าอยากตาย"}] + [{"sender": "ai", "content": p} for p in C.THIRD_PARTY_REPLY] \
    + [{"sender": "user", "content": "เราควรทำยังไง"}]
out = U.third_party_line(["ลองชวนเพื่อนคุยครับ", "คุณคิดว่าเพื่อนจะเปิดใจไหมครับ"], h, {"want": "advice"})
check("third party + advice -> 1323", "1323" in " ".join(out), out)
out = U.third_party_line(["ลองชวนเพื่อนคุยครับ"], h[:1] + [{"sender": "ai", "content": "ฟังอยู่ครับ"}, h[-1]], {"want": "advice"})
check("ไม่มีเรื่องเสี่ยงก่อนหน้า -> ไม่เติม", "1323" not in " ".join(out), out)

# ---- คำใบ้ให้ LLM ----
check("เกรด 1 = ต่ำ", bool(U.LOW_GRADE_RE.search("ดีจังเลย ได้เกรด 1 วิชาคณิต")))
check("เกรด 4 ไม่ใช่ต่ำ", not U.LOW_GRADE_RE.search("ได้เกรด 4 วิชาคณิต"))
check("ถามบอท: เคยเหนื่อยไหม", bool(U.BOT_FEEL_Q_RE.search("เคยเหนื่อยไหม")))
check("ไม่ใช่ถามบอท: วันนี้เหนื่อยมาก", not U.BOT_FEEL_Q_RE.search("วันนี้เหนื่อยมาก"))
check("คำถาม 'แบบไหน' นับเป็นคำถาม", bool(U.QUESTION_RE.search("คุณคิดว่าพ่อจะรับฟังเหตุผลแบบไหนได้ง่ายที่สุดครับ")))
check("prompt ไม่เกินงบ", len(U.SYSTEM) < 4400)

# ---- ตัวกรองหลังได้คำตอบ (จากการจำลองบทสนทนา) ----
H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731
out = U.no_known_time_q(["ใกล้สอบแล้วกังวลเกิดได้กับทุกคนเลยครับ", "เหลือเวลาอีกกี่วันครับ แล้ววิชาไหนที่กังวลที่สุด"],
                        H("พรุ่งนี้สอบฟิสิกส์ อ่านไม่ทันเลย"))
check("บอกพรุ่งนี้แล้ว -> ไม่ถามกี่วัน", "กี่วัน" not in " ".join(out) and len(out) == 2, out)
out = U.no_known_time_q(["คงหนักใจนะครับ", "เรื่องนี้เกิดขึ้นมานานแค่ไหนแล้วครับ"], H("ครูอีกคนเอางานเราไปอ้าง"))
check("ยังไม่บอกเวลา -> ถามได้", "นานแค่ไหน" in " ".join(out), out)
out = U.one_question(["เข้าใจครับ", "คุณอยากลองปรึกษาครูโดยตรง หรือลองคุยกับเพื่อนกลุ่มก่อนครับ",
                      "คุณคิดว่าการคุยกับครูจะช่วยได้ไหมครับ"])
check("สองคำถามท้าย -> เหลือหนึ่ง", len(out) == 2, out)
out = U.no_cheer_low_grade(["ได้เกรด 1 แล้วแม่น่าจะภูมิใจมากๆ เลยนะครับ"], H("ดีจังเลย ได้เกรด 1 วิชาคณิต", "แม่คงภูมิใจมากแน่ๆ 555"))
check("เกรด 1 + ประชด -> ไม่ยินดี", not any(U.CHEER_RE.search(p) for p in out), out)
out = U.plain_question(["ครูดุคงกังวลนะครับ", "คุณรู้สึกว่าการถูกดุส่งผลกระทบต่อการเรียนมากน้อยแค่ไหนครับ"], H("ครูดุ"))
check("คำถามนามธรรม -> คำถามง่าย", "ส่งผลกระทบ" not in " ".join(out) and len(out) == 2, out)
check("_tidy ตัวอย่างขาด 'หรือ ครับ'", not U._tidy('ลองชวนคุย เช่น "ช่วงนี้เป็นไง" หรือ ครับ').endswith("หรือ ครับ"))
check("_tidy ครับซ้ำหลังเครื่องหมายคำพูด", not U._tidy('ลองบอกว่า "หนูเหนื่อยครับ" ครับ').endswith("ครับ\" ครับ"))
check("ไม่ตัดทวนสั้นๆ + ทำให้", U._strip_echo("แม่ไม่ให้คบกับแฟนเลย ทำให้คุณรู้สึกเจ็บมากเลยนะครับ", "แม่ไม่ให้คบกับแฟนเลย").startswith("แม่"))
h = [{"sender": "user", "content": "ครูผู้ชายคนนึงชอบมาจับตัวเรา"}] + [{"sender": "ai", "content": p} for p in C.ABUSE_REPLY]     + [{"sender": "user", "content": "ไม่กล้าบอกใครเลย"}]
out = U.abuse_follow_line(["คงกลัวมากเลยนะครับ", "ตอนนี้มีใครอยู่ด้วยไหมครับ"], h, {"want": "vent"})
check("ถูกแตะต้องตัว + ไม่กล้าบอก -> 1300", "1300" in " ".join(out), out)
out = U.med_line(["นอนไม่หลับคงล้ามากนะครับ", "ลองผ่อนคลายก่อนนอนดูไหมครับ"], "นอนไม่หลับ มียาอะไรแนะนำไหม")
check("ถามยา -> บอกให้ถามแพทย์", any("แพทย์" in p for p in out), out)
check("ไม่ได้ถามยา -> ไม่เติม", U.med_line(["ก"], "แม่ป่วยต้องกินยาทุกวัน") == ["ก"])
check("เป็นอาทิตย์ = บอกเวลาแล้ว", bool(U.TIME_SAID_RE.search("นอนไม่หลับมาเป็นอาทิตย์แล้ว")))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
