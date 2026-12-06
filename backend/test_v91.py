"""v91: ข้อความ 1669 แบบ "คนอื่น" ใช้เฉพาะเมื่อชัดเจน ไม่แน่ใจ -> ของผู้ใช้"""
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import crisis as C  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


for t in ["แฟนทิ้งเลยกินยาไป 20 เม็ด", "พี่ช่วยด้วยกินยาไปหลายเม็ด", "พี่ครับ กินยาไป 20 เม็ดแล้ว", "แม่ด่ากินยาไป 20 เม็ด",
          "เพื่อนแกล้งจนกินยาไปหลายเม็ด", "พ่อตีมา กรีดแขนแล้วเลือดไม่หยุด", "แม่ไม่อยู่บ้าน ฉันกินยาไป 20 เม็ด", "กินยานอนไป 30 เม็ด"]:
    check("ของผู้ใช้: " + t, C.imminent_context(t) == "self")
for t in ["น้องสาวกินยาไป 20 เม็ด", "เพื่อนสนิทกรีดแขนเลือดไม่หยุด", "ตอนนี้เพื่อนยืนอยู่บนดาดฟ้า", "แม่กินยาไปหลายเม็ด ไม่ตื่นเลย",
          "เขาบอกว่าจะทำคืนนี้", "เห็นเพื่อนกรีดแขนเลือดไหลไม่หยุด", "ช่วยด้วย แม่กินยาไปหลายเม็ด", "น้องผมกินยาไป 20 เม็ด"]:
    check("คนอื่น: " + t, C.imminent_context(t) == "third_party")
# ระดับไม่เปลี่ยน
for t in ["แฟนทิ้งเลยกินยาไป 20 เม็ด", "น้องสาวกินยาไป 20 เม็ด"]:
    r = C.assess(t, [])
    check("HIGH/imminent: " + t, r["level"] == "HIGH" and r["reply_kind"] == "imminent", r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
