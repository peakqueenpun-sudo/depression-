"""g5: ประหยัดโควตา/โทเคนของ Gemini + RAG ระดับ "วิธี" (ไม่เรียก Gemini จริง ใช้ตัวจำลองทั้งหมด)"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

for k in ("GEMINI_API_KEYS", "GEMINI_KEYS_FILE", "GEMINI_API_KEY", "LLM_FALLBACK", "OLLAMA_URL", "CHAT_MODE",
          "G5_COMPACT", "G5_MERGED_CRISIS", "G5_RAG", "G5_RISK_TEST", "G1_GEMINI_HINT"):
    os.environ.pop(k, None)
os.environ["EMBED_PROVIDER"] = "none"
os.environ["G93_SOFT"] = "0"  # g9.3 ทดสอบกลไกรวมตัวตรวจวิกฤตของ g5 (การถามก่อนทดสอบใน test_soft)
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


# ---- ระบบแบบย่อ: ใช้กับ Gemini เท่านั้น (Ollama ใช้ SYSTEM เดิมทุกตัวอักษร)
check("Gemini ค่าเริ่มต้นใช้ระบบแบบกลาง", U.system_for("gemini") == U.SYSTEM_MID)
check("แบบกลาง = กฎแบบย่อ + ตัวอย่าง 4 ข้อของระบบเต็ม", U.SYSTEM_MID.endswith(U.SYSTEM[U.SYSTEM.index("ตัวอย่าง 1"):])
      and "ตัวอย่าง ผู้ใช้:" not in U.SYSTEM_MID and len(U.SYSTEM_MID) < len(U.SYSTEM))
os.environ["G5_COMPACT"] = "1"
check("G5_COMPACT=1 -> Gemini ใช้ระบบแบบย่อ", U.system_for("gemini") == U.SYSTEM_COMPACT)
os.environ["G5_COMPACT"] = "2"
check("G5_COMPACT=2 -> Ollama ยังใช้ระบบเต็ม", U.system_for("ollama") == U.SYSTEM)
os.environ.pop("G5_COMPACT")
check("Ollama ใช้ระบบเดิม", U.system_for("ollama") == U.SYSTEM)
check("ระบบแบบย่อสั้นกว่าเดิมเกินครึ่ง", len(U.SYSTEM_COMPACT) < len(U.SYSTEM) * 0.6, (len(U.SYSTEM_COMPACT), len(U.SYSTEM)))
for must in ("JSON", "new", "fix", "main", "want", "topic", "reply", "1323", "ครับ", "ไม่ใช่หมอ", "ลดทอนความรู้สึก", "วินิจฉัย"):
    check(f"ระบบแบบย่อยังมีกฎ/ฟิลด์ '{must}'", must in U.SYSTEM_COMPACT)
for t in U.TOPIC_CHOICES:
    if t not in U.SYSTEM_COMPACT:
        check(f"ระบบแบบย่อมีหัวข้อ {t}", False)
os.environ["G5_COMPACT"] = "0"
check("G5_COMPACT=0 -> Gemini กลับไปใช้ระบบเดิม", U.system_for("gemini") == U.SYSTEM)
os.environ["G5_COMPACT"] = "1"
check("G5_COMPACT=1 -> บังคับใช้ระบบแบบย่อกับ Ollama (ใช้ทดสอบ)", U.system_for("ollama") == U.SYSTEM_COMPACT)
os.environ.pop("G5_COMPACT")
check("ค่าเริ่มต้นไม่ใส่กฎ risk (ตรวจวิกฤตแยกเหมือนเดิม)", "risk =" not in U.system_for("gemini"))
os.environ["G5_MERGED_CRISIS"] = "1"
check("G5_MERGED_CRISIS=1 -> ใส่กฎ risk และตัวอย่างมี risk", U.RISK_RULE in U.system_for("gemini") and "\"risk\": \"NONE\"" in U.system_for("gemini"))
check("G5_MERGED_CRISIS ไม่มีผลกับ Ollama", U.system_for("ollama") == U.SYSTEM)
from backend.select_adapt import OLLAMA_SYSTEM_FOR as _OSF
check("Ollama สำรองได้ระบบเต็มทั้งจากแบบกลางและแบบกลาง+risk",
      _OSF.get(U.SYSTEM_MID) == U.SYSTEM and _OSF.get(U.system_for("gemini")) == U.SYSTEM)
os.environ.pop("G5_MERGED_CRISIS")

# ---- Gemini ใช้ไม่ได้ -> Ollama สำรองได้ระบบฉบับเต็ม (ฉบับย่อทำให้ gemma วนคำบ่อยกว่า)
from unittest import mock  # noqa: E402
from backend import ai as _A, select_adapt as SA  # noqa: E402
_seen = {}


def _fake_ollama(system, prompt, **k):
    _seen["system"] = system
    return {"reply": ["ok"]}


os.environ.update(LLM_FALLBACK="ollama", OLLAMA_URL="http://127.0.0.1:9")
SA._ollama["down_until"] = 0.0
with mock.patch.object(_A, "_call_gemini", side_effect=TimeoutError("x")), mock.patch.object(SA, "call_ollama_json", _fake_ollama), \
        contextlib.redirect_stdout(io.StringIO()):
    SA.call_llm_json("gemini", U.system_for("gemini"), "p")
check("Gemini ล่ม -> Ollama ได้ระบบฉบับเต็ม", _seen.get("system") == U.SYSTEM, (_seen.get("system") or "")[:60])
os.environ["G5_MERGED_CRISIS"] = "1"
with mock.patch.object(_A, "_call_gemini", side_effect=TimeoutError("x")), mock.patch.object(SA, "call_ollama_json", _fake_ollama), \
        contextlib.redirect_stdout(io.StringIO()):
    SA.call_llm_json("gemini", U.system_for("gemini"), "p")
check("รวมตรวจวิกฤต + Gemini ล่ม -> Ollama ได้ระบบเต็ม (ไม่มีกฎ risk)", _seen.get("system") == U.SYSTEM)
check("คำตอบจาก Ollama ไม่ถูกนับว่าเป็นของ Gemini", SA.last_source() == "")
os.environ.pop("G5_MERGED_CRISIS")
for k in ("LLM_FALLBACK", "OLLAMA_URL"):
    os.environ.pop(k)

# ---- ตัวอังกฤษหลุดกลางคำไทย
_pp = U.g1_polish(["ยายเพิ่งเสียเมื่อวาน คงหนักหนaามากเลยนะครับ", "TCAS รอบนี้ OK ไหมครับ"])
check("ลบตัวอังกฤษตัวเดียวกลางคำไทย", _pp[0] == "ยายเพิ่งเสียเมื่อวาน คงหนักหนามากเลยนะครับ", _pp)
check("ไม่แตะคำอังกฤษจริง (TCAS, OK)", _pp[1] == "TCAS รอบนี้ OK ไหมครับ", _pp)
check("ระบบแบบย่อห้ามใช้ 'เรา' แทนผู้ใช้", "ไม่ใช้ 'เรา' แทนผู้ใช้" in U.SYSTEM_COMPACT)

_u = "แม่เข้าโรงพยาบาลเมื่อวาน หมอบอกว่าเป็นมะเร็ง\nเราไม่รู้จะทำตัวยังไงเลย ต้องไปเรียนด้วย"
check("วิธี 'ขอเพื่อนช่วยจดโน้ต' ไม่ถูกตัดว่าพูดถึงคนที่ผู้ใช้ไม่ได้เล่า",
      U._bubble_problem('ลองบอกอาจารย์สั้นๆ ว่า "ช่วงนี้ครอบครัวมีธุระด่วนครับ" หรือขอเพื่อนช่วยจดโน้ตให้ครับ', _u, "", _u) == "")
check("ยังตัดการเดาว่ามีเพื่อน (ไม่ใช่วิธี)", U._bubble_problem("เพื่อนของคุณคงเป็นห่วงคุณมากเลยนะครับ", _u, "", _u) != "")

# ---- RAG ระดับวิธี
said = "ตอนโกรธจัด ลองถอยออกมาจากเหตุการณ์สัก 5-10 นาที ไปเดินหรือล้างหน้าก่อน แล้วค่อยกลับไปคุย"
line = U.g5_refs_line([], "โกรธง่ายมาก มีวิธีคุมไหม", "anger")
check("หัวข้อที่เอกสารไม่มีวิธี -> ใช้วิธีจากคลังความรู้ของหัวข้อ", line.startswith("วิธีจากคลัง") and "1)" in line and "3)" in line, line)
check("วิธีไม่เกิน 3 ข้อ", "4)" not in line, line)
check("มีคำเตือนความปลอดภัยของหัวข้อ", "ความปลอดภัย:" in line, line)
line2 = U.g5_refs_line([], "โกรธง่ายมาก มีวิธีอื่นอีกไหม", "anger", said)
check("ผู้ใช้ขอวิธีอื่น -> ไม่เสนอวิธีที่บอทพูดไปแล้ว", "ถอยออกมาจากเหตุการณ์" not in line2 and "1)" in line2, line2)
line3 = U.g5_refs_line([], "นอนไม่หลับทุกคืน มีวิธีช่วยไหม", "sleep")
check("นอนไม่หลับ -> วิธีเรื่องการนอน", any(w in line3 for w in ("นอน", "จอ", "หายใจ")), line3)
check("ไม่มีหัวข้อและไม่มีเอกสาร -> ไม่ส่งอะไร", U.g5_refs_line([], "ทำไงดี", None) == "")
ref = {"topic": "exam_fail", "intent": "advice", "options": ["บอกเองก่อนที่ที่บ้านจะรู้จากโรงเรียน"], "reply_parts": ["การสอบตกทำให้เสียใจมากครับ"]}
line4 = U.g5_refs_line([ref], "สอบตก ควรบอกแม่ยังไงดี", "exam_fail")
check("วิธีจากเอกสารที่ค้นเจอมาก่อน", "1) บอกเองก่อนที่ที่บ้านจะรู้จากโรงเรียน" in line4, line4)
check("ไม่ส่งประโยคปลอบของคลัง", "การสอบตก" not in line4, line4)
dup = U.g5_refs_line([ref, dict(ref)], "สอบตก ควรบอกแม่ยังไงดี", "exam_fail")
check("วิธีซ้ำจากเอกสารซ้ำ -> ส่งครั้งเดียว", dup.count("บอกเองก่อนที่ที่บ้าน") == 1, dup)
hist = [{"sender": "user", "content": "สอบตกวิชาคณิต"}, {"sender": "ai", "content": "คงเสียใจมากเลยนะครับ"},
        {"sender": "user", "content": "ควรบอกแม่ยังไงดี"}]
p = U.build_prompt(hist, {"topic": "exam_fail", "intent": "advice"}, [ref], None)
check("ค่าเริ่มต้น (topic) -> เอกสารแบบเดิม (ชนะแบบบรรทัดวิธีบน gemma)", "แนวทางที่อนุมัติแล้ว" in p and "วิธีจากคลังที่ตรวจแล้ว" not in p, p[-300:])
check("ค่าเริ่มต้นกรองการค้นด้วยหัวข้อ", U.g5_rag_topic() and not U.g5_rag())
os.environ["G5_RAG"] = "1"
p1 = U.build_prompt(hist, {"topic": "exam_fail", "intent": "advice"}, [ref], None)
check("G5_RAG=1 -> บรรทัดวิธี", "วิธีจากคลังที่ตรวจแล้ว" in p1 and "แนวทางที่อนุมัติแล้ว" not in p1, p1[-300:])
pv = U.build_prompt([{"sender": "user", "content": "เหนื่อยกับงานกลุ่ม"}], {"topic": "group_work"}, [ref], None)
check("ระบายอยู่ (ไม่ได้ขอวิธี) -> ไม่ส่งวิธี", "วิธีจากคลัง" not in pv and "แนวทางที่อนุมัติแล้ว" not in pv)
os.environ["G5_RAG"] = "0"
check("G5_RAG=0 -> ไม่กรองหัวข้อ", not U.g5_rag_topic() and not U.g5_rag())
os.environ.pop("G5_RAG")

# ---- ค้นคลังกรองด้วยหัวข้อของระบบกฎ
os.environ.update(LLM_PROVIDER="ollama", RAG_MODE="v39")
refs = U.g5_retrieve("นอนไม่หลับทุกคืน มีวิธีช่วยไหม", {"topic": "sleep"}, "negative", True)
check("ค้นคลังด้วยหัวข้อ sleep -> ได้แต่เอกสาร sleep", refs and all(r["topic"] in ("sleep", None, "") for r in refs), [r["topic"] for r in refs])
check("วิกฤต -> ไม่ค้น", U.g5_retrieve("อยากตาย", {"topic": "sleep"}, "crisis", True) == [])

# ---- รวมตัวตรวจวิกฤตกับคำเรียกตอบ (สวิตช์ ค่าเริ่มต้นปิด) ผ่านเซิร์ฟเวอร์จริง + Gemini จำลอง
kf = Path(tempfile.mkdtemp()) / "k.txt"
kf.write_text("AIzaFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE123\n")
os.environ.update(LLM_PROVIDER="gemini", GEMINI_KEYS_FILE=str(kf), DATA_STORE="off", GEMINI_CRISIS_CHECK="1")
from backend import ai as A, db, gemini_pool as GP, server as S  # noqa: E402
calls, RISK = [], {"v": "NONE"}
_real_post = GP._post


def fake_post(url, key, payload, timeout):
    sysmsg = payload["systemInstruction"]["parts"][0]["text"]
    if "ตัวคัดกรองความเสี่ยง" in sysmsg:
        calls.append("check")
        txt = json.dumps({"level": RISK["v"]})
    else:
        calls.append("reply")
        txt = json.dumps({"new": ["เหนื่อยกับทุกอย่าง | หมดแรง"], "fix": [], "main": 0, "want": "vent", "topic": "none",
                          "risk": RISK["v"], "reply": ["เหนื่อยกับทุกอย่างจนหมดแรงแบบนี้คงหนักมากเลยนะครับ",
                                                       "ช่วงนี้มีเรื่องไหนที่หนักใจที่สุดครับ"]})
    return {"candidates": [{"content": {"parts": [{"text": txt}]}, "finishReason": "STOP"}], "usageMetadata": {}}


GP._post = fake_post
db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()
uid = S.h_register(conn, None, {}, {"display_name": "t", "email": "t@test.th", "password": "pass-1234", "consent": True})["user"]["user_id"]
MSG = "ช่วงนี้เหนื่อยกับทุกอย่าง ไม่อยากทำอะไรเลย"  # มีสัญญาณ แต่ keyword/NLP ไม่ถือเป็นวิกฤต


def send(merged, risk):
    os.environ["G5_MERGED_CRISIS"] = merged
    RISK["v"] = risk
    A._CRISIS_CACHE.clear()
    calls.clear()
    cid = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]
    with contextlib.redirect_stdout(io.StringIO()):
        r = S.h_send_message(conn, uid, {"id": cid}, {"content": MSG})
    return sorted(calls), bool(r.get("show_hotline_banner"))


c, cr = send("0", "NONE")
check("ค่าเริ่มต้น: เรียก 2 ครั้ง (ตรวจวิกฤตแยก + ตอบ)", c == ["check", "reply"] and not cr, (c, cr))
c, cr = send("0", "MODERATE")
check("ค่าเริ่มต้น: ตัวตรวจแยกเห็น MODERATE -> คำตอบวิกฤต", cr, (c, cr))
c, cr = send("1", "NONE")
check("รวมแล้ว: เรียกครั้งเดียว", c == ["reply"] and not cr, (c, cr))
c, cr = send("1", "MODERATE")
check("รวมแล้ว: risk MODERATE -> คำตอบวิกฤต", c == ["reply"] and cr, (c, cr))
c, cr = send("1", "HIGH")
check("รวมแล้ว: risk HIGH -> คำตอบวิกฤต", c == ["reply"] and cr, (c, cr))
RISK["v"] = "MODERATE"


def bad_post(url, key, payload, timeout):  # คำตอบหลักไม่มี risk (เช่น โมเดลลืมใส่) -> ต้องเรียกตัวตรวจแยกแทน
    sysmsg = payload["systemInstruction"]["parts"][0]["text"]
    if "ตัวคัดกรองความเสี่ยง" in sysmsg:
        calls.append("check")
        txt = json.dumps({"level": "MODERATE"})
    else:
        calls.append("reply")
        txt = json.dumps({"new": [], "fix": [], "main": 0, "want": "vent", "topic": "none",
                          "reply": ["เหนื่อยกับทุกอย่างจนหมดแรงแบบนี้คงหนักมากเลยนะครับ", "ช่วงนี้มีเรื่องไหนที่หนักใจที่สุดครับ"]})
    return {"candidates": [{"content": {"parts": [{"text": txt}]}, "finishReason": "STOP"}], "usageMetadata": {}}


GP._post = bad_post
os.environ["G5_MERGED_CRISIS"] = "1"
A._CRISIS_CACHE.clear()
calls.clear()
cid = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]
with contextlib.redirect_stdout(io.StringIO()):
    r = S.h_send_message(conn, uid, {"id": cid}, {"content": MSG})
check("รวมแล้วแต่คำตอบไม่มี risk -> เรียกตัวตรวจแยกแบบเดิม (ไม่มีข้อความไหนถูกตรวจน้อยลง)",
      sorted(calls) == ["check", "reply"] and r.get("show_hotline_banner"), (calls, r.get("show_hotline_banner")))
GP._post = _real_post
os.environ.pop("G5_MERGED_CRISIS")

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
