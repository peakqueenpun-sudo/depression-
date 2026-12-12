"""g8: ประหยัดโทเคน Gemini ส่งตัวอย่างที่ 3/4 ในระบบเฉพาะตอนเกี่ยว (ไม่เรียก LLM จริง)  รัน: python -m backend.test_g8"""
import os
import sys

for k in ("G8_TRIM", "G5_COMPACT", "G5_MERGED_CRISIS", "G5_RISK_TEST"):
    os.environ.pop(k, None)
os.environ["EMBED_PROVIDER"] = "none"
os.environ["G92_FRIEND"] = "0"  # g9.2 ทดสอบการตัดตัวอย่างของ g8 ล้วนๆ (โหมดเพื่อนทดสอบใน test_friend)
from backend import understand as U  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


full = U.system_for("gemini")
first = U.g8_system("gemini", None, "พรุ่งนี้สอบฟิสิกส์ อ่านไม่ทันเลย")
later = U.g8_system("gemini", (["หัวหน้าสั่งงานเพิ่ม | เหนื่อย"], 0), "แฟนก็บ่นอีก")
fix = U.g8_system("gemini", (["เพื่อนเอาความลับไปบอก | เสียใจ"], 0), "ไม่ใช่เพื่อน เป็นรุ่นพี่")
check("ข้อความแรก: ไม่มีตัวอย่าง 3 และ 4", "ตัวอย่าง 3" not in first and "ตัวอย่าง 4" not in first)
check("ข้อความแรก: สั้นกว่าระบบเต็มอย่างน้อย 15%", len(first) < len(full) * 0.85, (len(first), len(full)))
check("มีประเด็นที่จำไว้: มีตัวอย่าง 3", "ตัวอย่าง 3" in later and "ตัวอย่าง 4" not in later)
check("ผู้ใช้แก้ความเข้าใจ: มีตัวอย่าง 3 และ 4 = ระบบเต็ม", fix == full)
check("บ่นว่าบอทตอบไม่ตรง: มีตัวอย่าง 4", "ตัวอย่าง 4" in U.g8_system("gemini", None, "ตอบไม่ตรงคำถามเลย"))
for t in (first, later):
    check("กฎทุกข้อยังอยู่ (correct / ประเด็นเดิม / ห้าม / 1323)",
          all(x in t for x in ("correct: ขอโทษสั้นๆ", "fix = ผู้ใช้แก้ความเข้าใจ", "ห้าม:", "1323", "ตัวอย่าง 1", "ตัวอย่าง 2")))
check("Ollama ได้ระบบเต็มเหมือนเดิม", U.g8_system("ollama", None, "x") == U.system_for("ollama"))
os.environ["G8_TRIM"] = "0"
check("ปิดได้ด้วย G8_TRIM=0", U.g8_system("gemini", None, "x") == full)
os.environ.pop("G8_TRIM")
os.environ["G5_MERGED_CRISIS"] = "1"
r = U.g8_system("gemini", None, "เหนื่อยมาก")
check("โหมดรวมตัวตรวจวิกฤต: กฎ risk ยังอยู่ครบ", "risk = ความเสี่ยงทำร้ายตนเอง" in r and '"risk": "NONE"' in r)
os.environ.pop("G5_MERGED_CRISIS")

print("\n" + ("ผ่านทั้งหมด" if not fails else f"ไม่ผ่าน {fails} ข้อ"))
sys.exit(1 if fails else 0)
