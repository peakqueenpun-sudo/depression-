"""v43 ตรวจคลังบทให้คำปรึกษา (backend/counsel_data) แล้วส่งออกเป็นเอกสารให้ผู้พัฒนาตรวจ

รันที่โฟลเดอร์ simple-python:
    python tools/check_counsel.py            ตรวจอย่างเดียว
    python tools/check_counsel.py --export   ตรวจ + เขียน counsel_bank.md และ counsel_bank.jsonl

สิ่งที่ตรวจ
    1. ครบทุกช่อง, id ไม่ซ้ำ, จำนวนสถานการณ์ย่อยตรงกับเอกสารผู้พัฒนา
    2. topic มีอยู่จริงใน chatbot.KNOWLEDGE
    3. ไม่มีกล่องข้อความซ้ำกันทั้งคลัง และไม่มีคำขึ้นต้นที่ใช้ซ้ำเกินเกณฑ์ (ไม่ให้ตอบซ้ำๆ)
    4. ไม่มีคำแบบสั่งสอนที่ select_adapt.PREACHY กรองทิ้ง
    5. คำตอบตอนขอทางออกต้องมี options อย่างน้อย 3 ข้อ
    6. ทุกคำตอบปิดท้ายด้วยคำถามหนึ่งข้อ (ชวนคุยต่อ ไม่ใช่จบบทสนทนา)
"""
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import chatbot  # noqa: E402
from backend.counsel_data import ALL_ITEMS, GROUPS  # noqa: E402
from backend.select_adapt import PREACHY  # noqa: E402

EXPECTED = {1: 8, 2: 9, 3: 8, 4: 9, 5: 9, 6: 9, 7: 9, 8: 9, 9: 9, 10: 10}
FIELDS = ("id", "group", "topic", "title", "user", "kw", "open", "deep", "solve", "options", "safety")
OPENING_LEN = 8          # ตัวอักษรขึ้นต้นที่ใช้ดูว่าเปิดประโยคซ้ำกันไหม
OPENING_MAX = 8          # คำขึ้นต้นเดียวกันใช้ได้ไม่เกินกี่กล่องทั้งคลัง
OPENING_MAX_GROUP = 1    # ในหัวข้อใหญ่เดียวกัน (คุยเรื่องใกล้กัน) ห้ามขึ้นต้นซ้ำ
QUESTION = re.compile(r"(ไหม|อะไร|ยังไง|อย่างไร|แค่ไหน|เท่าไหร่|กี่|ใคร|ไหน|เมื่อไหร่|หรือเปล่า|หรือยัง|มั้ย|บ้าง|หรือ|\?)")


def replies(it):
    for stage in ("open", "deep", "solve"):
        for i, parts in enumerate(it[stage]):
            yield stage, i, parts


def check():
    errors, warns = [], []
    ids = collections.Counter(it.get("id") for it in ALL_ITEMS)
    errors += [f"id ซ้ำ: {k}" for k, n in ids.items() if n > 1]
    per_group = collections.Counter(it["group"] for it in ALL_ITEMS)
    for g, n in EXPECTED.items():
        if per_group[g] != n:
            errors.append(f"หัวข้อ {g}: มี {per_group[g]} สถานการณ์ ควรมี {n}")
    part_seen = collections.defaultdict(list)
    openings = collections.defaultdict(list)
    for it in ALL_ITEMS:
        miss = [f for f in FIELDS if f not in it]
        if miss:
            errors.append(f"{it.get('id')}: ขาดช่อง {miss}")
            continue
        if it["topic"] not in chatbot.KNOWLEDGE:
            errors.append(f"{it['id']}: topic '{it['topic']}' ไม่มีใน chatbot.KNOWLEDGE")
        if len(it["user"]) < 4:
            errors.append(f"{it['id']}: ประโยคผู้ใช้น้อยกว่า 4")
        if len(it["open"]) < 2 or not it["deep"] or not it["solve"]:
            errors.append(f"{it['id']}: open ต้อง >= 2 แบบ, deep/solve >= 1 แบบ")
        if len(it["options"]) < 3:
            errors.append(f"{it['id']}: options น้อยกว่า 3")
        for stage, i, parts in replies(it):
            if not 1 <= len(parts) <= 3:
                errors.append(f"{it['id']}.{stage}[{i}]: ต้องมี 1-3 กล่อง")
            if not QUESTION.search(parts[-1]):
                warns.append(f"{it['id']}.{stage}[{i}]: กล่องสุดท้ายไม่ได้ถามต่อ")
            # กล่องแรกคือสิ่งที่ผู้ใช้เห็นก่อน ถ้าขึ้นต้นเหมือนกันบ่อยจะรู้สึกว่าบอทตอบซ้ำ
            openings[parts[0][:OPENING_LEN]].append((it["group"], f"{it['id']}.{stage}[{i}]"))
            for p in parts:
                part_seen[p].append(f"{it['id']}.{stage}[{i}]")
                for w in PREACHY:
                    if w in p:
                        errors.append(f"{it['id']}.{stage}[{i}]: มีคำสั่งสอน '{w}' (ระบบจะกรองทิ้ง)")
    errors += [f"กล่องซ้ำ: {where} -> {p[:40]}..." for p, where in part_seen.items() if len(where) > 1]
    for op, where in openings.items():
        if len(where) > OPENING_MAX:
            warns.append(f"คำขึ้นต้น '{op}' ใช้ {len(where)} กล่องทั้งคลัง")
        by_g = collections.Counter(g for g, _ in where)
        for g, n in by_g.items():
            if n > OPENING_MAX_GROUP:
                warns.append(f"หัวข้อ {g}: ขึ้นต้นด้วย '{op}' {n} กล่อง {sorted(i for gg, i in where if gg == g)}")
    return errors, warns


def export():
    md = ["# คลังบทให้คำปรึกษา 10 หัวข้อ (v43)", "",
          "แต่ละสถานการณ์มี: ประโยคที่ผู้ใช้อาจพิมพ์ / คำตอบตอนเพิ่งเล่า (หลายแบบ สลับกันใช้) / "
          "คำตอบตอนเล่าลึก / คำตอบตอนขอทางออก / ทางเลือกที่ทำได้จริง", ""]
    rows = []
    for g, name in GROUPS.items():
        items = [it for it in ALL_ITEMS if it["group"] == g]
        md += [f"## {g}. {name}", ""]
        for n, it in enumerate(items, 1):
            md += [f"### {g}.{n} {it['title']}", f"`{it['id']}` · หัวข้อในระบบ `{it['topic']}`", "",
                   "**ผู้ใช้อาจพิมพ์**", ""] + [f"- {u}" for u in it["user"]] + [""]
            for stage, label in (("open", "ตอนเพิ่งเล่า"), ("deep", "ตอนเล่าลึก"), ("solve", "ตอนขอทางออก")):
                for i, parts in enumerate(it[stage], 1):
                    tag = f" แบบที่ {i}" if len(it[stage]) > 1 else ""
                    md += [f"**{label}{tag}**", ""] + [x for p in parts for x in (f"> {p}", "")]
            md += ["**ทางเลือก**", ""] + [f"{k}. {o}" for k, o in enumerate(it["options"], 1)] + [""]
            if it["safety"]:
                md += [f"**ความปลอดภัย:** {it['safety']}", ""]
            for stage, intent, st in (("open", "vent", "เปิดเรื่อง"), ("deep", "clarify", "เล่าลึก"),
                                      ("solve", "advice", "ขอทางออก")):
                for i, parts in enumerate(it[stage]):
                    rows.append({"id": f"counsel:{it['id']}:{stage}:{i}", "kind": "counsel", "topic": it["topic"],
                                 "intent": intent, "stage": st, "source": f"counsel_data g{g} {it['id']}",
                                 "approved": True, "use": "index", "user": it["user"], "reply_parts": parts,
                                 "options": it["options"] if stage == "solve" else [], "safety": it["safety"],
                                 "kw": it["kw"], "group": g, "title": it["title"]})
    out = ROOT / "backend" / "counsel_data"
    (out / "counsel_bank.md").write_text("\n".join(md), encoding="utf-8")
    with open(out / "counsel_bank.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"เขียน counsel_bank.md และ counsel_bank.jsonl ({len(rows)} เอกสาร)")


if __name__ == "__main__":
    errs, warns = check()
    n_rep = sum(len(it[s]) for it in ALL_ITEMS for s in ("open", "deep", "solve"))
    print(f"สถานการณ์ {len(ALL_ITEMS)} / ประโยคผู้ใช้ {sum(len(it['user']) for it in ALL_ITEMS)} / คำตอบ {n_rep}")
    for w in warns:
        print("เตือน:", w)
    for e in errs:
        print("ผิด:", e)
    if "--export" in sys.argv and not errs:
        export()
    sys.exit(1 if errs else 0)
