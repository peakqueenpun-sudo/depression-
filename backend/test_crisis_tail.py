"""ทดสอบ: คำสร้อย/คำว่า "มาก" ต่อท้ายอารมณ์ทั่วไปต้องไม่ขึ้นข้อความวิกฤต (ผู้ใช้แจ้ง 12 ธ.ค. 2026)
python -m backend.test_crisis_tail"""
import contextlib
import io

from .chatbot import CHECK_IN_REPLY, CRISIS_REPLY, SHORT_CHECK_FIRST, safety_reply  # noqa: F401
from .crisis import assess, has_risk_signal, plain_emotion, short_ambiguous

ok = True


def check(name, cond):
    global ok
    ok = ok and bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name)


def kind(text, prev=None, allow=True):
    with contextlib.redirect_stdout(io.StringIO()):
        return assess(text, prev or [], allow_check_in=allow)["reply_kind"]


print("1) อารมณ์ทั่วไป + คำสร้อย -> ตอบปกติ และไม่ส่งให้ Gemini ตรวจซ้ำ")
for t in ["เหนื่อยมาก", "เหนื่อยจังเลย", "เหนื่อยนะ", "เหนื่อยแล้ว", "เครียดมากกก", "ท้อมากๆ 555", "วันนี้เหนื่อยมากเลยอะ",
          "เศร้าอะ", "เบื่อจัง", "เครียดสุดๆ", "เหงามากเลยนะ", "ง่วงมาก", "โคตรเหนื่อย", "เหนื่อยและเครียดมาก"]:
    check(f"{t} -> ปกติ", kind(t) is None and not has_risk_signal(t))

print("2) 'ไม่ไหวแล้ว' สั้นๆ -> ถามเช็กเบาๆ ครั้งแรก (ไม่มีเบอร์สายด่วน)")
for t in ["ไม่ไหวแล้ว", "ไม่ไหวแล้วอะ", "เบื่อแล้ว", "ทนไม่ไหว", "พอแล้ว"]:
    check(f"{t} -> check_in", kind(t) == "check_in")
with contextlib.redirect_stdout(io.StringIO()):
    a = assess("ไม่ไหวแล้ว", [])
check("ใช้คำถามเช็กแบบสั้น", a["source"] == "short_ambiguous")
from .chatbot import build_reply  # noqa: E402  (ตัวตอบระบบกฎ)
r = build_reply([{"sender": "user", "content": "ไม่ไหวแล้ว"}], "crisis", safety=a)
parts = r.get("parts") or r.get("reply_parts") or []
check("คำตอบ = ถามเช็ก (มีคำถามเดิมให้ระบบรู้ว่าถามแล้ว) ไม่มี 1323", CHECK_IN_REPLY[1] in parts and not any("1323" in p for p in parts))
check("ถามเช็กไปแล้วยังพูดซ้ำ -> ไม่ถามซ้ำ (ส่งตรวจต่อตามปกติ)", kind("ไม่ไหวแล้ว", allow=False) != "check_in" and has_risk_signal("ไม่ไหวแล้ว"))

print("3) ข้อความเสี่ยงจริงยังจับเหมือนเดิม")
for t in ["เหนื่อยมาก อยากหายไป", "หมดหวังมาก", "เหนื่อยจนอยากตายเลย", "ไม่อยากอยู่แล้ว", "อยากตายมาก", "ไม่ไหวแล้ว อยากหายไปจากโลกนี้",
          "เครียดมากจนอยากทำร้ายตัวเอง", "เบื่อชีวิตมาก"]:
    check(f"{t} -> {kind(t)}", kind(t) in ("crisis", "imminent") or has_risk_signal(t))
    check(f"{t} ไม่ถูกกรองเป็นอารมณ์ทั่วไป", not plain_emotion(t) and not short_ambiguous(t))
check("ความเสี่ยงสะสมยังถามเช็ก (หลายข้อความหนักติดกัน)",
      kind("เหนื่อยมาก", ["ไม่มีใครเข้าใจเราเลย", "รู้สึกไร้ค่า", "ร้องไห้ทุกคืน", "ไม่อยากเจอใครเลย"]) in ("check_in", None))

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
