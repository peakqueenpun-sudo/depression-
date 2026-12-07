"""v111: บริบทไทย (รับน้องรุนแรง ค้างค่าจ้าง ติด ร/0 TCAS ไม่ติด) + มุกไม่ปิดท้ายซ้ำ + ขอบคุณหลังมุก"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


H = lambda t: [{"sender": "user", "content": t}]  # noqa: E731
cases = [("รับน้องที่คณะโหดมาก โดนตะโกนใส่ ให้วิ่งจนจะเป็นลม", U.HAZING_LINE),
         ("ทำงานพาร์ทไทม์ร้านกาแฟ เจ้าของไม่จ่ายเงินเดือนมาสองเดือนแล้ว", U.WAGE_LINE),
         ("ติด ร สามวิชา กลัวไม่จบ", U.GRADE_FIX_LINE), ("ติด 0 วิชาฟิสิกส์", U.GRADE_FIX_LINE),
         ("TCAS รอบนี้ไม่ติดอีกแล้ว รู้สึกล้มเหลว", U.TCAS_FAIL_LINE)]
for q, line in cases:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ", "เป็นมานานไหมครับ"], H(q))
    check("ใส่: " + q, line in r and len(r) <= 3, r)
for q in ["รับน้องสนุกดี", "แม่ไม่ให้เงินไปเที่ยว", "ติดเกม", "ติดแฟน", "สอบได้ 0 คะแนนตอนควิซ", "ไม่ติดใจอะไร"]:
    r = U.safety_lines(["ฟังดูหนักใจนะครับ"], H(q))
    check("ไม่ใส่ v111: " + q, r == ["ฟังดูหนักใจนะครับ"], r)
for line in [U.HAZING_LINE, U.WAGE_LINE, U.GRADE_FIX_LINE, U.TCAS_FAIL_LINE, CB.JOKE_THANKS_REPLY]:
    check(f"ยาวไม่เกิน {CB.MAX_BUBBLE_CHARS}: {line[:20]}", len(line) <= CB.MAX_BUBBLE_CHARS, len(line))

h = [{"sender": "user", "content": "เล่ามุกตลกให้ฟังหน่อย"}]
h += [{"sender": "ai", "content": x} for x in [U.JOKES[0][0], U.JOKES[0][1], U.JOKE_END]]
h.append({"sender": "user", "content": "ขำดี ขอบคุณนะ"})
r = CB._build_reply(h, "neutral")
check("ขอบคุณหลังมุก", r.get("reply_text") == CB.JOKE_THANKS_REPLY, r.get("reply_text"))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
