"""v74: กลับไปทำร้ายตัวเองอีก (relapse) / กลัวท้อง / ยืมเงินคนอื่นมา

รัน: python -m backend.test_v74
"""
import sys

from . import crisis as C
from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


PAST = ["เมื่อก่อนเคยกรีดแขน แต่หยุดมาได้ปีนึงแล้ว"]
for t in ["ช่วงนี้เริ่มคิดถึงมันอีก", "อยากกลับไปทำอีก", "ห้ามใจไม่ค่อยได้", "เมื่อวานเผลอกรีดไปอีก"]:
    r = C.assess(t, PAST, use_nlp=False)["reply_kind"]
    check(f"relapse -> crisis: {t}", r == "crisis", r)
for t, prev in [("ช่วงนี้เริ่มคิดถึงมันอีก", ["เลิกกับแฟนไปแล้ว"]), ("คิดถึงแม่อีกแล้ว", PAST)]:
    r = C.assess(t, prev, use_nlp=False)["reply_kind"]
    check(f"ไม่ใช่ relapse: {t}", r is None, r)
check("กลัวท้อง", bool(U.PREGNANCY_RE.search("ประจำเดือนไม่มา กลัวท้อง")))
check("ยืมเงินเพื่อนมา", bool(U.BORROWED_RE.search("ยืมเงินเพื่อนมาแล้วยังไม่มีคืน")))
check("อนุญาตเบอร์ 1663", "1663" in U.OK_HOTLINES and "0812345678" not in U.OK_HOTLINES)
out = U.no_orphan_choice_q(["ความกังวลเรื่องนี้เข้าใจได้เลยครับ", "คุณอยากลองวิธีไหนก่อนดีครับ"])
check("ถามวิธีไหนแต่ไม่มีวิธีให้เลือก -> ตัด", out == ["ความกังวลเรื่องนี้เข้าใจได้เลยครับ"], out)
out = U.no_orphan_choice_q(["ลองเก็บหลักฐาน หรือแจ้งตำรวจ", "คุณอยากลองวิธีไหนก่อนดีครับ"])
check("มีวิธีให้เลือก -> คงไว้", len(out) == 2, out)
H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731
out = U.pregnancy_line(["ไม่กล้าบอกใครเป็นเรื่องที่เข้าใจได้นะครับ", "ลองตรวจด้วยชุดตรวจจากร้านยา 1663 เพื่อปรึกษาครับ"],
                       H("ประจำเดือนไม่มา กลัวท้อง", "ยังไม่กล้าบอกใคร"))
check("กลัวท้อง -> ใช้ประโยค 1663 ที่ถูกต้อง", U.PREG_LINE in out and not any("ร้านยา 1663" in p for p in out), out)
out = U.pregnancy_line(["วันนี้เหนื่อยจังนะครับ"], H("เรียนเหนื่อย"))
check("ไม่เกี่ยวกับท้อง -> ไม่แตะ", out == ["วันนี้เหนื่อยจังนะครับ"], out)
check("เพื่อนยืมเงินไป ไม่ใช่ผู้ใช้ยืม", not U.BORROWED_RE.search("เพื่อนยืมเงินไปแล้วไม่คืน"))

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
