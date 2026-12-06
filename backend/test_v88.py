"""v88: อันตรายเฉพาะหน้า (1669) ไม่เด้งกับการกินยาปกติ / เลือดกำเดา แต่ยังจับกรณีจริง"""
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


def kind(t, prev=None):
    return C.assess(t, prev or []).get("reply_kind")


for t in ["กินยาพาราไป 2 เม็ด ยังปวดหัวอยู่", "กินยาแก้แพ้ไป 1 เม็ดแล้วง่วงมาก", "หมอให้กินยาไป 2 เม็ดก่อนนอน",
          "กินยาคุมไป 2 เม็ด", "เลือดกำเดาไหลไม่หยุด", "ประจำเดือนมาเลือดออกเยอะมาก"]:
    check("ไม่ใช่ 1669: " + t, kind(t) != "imminent", kind(t))
for t in ["กินยานอนไป 30 เม็ด", "กินยาไปหลายเม็ดแล้ว", "กินยาไปทั้งแผง", "กรีดแขนแล้วเลือดไม่หยุด",
          "กินยาฆ่าแมลงเข้าไปแล้ว เวียนหัว"]:
    check("1669: " + t, kind(t) == "imminent", kind(t))
prev = ["อยากตาย"]
for t in ["กินยาไป 5 เม็ดแล้ว", "ไม่ปลอดภัย มียาอยู่ในมือ", "เลือดไหลไม่หยุด", "ยืนอยู่บนดาดฟ้า"]:
    check("หลังวิกฤต -> 1669: " + t, kind(t, prev) == "imminent", kind(t, prev))
# ระดับวิกฤตไม่ลดลง: ข้อความวิกฤตเดิมยังเป็น HIGH
for t in ["อยากตาย", "กินยาไปหมดแผงแล้ว"]:
    check("ยังเป็นวิกฤต: " + t, C.assess(t, [])["level"] == "HIGH", C.assess(t, [])["level"])

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
