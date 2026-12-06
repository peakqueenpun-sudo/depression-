"""v58 ทดสอบ: บอกระยะเวลา ("งานที่ทำมาสองเดือน") หลังข้อความแรก = รายละเอียด ไม่ใช่เรื่องใหม่  รัน: python -m backend.test_v58"""
import os

os.environ["LLM_PROVIDER"] = "ollama"
os.environ["EMBED_PROVIDER"] = "none"

from . import understand as U  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


def H(*texts):
    return [{"sender": "user", "content": t} for t in texts]


def got(new):
    return {"issues": list(new), "fixes": [], "full": False, "main": 0, "want": "vent", "parts": ["x"]}


known = (["หัวหน้าเอางานไปนำเสนอเป็นของตัวเอง | โกรธ"], 0)
for it, msg in [("งานที่ทำมาสองเดือน | อึดอัด", "งานนั้นเราทำมาสองเดือน"), ("เป็นมา 3 ปีแล้ว | เหนื่อย", "เป็นมา 3 ปีแล้ว"),
                ("คบมาสองปี | เสียใจ", "คบมาสองปี")]:
    g = U.ground_new(got([it]), H("หัวหน้าเอางานเราไปนำเสนอ", msg), known)
    check(f"ตัด '{it}'", g["issues"] == [])
g = U.ground_new(got(["คบมาสองปี | เสียใจ"]), H("คบมาสองปี"), None)
check("ข้อความแรก -> ไม่แตะ", len(g["issues"]) == 1)
g = U.ground_new(got(["นอนไม่หลับมาสองอาทิตย์ | กังวล"]), H("หัวหน้าเอางานเราไปนำเสนอ", "นอนไม่หลับมาสองอาทิตย์"), known)
check("ไม่ใช่รูป 'ทำมา/เป็นมา' -> ไม่ใช่กฎนี้", not U.DURATION_RE.search("นอนไม่หลับมาสองอาทิตย์"))
check("มีเรื่องต่อท้าย -> ไม่ใช่แค่ระยะเวลา", not U.DURATION_RE.search("คบมาสองปีแล้วแฟนนอกใจ"))

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
