"""v53 ทดสอบ: ไม่ตัดกล่องเห็นใจที่ทวนเรื่องแล้วต่อด้วยคำของตัวเอง / เพื่อนสี่ขา / ตัดคำแนะนำแล้วไม่ถาม "วิธีไหน" ค้าง
รัน: python -m backend.test_v53 (ไม่ต้องเปิด Ollama)
"""
import contextlib
import io
import os

os.environ["LLM_PROVIDER"] = "ollama"
os.environ.pop("CHAT_MODE", None)
os.environ["EMBED_PROVIDER"] = "none"

from . import ai, select_adapt, understand as U  # noqa: E402
from .crisis import detect_sentiment  # noqa: E402

ok = True
fails = 0


def check(name, cond):
    global ok, fails
    ok = ok and bool(cond)
    fails += not cond
    print(("  ✓ " if cond else "  ✗ ") + name)


def H(*texts):
    return [{"sender": "user", "content": t} for t in texts]


script = []
select_adapt.call_llm_json = lambda *a, **k: script.pop(0)


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


print("1) ทวนเรื่องแล้วต่อด้วยความเห็นใจ = เก็บไว้ / ลอกมาเฉยๆ = ตัด")
h = H("โดนแม่เปรียบเทียบกับลูกพี่ลูกน้องตลอด")
out = {"new": ["แม่เปรียบเทียบกับลูกพี่ลูกน้อง | น้อยใจ"], "fix": [], "main": 0, "want": "vent",
       "reply": ["การโดนแม่เปรียบเทียบกับลูกพี่ลูกน้องบ่อยๆ คงทำให้รู้สึกว่าตัวเองไม่เคยดีพอเลยนะครับ",
                 "ส่วนใหญ่แม่เปรียบเทียบเรื่องอะไรครับ แล้วตอนนั้นคุณรู้สึกยังไง"]}
g, _ = U.validate(out, h, {"parts": []})
check("กล่องเห็นใจยังอยู่", len(g["parts"]) == 2)
g, _ = U.validate(dict(out, reply=["โดนแม่เปรียบเทียบกับลูกพี่ลูกน้องตลอดเลยนะครับ", "ส่วนใหญ่แม่เปรียบเทียบเรื่องอะไรครับ"]), h, {"parts": []})
check("ลอกข้อความผู้ใช้เฉยๆ ยังถูกตัด", g["parts"] == ["ส่วนใหญ่แม่เปรียบเทียบเรื่องอะไรครับ"])

print("2) เพื่อนสี่ขา = สัตว์เลี้ยง ไม่ใช่เพื่อนที่ผู้ใช้ไม่ได้เล่า")
check("ไม่ตัด", U._bubble_problem("การสูญเสียเพื่อนสี่ขาที่อยู่กับเรามานานถึงสิบปีมันกระทบใจจริงๆ นะครับ",
                                   "หมาที่เลี้ยงมา 10 ปีตายแล้ว", "", "หมาที่เลี้ยงมา 10 ปีตายแล้ว") == "")
check("เพื่อนจริงๆ ที่ไม่ได้เล่ายังตัด", U._bubble_problem("เพื่อนของคุณคงเป็นห่วงคุณมากเลยนะครับ ลองคุยกับเขาดู",
                                                        "หมาตาย", "", "หมาตาย").startswith("พูดถึงคน"))

print("3) ข้อความแรกยังไม่ได้ขอวิธี: ตัดคำแนะนำแล้วต้องไม่ถาม 'วิธีไหน' ค้าง")
U._memo.clear()
script[:] = [{"new": ["รูปถูกตัดต่อลงกลุ่มห้อง | อาย"], "fix": [], "main": 0, "want": "advice",
              "reply": ["การที่รูปถูกนำไปตัดต่อลงกลุ่มห้องแบบนี้มันน่าอับอายและน่ากลัวมากเลยนะครับ",
                        "ลองแคปเก็บหลักฐานทั้งหมดไว้ก่อน แล้วรายงานบัญชีนั้นในแอปครับ", "คุณอยากจะลองวิธีไหนก่อนดีครับ"]}]
o = run(H("มีคนเอารูปเราไปตัดต่อลงกลุ่มไลน์ห้อง"))
check(f"ไม่มีคำถามวิธีไหน {o['reply_parts']}", not any("วิธี" in p for p in o["reply_parts"]))
check("ยังมีคำถามเปิด", o["reply_parts"][-1] == U.OPEN_Q)
U._memo.clear()
script[:] = [{"new": ["งานเอกสารเยอะ | เหนื่อย"], "fix": [], "main": 0, "want": "advice",
              "reply": ["การต้องรับมือกับงานเอกสารเยอะจนไม่มีเวลาสอนมันหนักจริงๆ ครับ เหนื่อยสะสมเป็นเรื่องที่เข้าใจได้เลยนะครับ",
                        "ลองเริ่มจากการทำเอกสารแค่พอดีตามเกณฑ์ ไม่ต้องสมบูรณ์ทุกชิ้นครับ คุณคิดว่าวิธีไหนพอจะลองได้ก่อนครับ"]}]
o = run(H("เป็นครูมา 3 ปี เหนื่อยมาก งานเอกสารเยอะจนไม่มีเวลาสอน"))
check(f"เหลือกล่องเห็นใจ + คำถามเปิด {o['reply_parts']}", len(o["reply_parts"]) == 2 and o["reply_parts"][-1] == U.OPEN_Q)
U._memo.clear()
script[:] = [{"new": ["นักเรียนคุยเสียงดัง | ท้อ"], "fix": [], "main": 0, "want": "advice",
              "reply": ["นักเรียนคุยเสียงดังทั้งคาบคงเหนื่อยใจนะครับ", "ลองตั้งกติกาในห้องร่วมกับนักเรียนตั้งแต่คาบแรก แล้วให้เขาช่วยกันเตือนกันเองดูครับ",
                        "วิธีนี้พอลองได้ไหมครับ"]}]
o = run(H("นักเรียนคุยเสียงดังตลอด ควรทำยังไงดี"))
check("ขอวิธีเอง -> คำแนะนำและคำถามวิธีอยู่ครบ", any(p.startswith("ลอง") for p in o["reply_parts"]) and "วิธีนี้" in o["reply_parts"][-1])

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
