"""v49 ทดสอบการแยกประเด็นแบบสะสม (new / fix) และด่านตรวจในโค้ด โดยไม่ต้องเปิด Ollama (ใช้ LLM ปลอม)
รัน: python -m backend.test_v49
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


def H(*pairs):
    return [{"sender": w, "content": t} for w, t in pairs]


def got(new=(), fixes=(), main=0, want="vent"):
    return {"issues": list(new), "fixes": list(fixes), "full": False, "main": main, "want": want, "parts": ["x"]}


print("1) สะสมประเด็นในโค้ด: LLM บอกแค่เรื่องใหม่ เรื่องเก่าไม่หาย")
known = (["หัวหน้าสั่งงานเพิ่ม | เหนื่อย"], 0)
m = U.merge_known(got(["แฟนบ่นว่าไม่มีเวลาให้ | น้อยใจ"], main=1), known)
check(f"เรื่องเก่ายังอยู่ + เรื่องใหม่ต่อท้าย {m['issues']}", m["issues"] == ["หัวหน้าสั่งงานเพิ่ม | เหนื่อย", "แฟนบ่นว่าไม่มีเวลาให้ | น้อยใจ"])
check("เรื่องหลักชี้เรื่องใหม่", m["main"] == 1)
m = U.merge_known(got([]), known)
check("ไม่มีเรื่องใหม่ -> ใช้ของเดิม เรื่องหลักเดิม", m["issues"] == known[0] and m["main"] == 0)
m = U.merge_known(got(["หัวหน้าสั่งงานเพิ่มทุกวัน | เหนื่อย"]), known)
check(f"เขียนเรื่องเดิมซ้ำมา -> ไม่นับเป็นเรื่องใหม่ {m['issues']}", len(m["issues"]) == 1)
m = U.merge_known(got(["ขอคำแนะนำ | อยากได้วิธี"], want="advice"), known)
check("'ขอคำแนะนำ' ไม่ใช่ปัญหา", m["issues"] == known[0])

print("2) แก้ความเข้าใจด้วย fix")
known = (["เพื่อนเอาความลับไปบอกคนอื่น | เสียใจ"], 0)
m = U.merge_known(got([], fixes=[(0, "รุ่นพี่เอาความลับไปบอกคนอื่น | เสียใจ")], want="correct"), known)
check(f"แก้ข้อ 0 เป็นรุ่นพี่ {m['issues']}", m["issues"] == ["รุ่นพี่เอาความลับไปบอกคนอื่น | เสียใจ"])
m = U.merge_known(got([], fixes=[(5, "ผิดเลขข้อ | -")], want="correct"), known)
check("เลขข้อที่ไม่มีอยู่ -> ไม่แก้", m["issues"] == known[0])

print("3) เก็บได้ไม่เกิน 4 เรื่อง ตัดเรื่องเก่าที่ไม่ใช่เรื่องหลัก")
known = (["พ่อตกงาน | กังวล", "เพื่อนสนิทเมิน | เสียใจ", "สอบตกสองวิชา | ผิดหวัง"], 0)
m = U.merge_known(got(["แฟนนอกใจ | เสียใจ", "หมาที่เลี้ยงหาย | ใจหาย"], main=4), known)
check(f"4 เรื่อง ตัดเรื่องเก่าที่สุดที่ไม่ใช่เรื่องหลัก {m['issues']} main={m['main']}",
      len(m["issues"]) == 4 and m["issues"][m["main"]] == "หมาที่เลี้ยงหาย | ใจหาย" and "พ่อตกงาน | กังวล" not in m["issues"])
m = U.merge_known(got(["แฟนนอกใจ | เสียใจ", "หมาที่เลี้ยงหาย | ใจหาย"], main=0), known)
check(f"เรื่องหลักเป็นเรื่องเก่าที่สุด -> ไม่ถูกตัด {m['issues']}", m["issues"][m["main"]] == "พ่อตกงาน | กังวล" and len(m["issues"]) == 4)

print("4) กันแต่งเรื่อง: เรื่องใหม่ต้องมาจากคำของผู้ใช้")
h = H(("user", "หัวหน้าสั่งงานเพิ่มทุกวัน ทำไม่ทัน"), ("user", "ควรทำยังไงดี"))
g = U.ground_new(got(["งานตามมาถึงบ้านทั้งช่วงค่ำและวันหยุด | เหนื่อย"]), h, (["หัวหน้าสั่งงานเพิ่ม | เหนื่อย"], 0))
check(f"เรื่องที่ผู้ใช้ไม่ได้เล่าถูกตัด {g.get('issues_dropped')}", g["issues"] == [])
g = U.ground_new(got(["แม่ตีเพราะเกรดไม่ดี | กลัว"]), H(("user", "โดนแม่ตีเพราะเกรดออกมาไม่ดี")), None)
check("เขียนใหม่ด้วยคำใกล้เคียง -> เก็บไว้", g["issues"] == ["แม่ตีเพราะเกรดไม่ดี | กลัว"])
g = U.ground_new(got(["ร้องไห้ทั้งวัน | เสียใจ"]), H(("user", "สอบไม่ติด"), ("user", "ร้องไห้ทั้งวันเลย")), (["สอบไม่ติด | เสียใจ"], 0))
check("อาการล้วนๆ ตอนมีเรื่องเดิมแล้ว ไม่นับเป็นเรื่องใหม่", g["issues"] == [])

print("5) ข้อความเดียวหลายเรื่อง: ท่อนที่ LLM รวมหาย ถูกเพิ่มกลับ")
last = "พ่อแม่ทะเลาะกันทุกคืน แล้วที่โรงเรียนก็โดนเพื่อนแกล้ง เกรดก็ตกด้วย"
g = U.cover_check(last, got(["พ่อแม่ทะเลาะกันทุกคืน | กังวล", "เกรดตก | เสียใจ"]), None)
check(f"เพิ่ม 'โดนเพื่อนแกล้ง' {g.get('split_added')}", any("แกล้ง" in i for i in g["issues"]) and len(g["issues"]) == 3)
g = U.cover_check("ช่วงนี้แย่มาก สอบตกสองวิชา แฟนบอกเลิก พ่อแม่จะหย่ากัน",
                  got(["สอบตก | เสียใจ", "แฟนบอกเลิก | เสียใจ", "พ่อแม่จะหย่า | กลัว"]), None)
check("ความรู้สึกล้วนๆ ('ช่วงนี้แย่มาก') ไม่ถูกเพิ่ม", "split_added" not in g)
g = U.cover_check("เป็นครู โดนผู้ปกครองต่อว่าในกลุ่มไลน์ แล้วผู้บริหารก็สั่งงานเอกสารเพิ่มอีก",
                  got(["ผู้ปกครองต่อว่าในไลน์ | เสียใจ", "ผู้บริหารสั่งงานเอกสาร | เหนื่อย"]), None)
check("'เป็นครู' ไม่ใช่ปัญหา", "split_added" not in g)
g = U.cover_check("ไม่ใช่เพื่อน เป็นรุ่นพี่ในชมรมที่สนิทกัน", got([], want="correct"), None)
check("ข้อความแก้ความเข้าใจไม่ผ่านด่านนี้", "split_added" not in g)

print("6) รูปแบบเก่า (issues ทั้งรายการ) ยังใช้ได้ และ JSON ที่ถูกตัดยังดึง new ได้")
m = U.merge_known({"issues": ["แม่ไม่ฟัง | น้อยใจ"], "main": 0, "parts": ["x"]}, (["เรื่องเดิม | -"], 0))
check("รูปแบบเก่า = รายการใหม่ทั้งหมด", m["issues"] == ["แม่ไม่ฟัง | น้อยใจ"])
s = U.salvage('{"new": ["แฟนนอกใจ | เสียใจ"], "fix": [], "main": 0, "want": "vent", "reply": ["กล่องแรกครบแล้วนะครับ", "กล่องสองยังไม่')
check(f"salvage ได้ new และกล่องที่ครบ {s}", s and s.get("new") == ["แฟนนอกใจ | เสียใจ"] and s["reply"] == ["กล่องแรกครบแล้วนะครับ"])

print("7) เส้นทางเต็มด้วย LLM ปลอม (3 ข้อความ)")
calls = []
script = []


def fake(prov, system, prompt, temperature=0.25, num_predict=None, timeout=None):
    calls.append(prompt)
    return script.pop(0)


select_adapt.call_llm_json = fake


def run(history):
    with contextlib.redirect_stdout(io.StringIO()):
        return ai.reply_to_chat(history, detect_sentiment(history[-1]["content"]))


U._memo.clear()
h1 = H(("user", "หัวหน้าสั่งงานเพิ่มทุกวัน ทำไม่ทันเลย"))
script[:] = [{"new": ["หัวหน้าสั่งงานเพิ่มทุกวัน | เหนื่อย"], "fix": [], "main": 0, "want": "vent",
              "reply": ["งานเพิ่มทุกวันจนทำไม่ทัน คงเหนื่อยสะสมมากเลยนะครับ", "เป็นแบบนี้มานานแค่ไหนแล้วครับ"]}]
o = run(h1)
check(f"ข้อความแรก {o['route']} {o['issues']}", o["route"] == "llm_understand" and o["issues"] == ["หัวหน้าสั่งงานเพิ่มทุกวัน | เหนื่อย"])
h2 = h1 + [{"sender": "ai", "content": p} for p in o["reply_parts"]] + H(("user", "แล้วแฟนก็บ่นว่าไม่มีเวลาให้"))
script[:] = [{"new": ["แฟนบ่นว่าไม่มีเวลาให้ | น้อยใจ"], "fix": [], "main": 1, "want": "vent",
              "reply": ["งานก็ล้น แฟนยังบ่นอีก เหมือนโดนกดจากสองทางเลยนะครับ", "แฟนรู้ไหมครับว่าช่วงนี้งานหนักแค่ไหน"]}]
calls.clear()
o = run(h2)
check(f"ข้อความสอง จำเรื่องเก่าและเพิ่มเรื่องใหม่ {o['issues']}", len(o["issues"]) == 2 and o["main_issue"] == 1)
check("prompt บอกประเด็นที่เข้าใจไว้แล้วและเลขข้อใหม่", "ประเด็นที่เข้าใจไว้แล้ว" in calls[0] and "เลข 1" in calls[0])
h3 = h2 + [{"sender": "ai", "content": p} for p in o["reply_parts"]] + H(("user", "ควรทำยังไงดี"))
script[:] = [{"new": ["ขอวิธีจัดการ | อยากได้คำแนะนำ"], "fix": [], "main": 0, "want": "advice",
              "reply": ["เจอทั้งงานและแฟนพร้อมกันคงตันมากเลยครับ",
                        "ลองคุยกับหัวหน้าเรื่องลำดับงานที่ต้องเสร็จก่อน หรือบอกแฟนว่าคืนไหนจะว่างให้เขาเต็มที่ครับ"]}]
o = run(h3)
check(f"ข้อความขอวิธี ไม่เพิ่มคำขอเป็นประเด็น {o['issues']}", len(o["issues"]) == 2)
check("เรียก LLM ครั้งเดียวต่อข้อความ (ไม่มีด่านเรียกซ้ำ)", len(calls) == 2)

print("ผ่านทั้งหมด" if ok else f"ไม่ผ่าน {fails} ข้อ")
raise SystemExit(0 if ok else 1)
