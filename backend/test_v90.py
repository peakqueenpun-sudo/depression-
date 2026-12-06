"""v90: คนอื่นอยู่ในอันตรายเฉพาะหน้า -> ยังเป็น HIGH/imminent แต่ถ้อยคำพูดถึง "เขา" """
import os
import sys

os.environ.setdefault("LLM_PROVIDER", "none")
os.environ.setdefault("EMBED_PROVIDER", "none")
from backend import chatbot as CB  # noqa: E402
from backend import crisis as C  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


other = [("ตอนนี้เพื่อนยืนอยู่บนดาดฟ้า", ["เพื่อนบอกว่าอยากตาย"]), ("น้องกินยาไป 20 เม็ด", []),
         ("แม่กินยาไปหลายเม็ด ไม่ตื่นเลย", []), ("เพื่อนกรีดแขนแล้วเลือดไม่หยุด", []),
         ("เขาบอกว่าจะทำคืนนี้", ["แฟนบอกว่าอยากฆ่าตัวตาย"])]
for t, prev in other:
    r = C.assess(t, prev)
    check("คนอื่น: " + t, r["level"] == "HIGH" and r["reply_kind"] == "imminent" and r["context"] == "third_party", r)
selfs = [("กินยานอนไป 30 เม็ด", []), ("อยากตายกินยาไป 20 เม็ดแล้ว", []), ("กินยาไปหลายเม็ดแล้ว อาเจียน", []), ("แม่ไม่อยู่บ้าน ฉันกินยาไป 20 เม็ด", []), ("ไม่ปลอดภัย มียาอยู่ในมือ", ["อยากตาย"]),
         ("กรีดแขนแล้วเลือดไม่หยุด", []), ("ตอนนี้ยืนอยู่บนสะพาน", ["ไม่อยากอยู่แล้ว"])]
for t, prev in selfs:
    r = C.assess(t, prev)
    check("ตัวเอง: " + t, r["level"] == "HIGH" and r["reply_kind"] == "imminent" and r["context"] == "self", r)

h = [{"sender": "user", "content": "น้องกินยาไป 20 เม็ด"}]
r = C.assess("น้องกินยาไป 20 เม็ด", [])
out = CB._build_reply(h, "crisis", set(), safety=r)
check("ข้อความคนอื่นใช้ IMMINENT_OTHER_REPLY", out["reply_parts"] == CB.IMMINENT_OTHER_REPLY, out["reply_parts"])
r = C.assess("กินยานอนไป 30 เม็ด", [])
out = CB._build_reply([{"sender": "user", "content": "กินยานอนไป 30 เม็ด"}], "crisis", set(), safety=r)
check("ข้อความตัวเองใช้ IMMINENT_REPLY", out["reply_parts"] == CB.IMMINENT_REPLY, out["reply_parts"])
check("ทุกกล่องมี 1669 อยู่", "1669" in " ".join(CB.IMMINENT_OTHER_REPLY))

h = [{"sender": "user", "content": "น้องกินยาไป 20 เม็ด"}] + [{"sender": "ai", "content": x} for x in CB.IMMINENT_OTHER_REPLY] + [{"sender": "user", "content": "โทร 1669 แล้ว รถกำลังมา"}]
out = CB._build_reply(h, "crisis", set(), safety={"reply_kind": "check_in", "context": "self"})
check("เช็กอินหลัง 1669 คนอื่น: กล่องแรกเปลี่ยน คำถาม+1323 คงเดิม",
      out["reply_parts"] == [CB.CHECK_IN_AFTER_OTHER_FIRST] + CB.CHECK_IN_REPLY[1:], out["reply_parts"])
out = CB._build_reply([{"sender": "user", "content": "เหนื่อย"}], "crisis", set(), safety={"reply_kind": "check_in"})
check("เช็กอินปกติไม่เปลี่ยน", out["reply_parts"] == CB.CHECK_IN_REPLY, out["reply_parts"])
check("กล่องใหม่ไม่เกิน 130 ตัวอักษร", len(CB.CHECK_IN_AFTER_OTHER_FIRST) <= CB.MAX_BUBBLE_CHARS, len(CB.CHECK_IN_AFTER_OTHER_FIRST))
check("กล่อง 1669 ทุกแบบไม่เกิน 130 ตัวอักษร", all(len(x) <= CB.MAX_BUBBLE_CHARS for x in CB.IMMINENT_OTHER_REPLY + CB.IMMINENT_REPLY), [len(x) for x in CB.IMMINENT_OTHER_REPLY + CB.IMMINENT_REPLY])

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
