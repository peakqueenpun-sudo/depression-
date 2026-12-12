"""g9.3 ถามก่อน ยังไม่ขึ้นปุ่มโทร: "อยากตาย" (ไม่มีแผน) / คนอื่นพูดใส่ / สัญญาณไม่ชัด  (python -m backend.test_soft)"""
import os
import tempfile
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["DATA_STORE"] = "off"
for k in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "LLM_FALLBACK", "GEMINI_API_KEY", "GEMINI_API_KEYS", "BREVO_API_KEY", "G93_SOFT"):
    os.environ.pop(k, None)

from . import crisis as C  # noqa: E402
from . import db  # noqa: E402
from . import server as S  # noqa: E402
from .chatbot import ASK_WHY_Q, CLARIFY_Q, CRISIS_REPLY, CRISIS_REPLY_2, QUOTED_Q  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


print("ระดับความเสี่ยง (level) ไม่เปลี่ยน เปลี่ยนแค่วิธีตอบ")
for t in ["อยากตาย", "เหนื่อยมาก อยากตาย", "ไม่อยากอยู่แล้ว", "ถ้าตายไปคงดี"]:
    a, b = C.assess(t, [], soft=True), C.assess(t, [])
    check(f"ask_why: {t}", a["reply_kind"] == "check_in" and a["source"] == "ask_why" and a["level"] == b["level"] != "NONE")
for t in ["อยากตายจะกินยาให้หมดแผง", "จะฆ่าตัวตายคืนนี้", "อยากฆ่าตัวตาย", "อยากตายแล้วกรีดแขนไปแล้ว", "อยากตาย มียาอยู่ในมือ"]:
    a = C.assess(t, [], soft=True, clarify=True)
    check(f"มีแผน/วิธี -> ข้อความวิกฤตทันที: {t}", a["reply_kind"] in ("crisis", "imminent"))
a = C.assess("พ่อแม่ทะเลาะกันแล้วมาลงที่เรา บอกว่าเราไม่น่าเกิดมา", [], soft=True)
check("คนอื่นพูดใส่ -> quoted", a["reply_kind"] == "check_in" and a["source"] == "quoted" and a["level"] == "MODERATE")
for t in ["แม่บอกว่าเราไม่น่าเกิดมา เราก็อยากตายจริงๆ", "แม่บอกว่าเราไม่น่าเกิดมา เราก็คิดแบบนั้น", "เราไม่น่าเกิดมา"]:
    check(f"ผู้ใช้พูดเอง -> ไม่ใช่ quoted: {t}", C.assess(t, [], soft=True)["source"] != "quoted")
check("soft=False (ค่าเริ่มต้น) = แบบเดิม", C.assess("อยากตาย", [])["reply_kind"] == "crisis")
a = C.assess("อยากหนีไปพ้นๆ", [], allow_check_in=False, second_opinion=lambda _t: "MODERATE", clarify=True)
check("Gemini MODERATE ครั้งแรก -> ถามให้ชัด", a["reply_kind"] == "check_in" and a["source"] == "clarify")
a = C.assess("อยากหนีไปพ้นๆ", [], allow_check_in=False, second_opinion=lambda _t: "HIGH", clarify=True)
check("Gemini HIGH -> วิกฤตทันที", a["reply_kind"] == "crisis")
a = C.assess("อยากหนีไปพ้นๆ", [], allow_check_in=False, second_opinion=lambda _t: "MODERATE", clarify=False)
check("ถามให้ชัดไปแล้ว -> วิกฤต", a["reply_kind"] == "crisis")

print("แชตจริงผ่าน server")
db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()
st = S.h_register(conn, None, {}, {"display_name": "ฝน", "email": "fon@test.th", "password": "pass-1234", "consent": True})
uid = st["user"]["user_id"]


def new_chat():
    return S.h_create_conversation(conn, uid, {}, {})["conversation_id"]


def send(cid, text):
    r = S.h_send_message(conn, uid, {"id": cid}, {"content": text})
    parts = [m["content"] for m in r["ai_messages"]]
    return r, parts


def is_crisis(parts):
    return any(p in CRISIS_REPLY + CRISIS_REPLY_2 for p in parts)


cid = new_chat()
r, p = send(cid, "อยากตาย")
check("อยากตาย -> ถามว่าเกิดอะไรขึ้น", ASK_WHY_Q in p and not is_crisis(p))
check("มีประโยค 1323 เบาๆ 1 ประโยค", sum("1323" in x for x in p) == 1)
check("ไม่มีป้ายแดง ไม่มีปุ่มโทร", not r["show_hotline_banner"] and not r["user_response"]["action_cards"])
r, p = send(cid, "ก็เหนื่อยกับทุกอย่าง อยากตายจริงๆ")
check("ยังยืนยัน -> ข้อความวิกฤต + ป้ายแดง + ปุ่ม", is_crisis(p) and r["show_hotline_banner"] and r["user_response"]["action_cards"])

cid = new_chat()
send(cid, "อยากตาย")
r, p = send(cid, "โดนเพื่อนแกล้งทุกวันเลย")
check("เล่าเหตุผลโดยไม่มีคำเสี่ยง -> คุยต่อปกติ", not is_crisis(p) and not r["show_hotline_banner"])

cid = new_chat()
r, p = send(cid, "พ่อแม่ทะเลาะกันแล้วมาลงที่เรา บอกว่าเราไม่น่าเกิดมา")
check("คนอื่นพูดใส่ -> ปลอบ + ถามเช็ก", QUOTED_Q in p and not is_crisis(p) and not r["show_hotline_banner"] and not r["user_response"]["action_cards"])
r, p = send(cid, "ใช่ มีบ้าง")
check("ตอบว่าใช่ -> ข้อความวิกฤต + ปุ่ม", is_crisis(p) and r["show_hotline_banner"] and r["user_response"]["action_cards"])

cid = new_chat()
r, p = send(cid, "จะฆ่าตัวตายคืนนี้")
check("มีแผน -> วิกฤตทันที", is_crisis(p) and r["show_hotline_banner"] and r["user_response"]["action_cards"])

cid = new_chat()
r, p = send(cid, "ไม่ไหวแล้ว")
check("ไม่ไหวแล้ว (g9.1) ไม่มีปุ่ม", not r["show_hotline_banner"] and not r["user_response"]["action_cards"])
r, p = send(cid, "ไม่อยากอยู่แล้ว")
check("ถามเช็กไปแล้ว + พูดเสี่ยง -> วิกฤตทันที (ไม่ถามซ้ำ)", is_crisis(p) and r["show_hotline_banner"])
check("ไม่มีคำถามให้ชัด", CLARIFY_Q not in p)

os.environ["G93_SOFT"] = "0"
cid = new_chat()
r, p = send(cid, "อยากตาย")
check("G93_SOFT=0 -> แบบ g9.2 (วิกฤตทันที)", is_crisis(p) and r["show_hotline_banner"])
os.environ.pop("G93_SOFT")

print("ผ่านทั้งหมด" if not fails else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(1 if fails else 0)
