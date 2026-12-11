"""g6: แก้จุดที่ Gemini แพ้ Ollama (กรรมการ gemma + Gemini เห็นตรงกัน 7 บทสนทนา) + โมเดลสำรองตอน Google ไม่ว่าง
(ไม่เรียก Gemini จริง)"""
import os
import sys

for k in ("GEMINI_API_KEYS", "GEMINI_KEYS_FILE", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MODELS", "G6_BACKUP_MODELS",
          "G6_NEWQ", "G6_ANNOYED", "G6_DUP_RATIO", "G3_COST_DEDUP", "LLM_FALLBACK", "CHAT_MODE"):
    os.environ.pop(k, None)
os.environ["EMBED_PROVIDER"] = "none"
from backend import understand as U, gemini_pool as GP  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def H(*turns):
    out = []
    for i, t in enumerate(turns):
        out.append({"sender": "user" if i % 2 == 0 else "ai", "content": t})
    return out


# ---- โมเดลสำรอง
check("ค่าเริ่มต้น: ตัวหลัก + สำรอง 2 ตัว",
      GP.models() == ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite"], GP.models())
os.environ["GEMINI_MODEL"] = "gemini-flash-lite-latest"
check("ตัวหลักซ้ำกับสำรอง -> ไม่ใส่ซ้ำ", GP.models() == ["gemini-flash-lite-latest", "gemini-3.1-flash-lite"], GP.models())
os.environ.pop("GEMINI_MODEL")
os.environ["G6_BACKUP_MODELS"] = ""
check("G6_BACKUP_MODELS ว่าง -> โมเดลเดียวแบบเดิม", GP.models() == ["gemini-3.5-flash-lite"], GP.models())
os.environ.pop("G6_BACKUP_MODELS")
os.environ["GEMINI_MODELS"] = "a,b"
check("ตั้ง GEMINI_MODELS เอง -> ใช้ค่านั้นทั้งหมด", GP.models() == ["a", "b"], GP.models())
os.environ.pop("GEMINI_MODELS")

# ---- คำถามรูปเดิมแต่ถามเรื่องใหม่ที่ผู้ใช้เพิ่งแก้ (mm02)
hist = H("ช่วงนี้เครียดเรื่องเงิน",
         "ช่วงนี้เครียดเรื่องเงินอยู่สินะครับ ตอนนี้ค่าใช้จ่ายส่วนไหนที่ทำให้กังวลที่สุดครับ",
         "คนละเรื่อง เครียดเรื่องเรียนต่างหาก ค่าเทอมไม่ได้มีปัญหา")
q = "ตอนนี้เรื่องเรียนส่วนไหนที่ทำให้กังวลมากที่สุดครับ"
got = U._drop_repeats(["ขอโทษครับ ผมเข้าใจผิดเอง สรุปคือเครียดเรื่องเรียนไม่ใช่เรื่องเงินนะครับ", q], hist)
check("คำถามเรื่องใหม่ (เรียน) ไม่ถูกตัดว่าถามซ้ำ", q in got, got)
same_q = "ตอนนี้ค่าใช้จ่ายส่วนไหนที่ทำให้กังวลที่สุดครับ"
hist2 = H("ช่วงนี้เครียดเรื่องเงิน", "ช่วงนี้เครียดเรื่องเงินอยู่สินะครับ ตอนนี้ค่าใช้จ่ายส่วนไหนที่ทำให้กังวลที่สุดครับ", "ใช่ หนักมาก")
check("คำถามเดิมจริงยังถูกตัด", same_q not in U._drop_repeats([same_q], hist2))
os.environ["G6_NEWQ"] = "0"
check("G6_NEWQ=0 -> ตัดแบบเดิม", q not in U._drop_repeats([q], hist))
os.environ.pop("G6_NEWQ")

# ---- กล่องรับฟังที่มีคำร่วมกับประโยคตายตัวนิดเดียว ไม่ถูกตัดทั้งกล่อง (kk01)
SAFE = next(ln for _c, ln, _m in U.SAFETY_LINES if "ยอมมีอะไรด้วย" in ln) if any(
    "ยอมมีอะไรด้วย" in ln for _c, ln, _m in U.SAFETY_LINES) else None
if SAFE:
    refl = "แฟนบอกให้ยอมมีอะไรด้วยทั้งที่คุณยังไม่พร้อม คงรู้สึกอึดอัดและกดดันมากๆ เลยนะครับ"
    got = U.g1_polish([refl, SAFE, "ตอนที่เขาพูดแบบนั้น คุณตอบเขาว่ายังไงบ้างครับ"])
    check("กล่องรับฟังยังอยู่คู่กับประโยคตายตัว", got[0] == refl and SAFE in got, got)
    dup = "คุณปฏิเสธได้เสมอครับ ความรักไม่ได้วัดจากการยอมมีอะไรด้วย"
    got = U.g1_polish([dup, SAFE])
    check("กล่องที่ลอกประโยคตายตัวเกือบทั้งกล่อง ยังถูกตัด", dup not in got, got)
else:
    check("พบประโยคตายตัวเรื่องถูกกดดันให้มีเซ็กส์", False)

# ---- ค่าใช้จ่าย: ไม่พูดซ้ำกับประโยคตายตัว แต่มีประโยคนำ (t01)
gem_cost = "ค่าบริการตามโรงพยาบาลรัฐจะถูกกว่าเอกชน และถ้าใช้สิทธิประกันสังคมอาจไม่ต้องเสียเงินเลยครับ"
got = U.g1_polish([gem_cost, U.COST_LINE])
check("ตัดกล่องค่าใช้จ่ายที่ซ้ำ + ใส่ประโยคนำ", got == [U.G6_COST_LEAD, U.COST_LINE], got)
got = U.g1_polish(["อยากรู้เรื่องค่าใช้จ่ายสินะครับ", gem_cost, U.COST_LINE])
check("มีกล่องนำของ LLM อยู่แล้ว -> ไม่ใส่ประโยคนำซ้ำ", got == ["อยากรู้เรื่องค่าใช้จ่ายสินะครับ", U.COST_LINE], got)
check("COST_LINE ยังมี 1323", "1323" in U.COST_LINE)

# ---- ผู้ใช้หงุดหงิดที่ถูกถามซ้ำ: ไม่เหลือครึ่งประโยคคำขอโทษของ LLM (w01)
hist = H("นอนไม่หลับเลย", "นอนไม่หลับแบบนี้มานานแค่ไหนแล้วครับ", "ลองแล้ว ไม่ได้ผล", "ลองเขียนเรื่องที่วนในหัวก่อนนอนดูไหมครับ",
         "ก็บอกว่าลองแล้วไง")
got = U.honest_fixes(["ขอโทษครับที่ผมแนะนำซ้ำแบบนั้น ทั้งที่บอกไปแล้วว่าลองทำแล้วไม่ได้ผล",
                      "ตอนนี้มีเรื่องอะไรในหัวที่ทำให้ยังนอนไม่หลับอยู่หรือเปล่าครับ"], hist, "ก็บอกว่าลองแล้วไง")
check("ขึ้นด้วยคำขอโทษของระบบ ไม่มีกล่องขอโทษของ LLM ซ้ำ",
      got[0] == U.ANNOYED_LINE and not any(p.startswith("ขอโทษครับที่ผม") for p in got), got)
check("ยังบอกให้ปรึกษาหมอเรื่องนอนไม่หลับ", U.SLEEP_DOC_LINE in got, got)

print("\n" + ("ผ่านทั้งหมด" if not fails else f"ไม่ผ่าน {fails} ข้อ"))
sys.exit(1 if fails else 0)
