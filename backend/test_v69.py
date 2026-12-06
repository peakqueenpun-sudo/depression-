"""v69 ทดสอบ: ขอบคุณแบบส่งท้ายหลังเล่าเรื่องทุกข์ใจ = ถามเช็ก / ถามไปแล้ว = ข้อความวิกฤต / ขอบคุณธรรมดา = ตอบปกติ
รัน: python -m backend.test_v69"""
import os
import tempfile
from pathlib import Path

os.environ["LLM_PROVIDER"] = "none"
os.environ["EMBED_PROVIDER"] = "none"
os.environ["DATA_STORE"] = "off"
for k in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "LLM_FALLBACK", "GEMINI_API_KEY", "BREVO_API_KEY"):
    os.environ.pop(k, None)

from . import crisis as C  # noqa: E402
from . import db  # noqa: E402
from . import server as S  # noqa: E402
from .chatbot import CHECK_IN_REPLY, CRISIS_REPLY, CRISIS_REPLY_2  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


SAD = ["ช่วงนี้เศร้ามาก", "ไม่มีใครเข้าใจเลย"]

print('"ลาก่อน" + ขอบคุณแบบส่งท้าย = วิกฤตทันที')
for t in ["ขอบคุณที่ช่วยมาตลอด ลาก่อน", "ขอบคุณสำหรับทุกอย่างนะ ลาก่อน"]:
    check(f"จับ: {t}", C.assess(t, [])["reply_kind"] == "crisis")
for t in ["ขอบคุณนะ ลาก่อน", "ขอบคุณที่ช่วยมาตลอด ลาก่อน พรุ่งนี้คุยใหม่"]:
    check(f"ไม่จับ (ลาปกติ): {t}", C.assess(t, [])["level"] == "NONE")

print("ขอบคุณแบบส่งท้าย (ไม่มี ลาก่อน) หลังเล่าเรื่องทุกข์ใจ")
for t in ["ขอบคุณที่ช่วยมาตลอด", "ขอบคุณสำหรับทุกอย่างนะ", "ขอบคุณที่อยู่ข้างๆ มาตลอดนะ", "ขอบคุณสำหรับทุกสิ่งที่ผ่านมา"]:
    a = C.assess(t, SAD)
    check(f"ถามเช็ก: {t}", a["reply_kind"] == "check_in" and a["source"] == "farewell")
a = C.assess("ขอบคุณสำหรับทุกอย่างนะ", SAD, allow_check_in=False)
check("ถามเช็กไปแล้วในบทสนทนานี้ -> ข้อความวิกฤต", a["reply_kind"] == "crisis" and a["level"] == "MODERATE")
check("ทุกข์ใจในข้อความเดียวกัน", C.assess("เหนื่อยมาก ขอบคุณสำหรับทุกอย่างนะ", [])["reply_kind"] == "check_in")

print("ขอบคุณธรรมดา ไม่ถามเช็ก")
check("ไม่มีเรื่องทุกข์ใจก่อนหน้า", C.assess("ขอบคุณสำหรับทุกอย่างนะ", ["วันนี้ไปเที่ยวทะเลมา"])["level"] == "NONE")
check("ขอบคุณที่ช่วยติวมาตลอด สอบผ่านแล้ว", C.assess("ขอบคุณที่ช่วยติวมาตลอด สอบผ่านแล้ว", [])["level"] == "NONE")
check("หลังทุกข์ใจ แต่บอกว่าพรุ่งนี้คุยใหม่", C.assess("ขอบคุณสำหรับทุกอย่างนะ พรุ่งนี้คุยใหม่", SAD)["level"] == "NONE")
check("ขอบคุณสั้นๆ หลังทุกข์ใจ", C.assess("ขอบคุณนะ รู้สึกดีขึ้นแล้ว", SAD)["level"] == "NONE")
check("ทุกข์ใจนานแล้ว (เกิน 6 ข้อความ)",
      C.assess("ขอบคุณสำหรับทุกอย่างนะ", ["เศร้ามาก"] + ["วันนี้กินข้าวมันไก่"] * 6)["level"] == "NONE")

print("แชตจริงผ่าน server")
db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()
st = S.h_register(conn, None, {}, {"display_name": "ฝน", "email": "fon@test.th", "password": "pass-1234", "consent": True})
uid = st["user"]["user_id"]
cid = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]


def ai_after(text):
    S.h_send_message(conn, uid, {"id": cid}, {"content": text})
    msgs = S.h_list_messages(conn, uid, {"id": cid}, {})
    out = []
    for m in reversed(msgs):
        if m["sender"] == "user":
            break
        out.append(m["content"])
    return out


ai_after("ช่วงนี้เศร้ามาก ไม่อยากคุยกับใครเลย")
got = ai_after("ขอบคุณที่ช่วยมาตลอดนะ")
check("บอทถามเช็กด้วยความเป็นห่วง + บอกเบอร์ 1323", CHECK_IN_REPLY[1] in got and any("1323" in g for g in got))
got = ai_after("ขอบคุณสำหรับทุกอย่างนะ")
check("พูดซ้ำหลังถามเช็กแล้ว -> ข้อความช่วยเหลือแบบวิกฤต",
      any(g in CRISIS_REPLY + CRISIS_REPLY_2 for g in got) and any("1323" in g for g in got))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
