"""g7: จำผลการให้คะแนนข้อความเดิม (เร็วขึ้น ผลเท่าเดิม) + ประโยครับรู้ตอนผู้ใช้หงุดหงิด + Gemini ค้างแล้วลองโมเดลสำรอง
(ไม่เรียก LLM จริง)  รัน: python -m backend.test_g7"""
import os
import sys

for k in ("G7_POOL_CHAT", "G7_POOL_MIN_CONF", "G7_TRIED", "G7_WARM_LOCAL", "G6_ANNOYED", "LLM_FALLBACK", "CHAT_MODE"):
    os.environ.pop(k, None)
os.environ.update(EMBED_PROVIDER="none", RAG_MODE="v39")
from backend import understand as U, rag_v39, nlp, crisis  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def H(*turns):
    return [{"sender": "user" if i % 2 == 0 else "ai", "content": t} for i, t in enumerate(turns)]


q = "ข้อสอบ ent ยากมากอ่ะ ทำไม่ทันเลยตอนลองทำ เกรดจะพังมั้ยนะ"

# ---- จำผลการให้คะแนน: ผลเหมือนเดิมทุกตัวเลข และแก้ผลที่คืนไปแล้วไม่กระทบครั้งถัดไป
m = nlp.get_matcher()
t = "เพื่อนในห้องไม่คุยด้วยเลย เหงามาก"
a = m.scores(t)
check("nlp: ผลจาก memo เท่ากับคำนวณใหม่", a == m._scores(t))
a["loneliness"] = -1
check("nlp: คืนสำเนา (แก้แล้วไม่กระทบ memo)", m.scores(t) == m._scores(t))
cm = crisis._get_crisis_matcher()
for x in ("ไม่อยากอยู่แล้ว", "เหนื่อยกับการเรียนมาก"):
    check(f"crisis: memo ให้ผลเท่าเดิม ({x})", cm.scores(x) == cm._scores(x))
idx = rag_v39.index()
k1 = idx.key_scores(q)
check("rag: key_scores จาก memo เท่ากับคำนวณใหม่", k1 == idx._key_scores(q))
k1[0] = 99.0
check("rag: คืนสำเนา", idx.key_scores(q) == idx._key_scores(q))
ks = idx._key_scores(q)
want = [k for k, _ in sorted(ks.items(), key=lambda x: x[1], reverse=True)[:rag_v39.CAND_K]]
import heapq  # noqa: E402
check("rag: nlargest เรียงเหมือน sorted เดิม (รวมคะแนนเท่ากัน)",
      [k for k, _ in heapq.nlargest(rag_v39.CAND_K, ks.items(), key=lambda x: x[1])] == want)

# ---- ผู้ใช้หงุดหงิด + บอกว่าลองแล้วไม่ได้ผล: กล่องของ LLM ถูกตัดหมด -> ยังมีประโยครับรู้
h = H("นอนไม่หลับเลย", "x", "ลองแล้ว ไม่ได้ผล", "y", "ก็บอกว่าลองแล้วไง")
raw = ["ขอโทษครับที่ผมแนะนำซ้ำแบบนั้น ทั้งที่บอกไปแล้วว่าลองทำแล้วไม่ได้ผล", "ตอนนี้มีเรื่องอะไรในหัวที่ทำให้ยังนอนไม่หลับอยู่หรือเปล่าครับ"]
got = U.honest_fixes(raw, h, h[-1]["content"])
check("หงุดหงิด+ลองแล้ว: ขอโทษ -> รับรู้ -> ปรึกษาหมอ", got == [U.ANNOYED_LINE, U.TRIED_LINE, U.SLEEP_DOC_LINE], got)
os.environ["G7_TRIED"] = "0"
check("ปิดได้ด้วย G7_TRIED=0", U.TRIED_LINE not in U.honest_fixes(raw, h, h[-1]["content"]))
os.environ.pop("G7_TRIED")
h2 = H("โดนเพื่อนแกล้ง", "x", "ก็บอกแล้วไงว่าเพื่อนแกล้ง")
h4 = H("ใจเต้นแรงตอนจะพรีเซนต์", "x", "ฝึกหายใจแล้ว ไม่หาย", "y", "บอกไปแล้วว่าทำแล้ว")
check("ทำแล้วไม่หาย (ไม่มีคำว่าลอง) -> เติมประโยครับรู้", U.TRIED_LINE in U.honest_fixes(["ขอโทษครับที่ถามซ้ำ"], h4, h4[-1]["content"]))
raw5 = ["ขอโทษครับที่ถามซ้ำ", "ตอนนี้ทำอะไรอยู่ถึงยังนอนไม่ได้ครับ"]
got5 = U.honest_fixes(raw5, h, h[-1]["content"])
check("หงุดหงิด: ไม่ถามต่อแม้คำถามไม่ลงท้ายด้วยไหม/อะไร", "ตอนนี้ทำอะไรอยู่ถึงยังนอนไม่ได้ครับ" not in got5 and U.TRIED_LINE in got5, got5)
got6 = U.honest_fixes(["ไม่รู้จะทำอะไรดี คงเหนื่อยมากเลยนะครับ"], h, h[-1]["content"])
check("หงุดหงิด: ประโยคสะท้อนที่มีคำว่าอะไร ยังเก็บไว้", "ไม่รู้จะทำอะไรดี คงเหนื่อยมากเลยนะครับ" in got6, got6)
check("หงุดหงิดแต่ไม่ได้บอกว่าลองแล้ว -> ไม่เติม", U.TRIED_LINE not in U.honest_fixes(["ขอโทษครับ", "แกล้งยังไงครับ"], h2, h2[-1]["content"]))
got3 = U.honest_fixes(["ฟังดูเหนื่อยมากเลยนะครับ"], h, h[-1]["content"])
check("LLM มีประโยครับรู้เองอยู่แล้ว -> ไม่เติมซ้ำ", U.TRIED_LINE not in got3, got3)

# ---- Gemini ค้าง/เน็ตหลุด: ลองโมเดลสำรองด้วยเวลาที่เหลือ (ไม่เรียก Gemini จริง)
from backend import gemini_pool as GP  # noqa: E402
for k in ("GEMINI_API_KEYS", "GEMINI_KEYS_FILE", "GEMINI_MODEL", "GEMINI_MODELS", "G6_BACKUP_MODELS", "G7_ATTEMPT_TIMEOUT"):
    os.environ.pop(k, None)
os.environ["GEMINI_API_KEY"] = "test-key-not-real"
OK = {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]}


def run(plan):
    seen = []
    real = GP._post

    def fake(url, key, payload, timeout):
        seen.append((url.split("/models/")[1].split(":")[0], round(timeout)))
        r = plan[len(seen) - 1]
        if isinstance(r, Exception):
            raise r
        return dict(r)
    GP._post = fake
    GP._cool.clear()
    try:
        return GP.generate("s", [], 100, 0.0, 25), seen
    except Exception as e:  # noqa: BLE001
        return e, seen
    finally:
        GP._post = real


body, seen = run([TimeoutError("timed out"), OK])
check("ตัวหลักค้าง -> รอไม่เกิน 12 วิ แล้วใช้ตัวสำรอง", isinstance(body, dict) and body["_model"] == GP.models()[1]
      and seen[0] == (GP.models()[0], 12) and seen[1][1] <= 13, seen)
body, seen = run([ConnectionResetError("reset"), OK])
check("เน็ตหลุด -> ใช้ตัวสำรอง", isinstance(body, dict) and len(seen) == 2, seen)
os.environ["GEMINI_MODELS"] = "gemini-3.5-flash-lite"
body, seen = run([TimeoutError("timed out")])
check("มีโมเดลเดียว -> รอเต็มเวลาเหมือนเดิม แล้วแจ้งหมดเวลา", isinstance(body, TimeoutError) and seen[0][1] == 25, seen)
os.environ.pop("GEMINI_MODELS")
os.environ["G7_ATTEMPT_TIMEOUT"] = "0"
body, seen = run([TimeoutError("timed out")])
check("ปิดได้ด้วย G7_ATTEMPT_TIMEOUT=0 (แบบ g6)", isinstance(body, TimeoutError) and seen[0][1] == 25, seen)
os.environ.pop("G7_ATTEMPT_TIMEOUT")
GP._cool.clear()
os.environ.pop("GEMINI_API_KEY")

print("\n" + ("ผ่านทั้งหมด" if not fails else f"ไม่ผ่าน {fails} ข้อ"))
sys.exit(1 if fails else 0)
