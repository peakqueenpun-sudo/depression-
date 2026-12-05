"""ดูคำตอบจริงของบอทในบทสนทนาแบบ "ไม่อยากได้คำแนะนำ แค่อยากระบาย" (v32) — รัน: python -m backend.probe_noadvice"""
import sys, contextlib, io
from backend.chatbot import build_reply
from backend.crisis import assess, detect_sentiment


def run(turns):
    h, prev = [], []
    for u in turns:
        a = assess(u, prev, age_group="unknown", allow_check_in=True)
        s = "crisis" if a["reply_kind"] else detect_sentiment(u)
        h.append({"sender": "user", "content": u})
        used = {m["content"] for m in h if m["sender"] == "ai"}
        with contextlib.redirect_stdout(io.StringIO()):
            r = build_reply(h, s, used, None, a)
        print(f"U: {u}\n   [{r['intent']}] " + " | ".join(r["parts"]))
        for p in r["parts"]:
            h.append({"sender": "ai", "content": p})
        prev.append(u)
    print("-" * 40)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run(["ช่วงนี้เครียดๆ", "ก็แค่เรื่องทั่วไปอ่ะ", "ไม่รู้ดิ เรื่องมันเยอะอ่ะ", "ไม่อยากฟังคำแนะนำอ่ะ แค่อยากระบายเฉยๆ",
         "บอกว่าไม่อยากฟังคำแนะนำไง พิมพ์มาซะยาวเลย"])
    run(["ไม่ต้องแนะนำนะ แค่อยากมีคนฟัง"])
    run(["ไม่ได้อยากได้คำแนะนำ"])
    run(["แนะนำหน่อย", "ไม่อยากได้คำแนะนำ แค่อยากบ่น"])
    run(["ไม่อยากได้คำแนะนำนะ", "เรื่องเรียนอ่ะ งานเยอะมาก ส่งไม่ทันสักวิชา", "ครูก็ไม่เข้าใจ", "เหนื่อยมาก"])
    run(["ไม่อยากเรียนวิธีนี้อ่ะ ครูสอนไม่รู้เรื่อง"])
    run(["ไม่ต้องหาทางออกแล้ว ไม่อยากอยู่แล้ว"])
    run(["ขอคำแนะนำหน่อย เครียดเรื่องสอบ"])
