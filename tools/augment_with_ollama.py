"""v39 Phase 2: ให้ LLM บน Ollama (คอมผู้พัฒนา) เขียน "ประโยคฝั่งผู้ใช้" แบบใหม่จากประโยคเดิมในคลัง

ห้ามสร้างคำตอบฝั่งบอท: ฝั่งบอทยังใช้ข้อความที่ผู้พัฒนาอนุมัติแล้วเท่านั้น (corpus.jsonl)
รันที่โฟลเดอร์ simple-python (ทำต่อจากที่ค้างได้ เพราะเก็บผลแต่ละชุดไว้ใน tools/cache/augment_cache.jsonl):
    python tools/augment_with_ollama.py                 ขยายทุกประโยค (Ollama ต้องเปิดอยู่)
    python tools/augment_with_ollama.py --limit 30      ลองแค่ 30 ประโยค
    python tools/augment_with_ollama.py --filter-only   ไม่เรียก Ollama กรองผลจาก cache ใหม่อย่างเดียว

ตัวกรองอัตโนมัติ (ไม่ผ่านข้อใดข้อหนึ่ง = ทิ้ง)
  1) crisis.assess ระดับความเสี่ยงต้องเท่ากับประโยคต้นฉบับ
  2) หัวข้อที่ระบบกฎจับได้ ต้องไม่หลุดไปหัวข้ออื่นชัดเจน (จับไม่ได้ = เก็บไว้ เพราะนี่คือจุดที่ RAG ช่วย)
  3) ตัดประโยคซ้ำหรือใกล้ซ้ำ (เทียบกับประโยคเดิมในคลังและกันเอง)
ผลลัพธ์
  backend/rag_data/augmented.jsonl   ประโยคที่ผ่าน (generated_by, review: pending)
  tools/review/augmented_sample.csv  สุ่ม 100 แถวให้ผู้พัฒนาตรวจ (กรอกคอลัมน์ ok = y/n)
  tools/review/augmented_rejected.csv  ประโยคที่ถูกตัด พร้อมเหตุผล
"""
import argparse
import contextlib
import csv
import hashlib
import io
import json
import math
import os
import random
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.chatbot import detect_topic_info  # noqa: E402
from backend.crisis import assess  # noqa: E402
from backend.nlp import features  # noqa: E402

CORPUS = ROOT / "backend" / "rag_data" / "corpus.jsonl"
OUT = ROOT / "backend" / "rag_data" / "augmented.jsonl"
CACHE = ROOT / "tools" / "cache" / "augment_cache.jsonl"
REVIEW = ROOT / "tools" / "review"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODEL = os.environ.get("OLLAMA_AUGMENT_MODEL", "gemma4:26b")
BATCH = 6
STYLES = ["slang", "typo", "short", "indirect", "mixed_en", "vague"]
# หมายเหตุ: "ไม่เว้นวรรค" รวมไว้ในแบบ typo เพราะการค้นแบบชิ้นตัวอักษร (nlp.features) ไม่สนช่องว่างอยู่แล้ว ประโยคที่ต่างแค่ช่องว่างจะโดนตัดเป็นตัวซ้ำ
NEAR_DUP = 0.88

PROMPT = """เขียนประโยคใหม่ฝั่ง "ผู้ใช้" (วัยรุ่นไทยที่พิมพ์คุยกับแชทบอทรับฟัง) จากประโยคต้นฉบับแต่ละข้อ ข้อละ 6 แบบ
กติกา: ความหมาย เรื่องที่เล่า และระดับความรุนแรงต้องเท่าเดิมทุกอย่าง ห้ามเพิ่มเรื่องใหม่ ห้ามเพิ่มความคิดทำร้ายตัวเองหรืออยากตาย ห้ามลดความรุนแรง
ห้ามใส่ชื่อคน ชื่อโรงเรียน เบอร์โทร
แบบที่ต้องมี: slang (ภาษาวัยรุ่น), typo (พิมพ์ผิดแบบคนรีบ และไม่เว้นวรรค), short (สั้นมาก แต่ยังรู้ว่าเรื่องอะไร),
indirect (เล่าอ้อมๆ ไม่ใช้คำเดิม), mixed_en (ผสมคำอังกฤษ), vague (พิมพ์ลอยๆ แบบคนไม่ค่อยอยากเล่า)
ตอบ JSON เท่านั้น: {"items":[{"src":1,"variants":[{"style":"slang","text":"..."}]}]}
ต้นฉบับ:
"""


def ollama_json(prompt: str, temperature: float = 0.7, timeout: int = 900) -> dict:
    body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False, "format": "json",
                       "think": False, "keep_alive": "30m", "options": {"temperature": temperature, "num_ctx": 4096}}).encode()
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=body, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(json.loads(r.read())["message"]["content"])


def key(text: str) -> str:
    return hashlib.sha1(f"{MODEL}|{text}".encode("utf-8")).hexdigest()[:16]


def load_cache() -> dict:
    c = {}
    if CACHE.exists():
        for line in open(CACHE, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                c[r["key"]] = r
    return c


def sources() -> dict:
    """ประโยคฝั่งผู้ใช้ทั้งหมดใน index -> รายการเอกสารที่มีประโยคนี้"""
    src = defaultdict(list)
    for line in open(CORPUS, encoding="utf-8"):
        d = json.loads(line)
        if d["use"] != "index":
            continue
        for u in d["user"]:
            if len(u) >= 4:
                src[u].append({"id": d["id"], "kind": d["kind"], "topic": d["topic"]})
    return src


def generate(src: dict, limit: int) -> None:
    cache = load_cache()
    # เรียงแบบวนทีละเอกสาร (round-robin) ถ้าหยุดกลางทาง ทุกหัวข้อจะได้ประโยคใหม่ใกล้ๆ กัน ไม่ใช่หัวข้อแรกๆ ได้หมด
    by_doc = defaultdict(list)
    for s, ds in src.items():
        by_doc[ds[0]["id"].rsplit(":", 1)[0]].append(s)
    order, rank = [], 0
    while len(order) < len(src):
        for d in by_doc.values():
            if rank < len(d):
                order.append(d[rank])
        rank += 1
    todo = [s for s in order if key(s) not in cache]
    if limit:
        todo = todo[:limit]
    print(f"ประโยคต้นฉบับ {len(src)} | ทำแล้ว {len(src) - len([s for s in src if key(s) not in cache])} | รอบนี้ {len(todo)} (โมเดล {MODEL})")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for i in range(0, len(todo), BATCH):
        if (ROOT / "tools" / "PAUSE").exists():
            print("เจอไฟล์ tools/PAUSE หยุดชั่วคราว (ลบไฟล์แล้วรันใหม่จะทำต่อ)")
            return
        chunk = todo[i:i + BATCH]
        prompt = PROMPT + "\n".join(f"{j + 1}) {s}" for j, s in enumerate(chunk))
        try:
            data = ollama_json(prompt)
        except Exception as err:  # noqa: BLE001
            print(f"  ชุด {i // BATCH} เรียก Ollama ไม่สำเร็จ: {err}")
            continue
        got = {}
        for item in data.get("items", []):
            try:
                j = int(item.get("src")) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= j < len(chunk):
                got[j] = [v for v in item.get("variants", []) if isinstance(v, dict) and isinstance(v.get("text"), str)]
        with open(CACHE, "a", encoding="utf-8") as f:
            for j, s in enumerate(chunk):
                if j in got:
                    f.write(json.dumps({"key": key(s), "src": s, "model": MODEL, "variants": got[j]}, ensure_ascii=False) + "\n")
        done = i + len(chunk)
        rate = done / max(time.time() - t0, 1)
        print(f"  {done}/{len(todo)} ประโยค ({rate * 60:.1f}/นาที, เหลือ ~{(len(todo) - done) / max(rate, 1e-9) / 60:.0f} นาที)", flush=True)


def _vec(t):
    f = features(t)
    n = math.sqrt(sum(v * v for v in f.values())) or 1.0
    return {g: v / n for g, v in f.items()}


def _cos(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(g, 0.0) for g, v in a.items())


def _topic(text):
    with contextlib.redirect_stdout(io.StringIO()):
        return detect_topic_info([{"sender": "user", "content": text}])


def filter_all(src: dict) -> None:
    cache = load_cache()
    originals = list(src)
    orig_vecs = [_vec(s) for s in originals]
    # ดัชนีกลับแบบหยาบสำหรับหาประโยคใกล้ซ้ำเร็วขึ้น: เทียบเฉพาะประโยคที่มี n-gram ร่วมกัน
    kept, rejected = [], []
    kept_vecs = []
    for s in originals:
        c = cache.get(key(s))
        if not c:
            continue
        docs = src[s]
        a0 = assess(s, [], allow_check_in=False)
        topics = {d["topic"] for d in docs if d["kind"] == "topic" and d["topic"]}
        src_info = _topic(s)
        for v in c["variants"]:
            text = " ".join(v["text"].split())
            why = None
            if len(text) < 2 or len(text) > 300:
                why = "ยาว/สั้นผิดปกติ"
            if not why:
                a1 = assess(text, [], allow_check_in=False)
                if a1["level"] != a0["level"] or bool(a1["abuse"]) != bool(a0["abuse"]):
                    why = f"ระดับความเสี่ยงเปลี่ยน {a0['level']}->{a1['level']}"
            if not why:
                info = _topic(text)
                t = info["topic"]
                allowed = topics | {src_info["topic"]} | {None}
                if topics and t not in allowed and (info.get("confidence") or 0) >= 0.5:
                    why = f"หัวข้อหลุด {sorted(x for x in topics if x)}->{t}"
                elif not topics and t and src_info["topic"] is None and (info.get("kw_score") or 0) >= 4:
                    why = f"ประโยคชวนระบายกลายเป็นหัวข้อ {t}"
            if not why:
                vec = _vec(text)
                if any(_cos(vec, o) >= NEAR_DUP for o in [orig_vecs[originals.index(s)]]) or \
                        any(_cos(vec, k) >= NEAR_DUP for k in kept_vecs[-400:]):
                    why = "ซ้ำ/ใกล้ซ้ำ"
            row = {"text": text, "style": v.get("style"), "source_text": s, "doc_ids": [d["id"] for d in docs],
                   "topics": sorted(t for t in topics if t), "generated_by": f"ollama:{c['model']}", "review": "pending"}
            if why:
                rejected.append({**row, "reason": why})
            else:
                kept.append(row)
                kept_vecs.append(vec)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    REVIEW.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(39)
    sample = rnd.sample(kept, min(100, len(kept)))
    with open(REVIEW / "augmented_sample.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["text", "source_text", "topics", "style", "ok (y/n)", "note"])
        for r in sample:
            w.writerow([r["text"], r["source_text"], " ".join(r["topics"]), r["style"], "", ""])
    with open(REVIEW / "augmented_rejected.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["reason", "text", "source_text"])
        for r in rejected:
            w.writerow([r["reason"], r["text"], r["source_text"]])
    total = len(kept) + len(rejected)
    reasons = Counter(r["reason"].split(" ")[0] for r in rejected)
    print(f"สร้างทั้งหมด {total} ประโยค | ผ่าน {len(kept)} ({len(kept) / max(total, 1):.0%}) | ตัด {len(rejected)} {dict(reasons)}")
    print(f"แยกตามแบบ: {dict(Counter(r['style'] for r in kept))}")
    print(f"เขียน {OUT.relative_to(ROOT)} และ {REVIEW.relative_to(ROOT)}/augmented_sample.csv (สุ่ม {len(sample)} แถวให้คนตรวจ)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--filter-only", action="store_true")
    a = ap.parse_args()
    src = sources()
    if not a.filter_only:
        generate(src, a.limit)
    filter_all(src)


if __name__ == "__main__":
    main()
