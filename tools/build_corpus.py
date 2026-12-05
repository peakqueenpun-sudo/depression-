"""v39 Phase 1: รวม "ข้อความที่ผู้พัฒนาอนุมัติแล้ว" ทั้งหมดเป็นคลังคู่ "ผู้ใช้พูดแบบนี้ -> คำตอบที่ดีคือแบบนี้"

ใช้บนคอมผู้พัฒนาเท่านั้น (ไม่ถูกเรียกตอนเซิร์ฟเวอร์ทำงาน) รันที่โฟลเดอร์ simple-python:
    python tools/build_corpus.py

ผลลัพธ์: backend/rag_data/corpus.jsonl (1 บรรทัด = 1 เอกสาร) + รายงานจำนวนเอกสารแยกตามหัวข้อ

รูปแบบเอกสาร
    id, kind, topic, intent, stage, source, approved, use
    user         ประโยคฝั่งผู้ใช้ (ใช้ค้นหา)
    reply_parts  คำตอบที่อนุมัติแล้ว แบ่งเป็นกล่อง (ว่าง = เอกสารนี้ใช้จัดเส้นทางเท่านั้น)
    options      ทางเลือก/คำแนะนำ (ใช้เฉพาะตอนผู้ใช้ขอคำแนะนำ)
    safety       คำเตือนความปลอดภัยของหัวข้อ (ถ้ามี)
use
    index        ใช้ค้นและเป็นคำตอบได้
    route_only   ใช้แค่ "จัดเส้นทาง" (ตัวอย่างวิกฤต: ถ้าคล้ายมาก ห้ามส่งให้ LLM) ห้ามเป็นคำตอบ
    eval_holdout ชุด blind ที่มีป้ายหัวข้อ เก็บไว้ในคลัง แต่ไม่ใส่ index เพราะเป็นชุดวัดผล (ใส่แล้วผลวัดจะสูงเกินจริง)
"""
import collections
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import chatbot, situation, test_encourage, test_situation  # noqa: E402
from backend.ai import FEWSHOT_V25  # noqa: E402
from backend.crisis_examples import __dict__ as _crisis_ns  # noqa: E402
from backend.encourage_bank import BANK  # noqa: E402
from backend.privacy import scrub  # noqa: E402
from backend.rag_engine import _FEWSHOT_TOPIC, _LISTEN_TRIGGERS  # noqa: E402
from backend.scenarios import SCENARIOS, title_for  # noqa: E402
from backend.topic_examples import OVERLAP_EXAMPLES, TOPIC_EXAMPLES  # noqa: E402

OUT = ROOT / "backend" / "rag_data" / "corpus.jsonl"
STAGE_OPEN, STAGE_DEEP, STAGE_SOLVE = "เปิดเรื่อง", "เล่าลึก", "ขอทางออก"
_NORM = re.compile(r"[\s\.,!?\"'()\[\]{}:;/\\\-_~ๆ…“”‘’]+")


def norm(t: str) -> str:
    return _NORM.sub("", (t or "").lower())


def dedupe(xs):
    seen, out = set(), []
    for x in xs:
        x = (x or "").strip()
        k = norm(x)
        if x and k not in seen:
            seen.add(k)
            out.append(x)
    return out


docs = []
privacy_hits = []


_PII_TAGS = ("[เบอร์โทร]", "[อีเมล]", "[ลิงก์]", "[เลขบัตร]", "[บัญชีโซเชียล]")


def has_pii(text: str) -> bool:
    """privacy.scrub ตัดทั้งข้อมูลระบุตัวตนจริง และคำแบบ "โรงเรียน..." / "ชื่อ..." (ตัดเกินเพื่อความปลอดภัยตอนส่ง Gemini)
    ในคลังที่ผู้พัฒนาเขียนเอง นับเฉพาะเบอร์ อีเมล ลิงก์ เลขบัตร บัญชีโซเชียล ว่าเป็นข้อมูลส่วนตัว"""
    out = scrub(text)
    hits = [t for t in _PII_TAGS if t in out and t not in text]
    if hits == ["[บัญชีโซเชียล]"]:  # "กลุ่มไลน์ของแก๊ง" ไม่ใช่ไอดี ต้องมีตัวอักษรอังกฤษ/ตัวเลขแบบไอดีจริง
        return bool(re.search(r"(?i)(line|ไลน์|ig|ไอจี|instagram|tiktok)\s*(id)?\s*[:：]?\s*@?[a-z0-9._\-]{3,}", text))
    return bool(hits)


def add(doc_id, kind, topic, intent, stage, source, user, reply_parts=(), options=(), safety="", use="index", kw=()):
    user = dedupe(user)
    clean_user = []
    for u in user:
        if has_pii(u):  # มีข้อมูลที่ระบุตัวตนได้ (เบอร์ อีเมล ลิงก์ ฯลฯ) -> ไม่เอาเข้าคลัง
            privacy_hits.append((doc_id, u))
            continue
        clean_user.append(u)
    for p in list(reply_parts) + list(options):
        if has_pii(p):
            privacy_hits.append((doc_id, p))
    if not clean_user:
        return
    docs.append({"id": doc_id, "kind": kind, "topic": topic, "intent": intent, "stage": stage, "source": source,
                 "approved": True, "use": use, "user": clean_user, "reply_parts": [p for p in reply_parts if p],
                 "options": list(options), "safety": safety or "", "kw": list(kw)})


# 1) KNOWLEDGE ทุกหัวข้อ (chatbot.py) + ประโยคตัวอย่าง (topic_examples.py, scenarios.py)
overlap_by_topic = collections.defaultdict(list)
for item in OVERLAP_EXAMPLES:
    text, prim = item[0], item[1]
    overlap_by_topic[prim].append(text)
for topic, kb in chatbot.KNOWLEDGE.items():
    users = list(TOPIC_EXAMPLES.get(topic, [])) + [t for tp, _ti, t in SCENARIOS if tp == topic] + overlap_by_topic.get(topic, [])
    if not users:
        users = [title_for(topic)]
    # คำสำคัญที่ระบบกฎใช้จับหัวข้อ (KNOWLEDGE[...]["kw"] น้ำหนัก >= 3) = วลีที่คนพิมพ์บ่อยที่สุด เช่น "นอนไม่หลับ"
    # ใส่เป็นประโยคฝั่งผู้ใช้ของเอกสารเปิดเรื่อง/เล่าลึก (ไม่ใส่ในเอกสารคำแนะนำ)
    kws = [k for k, w in kb.get("kw", {}).items() if w >= 3 and len(k) >= 4 and k not in users]
    feel, worth, qs = kb.get("feel", []), kb.get("worth", []), kb.get("questions", [])
    n = max(len(feel), 1)
    for i in range(n):  # เปิดเรื่อง: สะท้อนความรู้สึก + ปกป้องคุณค่า + คำถามปลายเปิด
        parts = [feel[i] if feel else "", worth[i % len(worth)] if worth else "", qs[i % len(qs)] if qs else ""]
        add(f"topic:{topic}:open:{i}", "topic", topic, "vent", STAGE_OPEN, f"chatbot.KNOWLEDGE[{topic}] feel/worth/questions",
            users, parts, safety=kb.get("safety", ""), kw=kws)
    for i, q in enumerate(qs):  # เล่าลึก: ถามต่อ
        add(f"topic:{topic}:deep:{i}", "topic", topic, "clarify", STAGE_DEEP, f"chatbot.KNOWLEDGE[{topic}] questions",
            users, [worth[i % len(worth)] if worth else "", q], kw=kws)
    opts = kb.get("options", [])
    if opts:  # ขอทางออก: ทางเลือกในคลัง (ส่งเฉพาะตอนผู้ใช้ขอคำแนะนำ)
        add(f"topic:{topic}:advice", "topic", topic, "advice", STAGE_SOLVE, f"chatbot.KNOWLEDGE[{topic}] options",
            [u + " ควรทำยังไงดี" for u in users[:6]] + users, [feel[0] if feel else ""], options=opts, safety=kb.get("safety", ""))

# 2) situation.py: โครงงาน (P) + ครอบครัว (F) + ถามเนื้อหาเฉพาะ (CONTENT_*)
#    ฝั่งผู้ใช้ = ประโยคในชุดทดสอบ test_situation (จับคู่ตาม intent ที่คาดหวัง)
sit_users = collections.defaultdict(list)
for _name, steps in test_situation.S:
    for text, rule in steps:
        if rule.get("intent"):
            sit_users[rule["intent"]].append(text)
for key, d in situation.P.items():
    users = sit_users.get(f"project_{key}", []) + [f"โครงงาน{key}"]
    add(f"situation:P:{key}", "situation", "project", "vent", STAGE_OPEN, f"situation.P[{key}] tail/ask", users,
        [d.get("tail", [""])[0], d.get("ask", [""])[0]])
    if len(d.get("tail", [])) > 1:
        add(f"situation:P:{key}:2", "situation", "project", "vent", STAGE_DEEP, f"situation.P[{key}] tail/ask",
            users, [d["tail"][1], d.get("ask", ["", ""])[min(1, len(d.get("ask", [""])) - 1)]])
    if d.get("advice"):
        add(f"situation:P:{key}:advice", "situation", "project", "advice", STAGE_SOLVE, f"situation.P[{key}] advice",
            [u + " ควรทำยังไงดี" for u in users], [], options=d["advice"])
fam_intent = {k: f"family_{k}" for k in situation.F}
fam_intent["blamed_lazy"] = "family_blamed"
for key, variants in situation.F.items():
    users = sit_users.get(fam_intent[key], [])
    if not users:
        continue
    for i, (a, b) in enumerate(variants):
        if "{" in a:  # มีช่องเติมชื่อ (เช่น {who}) ใส่ค่ากลางไว้
            a = a.replace("{who}", "พี่น้อง")
        add(f"situation:F:{key}:{i}", "situation", "family", "vent", STAGE_OPEN if i == 0 else STAGE_DEEP,
            f"situation.F[{key}]", users, [a, b])
add("situation:content", "situation", "project", "content_unsure", STAGE_OPEN, "situation.CONTENT_FIRST/SECOND/THIRD",
    sit_users.get("project_content_unsure", []), [situation.CONTENT_FIRST[0], situation.CONTENT_SECOND[0], situation.CONTENT_THIRD[0]])

# 3) encourage_bank.py: เพื่อนชวนระบาย (ฝั่งผู้ใช้ = คำใน rag_engine._LISTEN_TRIGGERS + test_encourage.DETECT)
enc_users = collections.defaultdict(list)
for text, moment in test_encourage.DETECT:
    enc_users[moment].append(text)
for cat, trig in _LISTEN_TRIGGERS.items():
    enc_users[cat] += trig
for cat, lines in BANK.items():
    base = cat.split(":")[0]
    users = enc_users.get(cat) or enc_users.get(base) or []
    if ":" in cat:  # topic_open:ที่บ้าน / reflect_feeling:เหนื่อย ... สร้างฝั่งผู้ใช้จากชื่อหมวด (ยังเป็นคำของระบบ ไม่ใช่ AI แต่ง)
        word = cat.split(":", 1)[1]
        users = users + ([f"{word}แหละ", f"ก็{word}"] if base in ("topic_open", "recall_area") else [f"รู้สึก{word}", f"{word}มาก"])
    if not users:
        continue  # หมวดที่ใช้ต่อท้ายจังหวะอื่น (เช่น *_follow) ไม่มีฝั่งผู้ใช้ของตัวเอง
    for i in range(0, len(lines), 2):  # เอกสารละ 1-2 ประโยค (ให้ LLM มีตัวเลือก)
        add(f"listen:{cat}:{i // 2}", "listen", None, "listen", STAGE_OPEN, f"encourage_bank.BANK[{cat}]", users, lines[i:i + 2])

# 4) FEWSHOT_V25 (ai.py): ตัวอย่างบทสนทนาที่ผู้พัฒนาอนุมัติ แยกเป็นคู่ผู้ใช้ -> คำตอบ
_NOTE = re.compile(r"\s*\((ห้าม|ใช้|เป็นกลาง|เนื้อหา|ผู้ใช้)[^)]*\)\s*")
for name, text in FEWSHOT_V25.items():
    lines = [ln for ln in text.split("\n") if ln.strip()]
    for i in range(0, len(lines) - 1, 2):
        u, b = lines[i], lines[i + 1]
        if not (u.startswith("ผู้ใช้") and b.startswith("ตอบ")):
            continue
        u = re.sub(r"^ผู้ใช้[^:]*:\s*", "", u)
        b = _NOTE.sub(" ", re.sub(r"^ตอบ:\s*", "", b)).strip()
        parts = [p.strip() for p in b.split(" / ") if p.strip() and "..." not in p]
        stage = STAGE_OPEN if i == 0 else STAGE_DEEP
        intent = "advice" if any(w in b for w in ("อย่างแรก", "ลองประโยคนี้")) else "vent"
        add(f"fewshot:{name}:{i // 2}", "fewshot", _FEWSHOT_TOPIC.get(name), intent, stage, f"ai.FEWSHOT_V25[{name}]", [u], parts)

# 5) ตัวอย่างวิกฤต (crisis_examples.py): จัดเส้นทางเท่านั้น ห้ามเป็นคำตอบ
for k, v in _crisis_ns.items():
    if k.isupper() and isinstance(v, (list, tuple)) and v and all(isinstance(x, str) for x in v):
        add(f"crisis:{k}", "crisis_route", None, "crisis", None, f"crisis_examples.{k}", list(v), use="route_only")
    elif k.isupper() and isinstance(v, dict):
        for lab, xs in v.items():
            if isinstance(xs, (list, tuple)) and xs and all(isinstance(x, str) for x in xs):
                add(f"crisis:{k}:{lab}", "crisis_route", None, f"crisis_{lab}".lower(), None, f"crisis_examples.{k}[{lab}]",
                    list(xs), use="route_only")

# 6) ชุด blind ที่มีป้ายหัวข้อ: เก็บเป็นฝั่งผู้ใช้ แต่ไม่ใส่ index (เป็นชุดวัดผล)
DATA = ROOT / "backend" / "eval_data"
for fname, col in (("blind_topic.csv", "label"), ("blind_overlap.csv", "primary"), ("blind_multiturn.csv", "final_topic")):
    with open(DATA / fname, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    by = collections.defaultdict(list)
    for r in rows:
        by[r[col]].append(r.get("text") or r.get("turns", "").replace(" || ", " "))
    for lab, xs in by.items():
        add(f"holdout:{fname}:{lab}", "holdout", lab, None, None, f"eval_data/{fname}", xs, use="eval_holdout")

# 7) v43 คลังบทให้คำปรึกษา 10 หัวข้อของผู้พัฒนา (backend/counsel_data) 89 สถานการณ์ย่อย
#    เอกสารละ 1 คำตอบ: เพิ่งเล่า (หลายแบบ) / เล่าลึก / ขอทางออก (มี options)
from backend.counsel_data import ALL_ITEMS as _COUNSEL  # noqa: E402

for it in _COUNSEL:
    for stage, intent, st in (("open", "vent", STAGE_OPEN), ("deep", "clarify", STAGE_DEEP), ("solve", "advice", STAGE_SOLVE)):
        users = list(it["user"]) if stage != "solve" else [u + " ควรทำยังไงดี" for u in it["user"]] + list(it["user"])
        for i, parts in enumerate(it[stage]):
            add(f"counsel:{it['id']}:{stage}:{i}", "counsel", it["topic"], intent, st, f"counsel_data g{it['group']} {it['id']}",
                users, parts, options=it["options"] if stage == "solve" else (), safety=it["safety"], kw=it["kw"])


def main():
    # ตัดเอกสารซ้ำ (คำตอบเหมือนกันทุกตัวอักษร + ฝั่งผู้ใช้เหมือนกัน)
    seen, final = set(), []
    for d in docs:
        k = (d["kind"], d["topic"], d["intent"], tuple(norm(p) for p in d["reply_parts"]), tuple(norm(o) for o in d["options"]))
        if k in seen:
            continue
        seen.add(k)
        final.append(d)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for d in final:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    idx = [d for d in final if d["use"] == "index"]
    by_kind = collections.Counter(d["kind"] for d in final)
    by_use = collections.Counter(d["use"] for d in final)
    users = sum(len(d["user"]) for d in idx)
    print(f"เขียน {OUT.relative_to(ROOT)}: {len(final)} เอกสาร ({dict(by_use)}) ชนิด {dict(by_kind)}")
    print(f"ใน index: {len(idx)} เอกสาร, ประโยคฝั่งผู้ใช้ {users}, ขนาดไฟล์ {OUT.stat().st_size / 1024:.0f} KB")
    per_topic = collections.Counter(d["topic"] for d in idx if d["kind"] == "topic")
    users_topic = collections.Counter()
    for d in idx:
        if d["kind"] == "topic":
            users_topic[d["topic"]] = max(users_topic[d["topic"]], len(d["user"]))
    thin = sorted(t for t in chatbot.KNOWLEDGE if users_topic.get(t, 0) < 5)
    print(f"หัวข้อ KNOWLEDGE {len(chatbot.KNOWLEDGE)} หัวข้อ, เอกสารต่อหัวข้อ เฉลี่ย {sum(per_topic.values()) / max(len(per_topic), 1):.1f}")
    print(f"หัวข้อที่ประโยคตัวอย่างฝั่งผู้ใช้น้อย (< 5): {len(thin)} -> {thin}")
    print(f"ข้อความที่มีข้อมูลระบุตัวตน (ตัดออก): {len(privacy_hits)} {privacy_hits[:5]}")
    return final, thin


if __name__ == "__main__":
    main()
