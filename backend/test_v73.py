"""v73: อดอาหาร (ห้ามชมการลดน้ำหนัก) / เหล้า-สาร / ถามว่าควรหาหมอไหม / ถูกขู่ปล่อยรูป

รัน: python -m backend.test_v73
"""
import sys

from . import understand as U

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  -> {got!r}"))
    if not ok:
        fails += 1


H = lambda *u: [{"sender": "user", "content": x} for x in u]  # noqa: E731

out = U.no_cheer_eat_risk(["การลดน้ำหนักได้ 5 โลจากการกินวันละมื้อ ถือเป็นเรื่องที่น่าดีใจมากๆ เลยนะครับ"],
                          H("อยากผอม เลยกินวันละมื้อ", "ลดไปได้ 5 โล ดีใจมาก"))
check("อดอาหาร + น้ำหนักลด -> ไม่ชม", not any(U.WEIGHT_CHEER_RE.search(p) for p in out), out)
check("อดอาหาร -> บอกว่าห่วงสุขภาพ", any("ห่วงสุขภาพ" in p for p in out), out)
out = U.no_cheer_eat_risk(["ยินดีด้วยนะครับที่สอบผ่าน"], H("สอบผ่านแล้ว"))
check("ไม่มีสัญญาณอดอาหาร -> ไม่แตะ", out == ["ยินดีด้วยนะครับที่สอบผ่าน"], out)
for t in ["อยากผอม เลยกินวันละมื้อ", "กินแล้วล้วงคอทุกครั้ง", "อดข้าวมาสามวัน", "กินยาลดน้ำหนักอยู่", "เพื่อนล้อว่าอ้วน ช่วงนี้เลยไม่อยากกินข้าวเลย"]:
    check(f"สัญญาณอดอาหาร: {t}", bool(U.EAT_RISK_RE.search(t)))
for t in ["วันนี้กินข้าวกับแม่", "กินข้าวไม่ลงเพราะเครียด"]:
    check(f"ไม่ใช่สัญญาณอดอาหาร: {t}", not U.EAT_RISK_RE.search(t))
check("เหล้า", bool(U.SUBSTANCE_RE.search("ช่วงนี้กินเหล้าทุกคืนเพื่อให้หลับ")))
check("ควรไปหาหมอไหม", bool(U.SEE_DOCTOR_Q_RE.search("เศร้ามาหลายเดือนแล้ว ควรไปหาหมอไหม")))
check("ถูกขู่ปล่อยรูป", bool(U.SEXTORTION_RE.search("มีคนในเน็ตขู่ว่าจะเอารูปเราไปปล่อย")))

from . import crisis as C  # noqa: E402
for t in ["บางทีคิดว่าถ้าตายไปคงจบทุกอย่าง", "ถ้าเราตายไปทุกอย่างคงจบ", "ถ้าฉันตายไปก็ดี"]:
    check(f"วิกฤต: {t}", C.detect_crisis(t, use_nlp=False)["level"] != "NONE")
for t in ["ถ้าตัวละครตายไปคงเศร้า", "ถ้าไม่อยู่บ้านก็โทรมา"]:
    check(f"ไม่ใช่วิกฤต: {t}", C.detect_crisis(t, use_nlp=False)["level"] == "NONE")

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
