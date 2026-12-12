"""g9.2 โหมดเพื่อน: ถามบ้างไม่ถามบ้าง ไม่เร่งให้เล่า (python -m backend.test_friend)"""
import os
import sys

os.environ.pop("G92_FRIEND", None)
from backend import understand as u  # noqa: E402

fails = []


def check(name, ok):
    print(("✓ " if ok else "✗ ") + name)
    if not ok:
        fails.append(name)


def H(*pairs):
    out = []
    for who, text in pairs:
        out.append({"sender": who, "content": text})
    return out


D = {"parts": [], "topic": None}

# เปิดเฉพาะ Gemini
check("เปิดกับ gemini", u.friend_on("gemini"))
check("ไม่เปิดกับ ollama", not u.friend_on("ollama"))
os.environ["G92_FRIEND"] = "0"
check("G92_FRIEND=0 ปิด", not u.friend_on("gemini"))
os.environ.pop("G92_FRIEND")

# ระบบของ Gemini มีโหมดเพื่อนต่อท้ายเสมอ (ทั้งตอนตัดตัวอย่างและไม่ตัด)
for known, last in ((None, "เหนื่อยมาก"), ((["a | b"], 0), "ไม่ใช่เพื่อน เป็นรุ่นพี่")):
    sysg = u.g8_system("gemini", known, last)
    check(f"ระบบ gemini มีโหมดเพื่อน ({last})", "โหมดเพื่อน" in sysg and sysg.rstrip().endswith(u.FRIEND_TONE.rstrip()))
check("ระบบ ollama ไม่มีโหมดเพื่อน", "โหมดเพื่อน" not in u.g8_system("ollama", None, "เหนื่อยมาก"))

# ถามบ้างไม่ถามบ้าง
h1 = H(("user", "ช่วงนี้เหนื่อยกับการเรียนมาก"))
check("ข้อความแรก -> ถามได้", u.friend_ask(h1, h1[-1]["content"], D))
h2 = H(("user", "ช่วงนี้เหนื่อยกับการเรียนมาก"), ("ai", "เหนื่อยแบบนี้หนักน่าดูเลยนะครับ"),
       ("ai", "ช่วงนี้วิชาไหนกินแรงที่สุดครับ"), ("user", "คณิตศาสตร์ การบ้านเยอะมาก ทำไม่ทันทุกวันเลย"))
check("บอทเพิ่งถาม + ผู้ใช้ตอบเป็นเรื่องเป็นราว -> ไม่ถาม", not u.friend_ask(h2, h2[-1]["content"], D))
check("hint บอกว่าไม่ต้องถาม", "ไม่ต้องถาม" in u.friend_hint(h2, h2[-1]["content"], D))
h3 = h2[:3] + [{"sender": "user", "content": "ไม่รู้"}]
check("ผู้ใช้ตอบสั้น 'ไม่รู้' -> ถามได้", u.friend_ask(h3, "ไม่รู้", D))
h4 = h2[:3] + [{"sender": "user", "content": "แล้วควรทำยังไงดี ทำการบ้านไม่ทันเลย"}]
check("ขอวิธี -> ถามได้", u.friend_ask(h4, h4[-1]["content"], D))
h5 = H(("user", "เหนื่อยมาก"), ("ai", "โหเหนื่อยแบบนี้พักก่อนก็ได้นะครับ"), ("ai", "ค่อยๆ เล่าได้ตามสบายเลยนะครับ"),
       ("user", "งานกลุ่มไม่มีใครช่วยเลย ทำคนเดียวทั้งหมด"))
check("บอทรอบก่อนไม่ได้ถาม -> รอบนี้ถามได้", u.friend_ask(h5, h5[-1]["content"], D))

# ตัดคำถามในรอบที่ไม่ต้องถาม
parts = ["การบ้านคณิตเยอะทุกวันแบบนี้ เหนื่อยจริงๆ ครับ", "คุณทำได้ดีแล้วที่ยังพยายามอยู่", "ปกติทำการบ้านถึงกี่โมงครับ"]
out = u.friend_no_question(parts, h2)
check("ตัดกล่องคำถามออก", not any(u.friend_is_question(p) for p in out) and out[:2] == parts[:2])
only_q = ["ทำการบ้านถึงกี่โมงครับ"]
check("ตัดแล้วไม่เหลือ -> ใช้ของเดิม", u.friend_no_question(only_q, h2) == only_q)
two = ["การบ้านคณิตเยอะทุกวันแบบนี้ เหนื่อยจริงๆ เลยนะครับ คุณเก่งมากที่ยังสู้อยู่", "ปกติทำถึงกี่โมงครับ"]
out2 = u.friend_no_question(two, h2)
check("ตัดคำถามแล้วต่อประโยคเปิดทาง", out2[0] == two[0] and out2[-1] in u.FRIEND_DOOR)
said = h2 + [{"sender": "ai", "content": d} for d in u.FRIEND_DOOR[:1]]
check("ประโยคเปิดทางไม่ซ้ำกับที่เคยพูด", u.friend_no_question(two, said)[-1] == u.FRIEND_DOOR[1])
check("ไม่ตัดประโยคที่มีคำว่า 'อะไร' แต่ไม่ใช่คำถาม",
      u.friend_no_question(["ไม่ต้องรีบเล่าอะไรทั้งหมดนะครับ ผมอยู่ตรงนี้"], h2) == ["ไม่ต้องรีบเล่าอะไรทั้งหมดนะครับ ผมอยู่ตรงนี้"])

# คุยมาหลายรอบแล้ว -> ชวนถามความสมัครใจเรื่องวิธี
long = []
for i in range(4):
    long += [{"sender": "user", "content": f"เรื่องที่ {i} " + "x" * 12}, {"sender": "ai", "content": "ฟังอยู่นะครับ"}]
long = long[:-1]
check("คุยหลายรอบ -> hint ชวนถามว่าอยากลองวิธีไหม", "อยากลองวิธีเล็กๆ" in u.friend_hint(long, long[-1]["content"], D))

mid = ["ทำการบ้านถึงดึกทุกวันเลยเหรอครับ", "คุณพยายามมากจริงๆ นะครับ ผมเห็นเลย"]
check("ไม่ตัดกล่องคำถามที่อยู่กลาง (ตัดเฉพาะท้าย)", u.friend_no_question(mid, h2) == mid)
hp = h2 + [{"sender": "ai", "content": "เก่งมากเลยนะครับที่ยังสู้อยู่"}]
check("คำชมที่เคยใช้ถูกห้ามซ้ำใน hint", "'เก่งมาก'" in u.friend_hint(hp, h2[-1]["content"], D))
check("ยังไม่เคยชม -> ไม่มีรายการห้าม", "ห้ามใช้ซ้ำ" not in u.friend_hint(h1, h1[-1]["content"], D))

hp2 = H(("user", "x"), ("ai", "เก่งมากเลยนะครับที่ยังสู้อยู่"), ("user", "ครูดุต่อหน้าเพื่อน"))
pp = ["โดนดุต่อหน้าเพื่อนคงอายมากเลยนะครับ คุณเก่งมากเลยนะที่ยังผ่านมาได้", "ค่อยๆ เล่าได้ตามสบายเลยนะครับ"]
out3 = u.friend_no_repeat_praise(pp, hp2)
check("ตัดคำชมซ้ำ แต่เก็บส่วนที่ทวนเรื่อง", out3 == ["โดนดุต่อหน้าเพื่อนคงอายมากเลยนะครับ", pp[1]])
check("ยังไม่เคยชม -> ไม่ตัด", u.friend_no_repeat_praise(pp, h1) == pp)
check("กล่องที่เป็นคำชมล้วนถูกตัด", u.friend_no_repeat_praise(["เก่งมากเลยครับ", pp[1]], hp2) == [pp[1]])
check("ตัวอักษรฮีบรูปนถือว่าภาษาอื่น", bool(u.FOREIGN_RE.search("ท่าמกลาง")))

frag = ["ไม่รู้จะหันไปทางไหนดีแบบนี้ คงเคว้งมากคุณเก่งมากแล้วนะ", "ค่อยๆ เล่าได้ตามสบายเลยนะครับ"]
check("ตัดแล้วเหลือประโยคค้าง -> ใช้ของเดิม", u.friend_no_repeat_praise(frag, hp2) == frag)

print(f"{'ผ่านทั้งหมด' if not fails else 'ไม่ผ่าน ' + str(len(fails))}")
sys.exit(1 if fails else 0)
