"""v39 Phase 3: สร้างไฟล์ index ของ RAG ล่วงหน้า (เซิร์ฟเวอร์แค่โหลดไฟล์ ไม่ต้องคำนวณตอนเปิด)

รันที่โฟลเดอร์ simple-python หลัง build_corpus.py (และ augment_with_ollama.py ถ้ามี):
    python tools/build_index.py                       ชั้นที่ 1 (TF-IDF ชิ้นตัวอักษรไทย) อย่างเดียว
    python tools/build_index.py --embed ollama        + ชั้นที่ 2 เวกเตอร์จาก Ollama (OLLAMA_EMBED_MODEL, ค่าเริ่มต้น bge-m3)
    python tools/build_index.py --embed gemini        + ชั้นที่ 2 เวกเตอร์จาก Gemini embedding API (ต้องมี GEMINI_API_KEY)
    python tools/build_index.py --no-augmented        ไม่ใช้ประโยคที่ Ollama ขยาย (ใช้แค่ประโยคที่ผู้พัฒนาเขียน)

ผลลัพธ์ใน backend/rag_data/
    index_v39.json         เอกสาร (คำตอบที่อนุมัติแล้ว) + ประโยคฝั่งผู้ใช้ + ตาราง TF-IDF แบบ inverted index
    emb_<provider>_<model>.i8 / .json   เวกเตอร์แบบ int8 (ย่อขนาด 4 เท่าจาก float32) + ชื่อโมเดลและจำนวนมิติ
"""
import argparse
import array
import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend import embedder  # noqa: E402
from backend.env_loader import load_env  # noqa: E402
from backend.nlp import features  # noqa: E402

DATA = ROOT / "backend" / "rag_data"
QSCALE = 1000  # น้ำหนัก TF-IDF เก็บเป็นจำนวนเต็ม 0-1000 (ไฟล์เล็กลง ความแม่นพอสำหรับจัดอันดับ)


def load_docs(use_aug: bool):
    docs = [json.loads(x) for x in open(DATA / "corpus.jsonl", encoding="utf-8") if x.strip()]
    docs = [d for d in docs if d["use"] in ("index", "route_only")]
    keys, key_docs, key_aug = [], [], []
    pos = {}

    def add_key(text, di, aug):
        k = " ".join(text.split())
        if not k:
            return
        if k not in pos:
            pos[k] = len(keys)
            keys.append(k)
            key_docs.append([])
            key_aug.append(int(aug))  # 0 = ผู้พัฒนาเขียน, 1 = Ollama ขยาย, 2 = คำสำคัญของระบบกฎ (ให้น้ำหนักน้อยกว่า)
        if di not in key_docs[pos[k]]:
            key_docs[pos[k]].append(di)

    id2i = {d["id"]: i for i, d in enumerate(docs)}
    for i, d in enumerate(docs):
        for u in d["user"]:
            add_key(u, i, False)
        for u in d.get("kw", []):
            add_key(u, i, 2)
    n_aug = 0
    if use_aug and (DATA / "augmented.jsonl").exists():
        for line in open(DATA / "augmented.jsonl", encoding="utf-8"):
            r = json.loads(line)
            if r.get("review") == "rejected":
                continue  # ผู้พัฒนาตรวจแล้วไม่ผ่าน
            for did in r["doc_ids"]:
                if did in id2i and docs[id2i[did]]["use"] == "index":
                    add_key(r["text"], id2i[did], True)
                    n_aug += 1
    return docs, keys, key_docs, key_aug, n_aug


def tfidf(keys):
    feats = [features(k) for k in keys]
    df = Counter(g for f in feats for g in f)
    n = len(keys)
    idf = {g: round(math.log((1 + n) / (1 + c)) + 1, 4) for g, c in df.items()}
    post = {}
    for ki, f in enumerate(feats):
        v = {g: (1 + math.log(c)) * idf[g] for g, c in f.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        for g, x in v.items():
            q = max(1, round(x / norm * QSCALE))
            post.setdefault(g, []).extend((ki, q))
    return idf, post


def slim(d: dict) -> dict:
    """เก็บเฉพาะที่ใช้ตอนตอบ (ฝั่งผู้ใช้เก็บไว้ 2 ตัวอย่าง ให้ LLM เห็นว่าเอกสารนี้ใช้กับเรื่องแบบไหน)"""
    return {k: d[k] for k in ("id", "kind", "topic", "intent", "stage", "source", "reply_parts", "options", "safety", "use")} | \
        {"examples": d["user"][:2]}


def _old_vectors(safe: str, old_keys=None) -> dict:
    """v43 เวกเตอร์ของรอบก่อน {ประโยค: เวกเตอร์} (คืนค่าจาก int8 กลับเป็น float) ใช้ซ้ำกับประโยคที่ไม่ได้เปลี่ยน"""
    meta_p, i8_p = DATA / f"emb_{safe}.json", DATA / f"emb_{safe}.i8"
    if not (meta_p.exists() and i8_p.exists()):
        return {}
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    keys = meta.get("keys") or old_keys
    if not keys or len(keys) != meta["n"] or _keys_sha(keys) != meta.get("vec_sha", meta.get("keys_sha")):
        return {}  # ไฟล์รุ่นเก่าที่ไม่ได้เก็บประโยคไว้ (หรือไม่ตรงกัน) -> คำนวณใหม่ทั้งหมด
    q, dim = array.array("b"), meta["dim"]
    q.frombytes(i8_p.read_bytes())
    return {k: [x * meta["scales"][i] for x in q[i * dim:(i + 1) * dim]] for i, k in enumerate(keys)}


def originals_map(keys, key_aug):
    """g9: เวกเตอร์เฉพาะประโยคที่ผู้พัฒนาเขียน (1,691 จาก 6,424) ประหยัดโควตา Gemini ฟรี (1,000 ประโยค/วัน/โปรเจกต์)
    ประโยคที่ Ollama ขยาย -> ใช้เวกเตอร์ของประโยคต้นฉบับ, คำสำคัญ -> -1 (ตอนค้นใช้ต้นฉบับที่ดีที่สุดของเอกสารเดียวกัน)
    วัดกับ bge-m3 (ชุดลับ 89 ประโยค): เต็ม ถูก 61 ผิด 3 | เฉพาะต้นฉบับ ถูก 61 ผิด 4"""
    emb_keys = list(dict.fromkeys(k for k, a in zip(keys, key_aug) if a == 0))
    row = {k: i for i, k in enumerate(emb_keys)}
    src = {}
    p = DATA / "augmented.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                src[" ".join(r["text"].split())] = " ".join(r["source_text"].split())
    key_rows = [row.get(k, -1) if a == 0 else row.get(src.get(k, ""), -1) if a == 1 else -1
                for k, a in zip(keys, key_aug)]
    return emb_keys, key_rows


def build_embeddings(keys, prov, batch=32, old_keys=None, key_aug=None):
    os.environ["EMBED_PROVIDER"] = prov
    mid = embedder.model_id(prov)
    safe = re.sub(r"[^a-zA-Z0-9]+", "_", mid)
    old = _old_vectors(safe, old_keys)
    emb_keys, key_rows = (originals_map(keys, key_aug) if key_aug is not None
                          else (list(keys), None))
    todo = [k for k in dict.fromkeys(emb_keys) if k not in old]
    print(f"  ใช้เวกเตอร์เดิมซ้ำ {len(emb_keys) - len(todo)} ประโยค, ต้องคำนวณใหม่ {len(todo)}"
          + (f" (เฉพาะต้นฉบับ {len(emb_keys)}/{len(keys)})" if key_rows else ""), flush=True)
    got = {}
    t0 = time.time()
    # g9: บันทึกความคืบหน้าทุก batch (โควตา Gemini ฟรีจำกัดต่อนาที/ต่อวัน หยุดกลางทางแล้วรันต่อได้ ไม่ต้องเริ่มใหม่)
    ckpt = DATA / f".emb_{safe}.partial.json"
    if ckpt.exists():
        part = json.loads(ckpt.read_text(encoding="utf-8"))
        got = {k: v for k, v in part.items() if k in set(todo)}
        print(f"  ทำต่อจากที่ค้างไว้ {len(got)} ประโยค", flush=True)
    rest = [k for k in todo if k not in got]
    rate = float(os.environ.get("EMBED_ITEMS_PER_MIN", "0") or 0)  # g9: จำกัดจำนวนประโยคต่อนาที (0 = ไม่จำกัด)
    if prov == "gemini":
        batch = 50
        rate = rate or 150
    for n, i in enumerate(range(0, len(rest), batch)):
        tb = time.time()
        chunk = rest[i:i + batch]
        for attempt in range(40):
            try:
                got.update(zip(chunk, embedder.embed(chunk, prov, timeout=120, task="document")))
                break
            except Exception as err:  # noqa: BLE001
                if attempt == 39:
                    raise
                print(f"  ลองใหม่ใน 65 วินาที ({err}) ได้แล้ว {len(got)}/{len(todo)}", flush=True)
                embedder._bad_keys.clear() if hasattr(embedder, "_bad_keys") else None
                time.sleep(65)
        ckpt.write_text(json.dumps({k: [round(x, 6) for x in got[k]] for k in got}), encoding="utf-8")
        if n % 10 == 0:
            print(f"  เวกเตอร์ {len(got)}/{len(todo)} ({time.time() - t0:.0f} วินาที)", flush=True)
        if rate:
            time.sleep(max(0.0, len(chunk) * 60 / rate - (time.time() - tb)))
    vecs = [got[k] if k in got else old[k] for k in emb_keys]
    dim = len(vecs[0])
    scales, q = array.array("f"), array.array("b")
    for v in vecs:
        s = max(abs(x) for x in v) / 127 or 1e-9
        scales.append(s)
        q.extend(max(-127, min(127, round(x / s))) for x in v)
    (DATA / f"emb_{safe}.i8").write_bytes(q.tobytes())
    meta = {"model_id": mid, "dim": dim, "n": len(vecs), "dtype": "int8", "scales": [round(s, 8) for s in scales],
            "keys_sha": _keys_sha(keys), "keys": emb_keys,  # v43 เก็บประโยคไว้ด้วย รอบหน้าคำนวณเฉพาะประโยคที่เพิ่ม/แก้
            "vec_sha": _keys_sha(emb_keys), **({"key_rows": key_rows} if key_rows else {})}
    (DATA / f"emb_{safe}.json").write_text(json.dumps(meta), encoding="utf-8")
    ckpt.unlink(missing_ok=True)
    print(f"เวกเตอร์ {mid}: {len(vecs)} x {dim} มิติ -> emb_{safe}.i8 ({(DATA / f'emb_{safe}.i8').stat().st_size / 1e6:.1f} MB)")


def _keys_sha(keys):
    import hashlib
    return hashlib.sha1("\n".join(keys).encode("utf-8")).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--embed", choices=["none", "ollama", "gemini"], default="none")
    ap.add_argument("--no-augmented", action="store_true")
    ap.add_argument("--originals-only", action="store_true",
                    help="g9 เวกเตอร์เฉพาะประโยคต้นฉบับ (ค่าเริ่มต้นของ --embed gemini เพราะโควตาฟรีจำกัด)")
    ap.add_argument("--all-keys", action="store_true", help="g9 บังคับทำเวกเตอร์ทุกประโยค")
    ap.add_argument("--old-keys", help="ไฟล์ JSON รายการประโยคของเวกเตอร์รุ่นเก่า (ที่ยังไม่ได้เก็บประโยคไว้ในไฟล์)")
    a = ap.parse_args()
    load_env(str(ROOT / ".env"))
    t0 = time.time()
    docs, keys, key_docs, key_aug, n_aug = load_docs(not a.no_augmented)
    idf, post = tfidf(keys)
    out = {"version": 1, "built_at": time.strftime("%Y-%m-%d %H:%M"), "qscale": QSCALE, "keys_sha": _keys_sha(keys),
           "docs": [slim(d) for d in docs], "keys": keys, "key_docs": key_docs, "key_aug": key_aug, "idf": idf, "post": post}
    path = DATA / "index_v39.json"
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"index_v39.json: เอกสาร {len(docs)}, ประโยคฝั่งผู้ใช้ {len(keys)} (ขยายโดย Ollama {key_aug.count(1)}, คำสำคัญ {key_aug.count(2)}), "
          f"n-gram {len(idf)}, ขนาด {path.stat().st_size / 1e6:.2f} MB, ใช้เวลา {time.time() - t0:.1f} วินาที")
    if a.embed != "none":
        old_keys = json.loads(Path(a.old_keys).read_text(encoding="utf-8")) if a.old_keys else None
        orig = a.originals_only or (a.embed == "gemini" and not a.all_keys)
        build_embeddings(keys, a.embed, old_keys=old_keys, key_aug=key_aug if orig else None)


if __name__ == "__main__":
    main()
