"""v76: เหล้า/อดอาหารของคนอื่น (พ่อ/เพื่อน) ไม่ใช่ของผู้ใช้ / คำถาม "วิธีไหนก่อน" ที่มีวิธีเดียว

รัน: python -m backend.test_v76
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


for t, who in [("พ่อกินเหล้าทุกคืน", "พ่อ"), ("แม่เราชอบดื่มเบียร์", "แม่")]:
    got = U.other_person(t, U.SUBSTANCE_RE)
    check(f"เหล้าของคนอื่น: {t}", got == who, got)
for t in ["ช่วงนี้กินเหล้าทุกคืนเพื่อให้หลับ", "เราดื่มเหล้ากับเพื่อน"]:
    got = U.other_person(t, U.SUBSTANCE_RE)
    check(f"เหล้าของผู้ใช้เอง: {t}", got == "", got)
got = U.other_person("เพื่อนสนิทกินวันละมื้อเพราะอยากผอม", U.EAT_RISK_RE)
check("เพื่อนอดอาหาร", got == "เพื่อนสนิท", got)
check("ผู้ใช้อดอาหารเอง", U.other_person("อยากผอม เลยกินวันละมื้อ", U.EAT_RISK_RE) == "")

H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731
out = U.no_cheer_eat_risk(["เพื่อนลดได้ 5 โล ก็ถือว่าทำได้ดีนะครับ"], H("เพื่อนสนิทกินวันละมื้อเพราะอยากผอม"))
check("เพื่อนอดอาหาร -> ไม่ใช้ประโยค ห่วงสุขภาพคุณ", not any("ห่วงสุขภาพคุณ" in p for p in out), out)
p = U.build_prompt(H("พ่อกินเหล้าทุกคืน"), {"parts": []}, [])
check("คำใบ้: พ่อดื่ม ไม่ใช่ผู้ใช้", "พ่อของผู้ใช้ (ไม่ใช่ตัวผู้ใช้)" in p and "ผู้ใช้ใช้เหล้า" not in p)

out = U.no_orphan_choice_q(["ลองหายใจเข้าช้าๆ นับ 1-4 แล้วผ่อนออกนับ 1-6 ครับ", "คุณอยากลองวิธีไหนก่อนดีครับ"])
check("วิธีเดียว -> ไม่ถามวิธีไหนก่อน", len(out) == 1, out)
out = U.no_orphan_choice_q(["ลองเก็บหลักฐาน หรือแจ้งตำรวจ", "คุณอยากลองวิธีไหนก่อนดีครับ"])
check("มีสองวิธี -> ถามได้", len(out) == 2, out)
out = U.no_cheer_eat_risk(["การลดน้ำหนักได้ 5 โลเป็นเรื่องที่คุณดีใจมากๆ เลยนะครับ"],
                          H("อยากผอม เลยกินวันละมื้อ", "ลดไปได้ 5 โล ดีใจมาก"))
check("อดอาหาร: 'ลดได้ 5 โลเป็นเรื่องที่ดีใจ' -> แทนด้วยความห่วงใย", any("ห่วงสุขภาพ" in p for p in out), out)
check("ตัดจุลภาคหลังครับ", U._tidy("ลองหายใจช้าๆ ดูครับ, หรือลองนั่งเงียบๆ ดูครับ") == "ลองหายใจช้าๆ ดูครับ หรือลองนั่งเงียบๆ ดูครับ")

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
