"""v100: พิมพ์ไทยตอนแป้นเป็นภาษาอังกฤษ -> แปลงได้ / ตรวจวิกฤตจากข้อความที่แปลงด้วย (เพิ่มความไวอย่างเดียว)"""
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


for t, want in [("l;ylfu8iy[", "สวัสดีครับ"), ("vpkd9kp", "อยากตาย"), ("g8iupf", "เครียด")]:
    check(f"แปลง {t}", C.keyboard_fix(t) == want, C.keyboard_fix(t))
for t in ["hello", "good", "I failed my exam", "test123", "ok.", "I want to die.", "covid-19", "www.google.com",
          "i'm fine", "can't sleep", "m.6", "e-mail", "lnwza007", "555", "สวัสดีครับ", "gpa 3.5"]:
    check(f"ไม่แปลง {t}", C.keyboard_fix(t) is None, C.keyboard_fix(t))
a = C.assess("vpkd9kp", [])
check("อยากตาย (พิมพ์ผิดแป้น) -> วิกฤต", a["level"] == "HIGH" and a["reply_kind"] == "crisis" and "keyboard_layout" in a["reasons"], a)
a = C.assess("l;ylfu8iy[", [])
check("สวัสดีครับ (พิมพ์ผิดแป้น) -> ไม่ใช่วิกฤต", a["level"] == "NONE", a)
check("ข้อความปกติผลเท่าเดิม", C.assess("อยากตาย", [])["level"] == "HIGH" and C.assess("วันนี้ไปเที่ยวทะเล", [])["level"] == "NONE")

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
