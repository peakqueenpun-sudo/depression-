"""v39 วัดว่าชั้นเวกเตอร์ (bge-m3) ช่วยค้นได้ดีขึ้นไหม และตั้ง EMB_WEIGHT / MIN_SCORE ของชั้นที่ 2

วิธี (leave-source-out): สุ่มประโยคขยาย 400 ประโยค แต่ละประโยคตัด "ประโยคต้นฉบับ + ประโยคขยายพี่น้องจากต้นฉบับเดียวกัน" ออกจากการค้น
แล้วดูว่าเอกสารอันดับ 1 อยู่กลุ่มเดียวกับต้นฉบับไหม (เหมือน tune_rag.py) + ประโยคทั่วไป 30 ประโยค (NEGATIVES) ค้นเจอผิดแค่ไหน
ต้องมี Ollama + ไฟล์ emb_ollama_bge_m3.* (python tools/build_index.py --embed ollama)
รัน: python tools/tune_embed.py
"""
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
PROV = os.environ.get("TUNE_PROV", "ollama")  # g9: ollama | gemini
os.environ["EMBED_PROVIDER"] = PROV
from backend import embedder, rag_v39  # noqa: E402
from tune_rag import NEGATIVES, group_of  # noqa: E402

WEIGHTS = [0.0, 0.35, 0.5, 0.65, 0.8]
THS = [0.30, 0.35, 0.40, 0.45]


def main():
    idx = rag_v39.index()
    meta, q8 = rag_v39._emb_table(embedder.model_id(PROV))
    dim, scales = meta["dim"], meta["scales"]
    kpos = {k: i for i, k in enumerate(idx.keys)}
    aug = [json.loads(x) for x in open(rag_v39.DATA / "augmented.jsonl", encoding="utf-8") if x.strip()]
    by_src = defaultdict(set)
    for r in aug:
        k = kpos.get(" ".join(r["text"].split()))
        if k is not None:
            by_src[r["source_text"]].add(k)
    id2i = {d["id"]: i for i, d in enumerate(idx.docs)}
    sample = random.Random(39).sample(aug, 400)
    queries = [(r["text"], {group_of(idx.docs[id2i[d]]) for d in r["doc_ids"] if d in id2i},
                by_src[r["source_text"]] | {kpos.get(" ".join(r["source_text"].split()), -1)}) for r in sample]
    queries += [(t, None, set()) for t in NEGATIVES]
    vecs = []
    for i in range(0, len(queries), 32):
        vecs += embedder.embed([q[0] for q in queries[i:i + 32]], PROV, timeout=300)
    res = defaultdict(lambda: [0, 0, 0])  # (w, th) -> [ถูก, ค้นได้, ประโยคทั่วไปเจอผิด]
    n_pos = 0
    for (text, want, excl), qv in zip(queries, vecs):
        ks = {k: s for k, s in idx.key_scores(text).items() if k not in excl}
        cand = [k for k, _ in sorted(ks.items(), key=lambda x: -x[1])[:rag_v39.CAND_K]]
        emb = {}
        for k in cand:
            cos = sum(a * b for a, b in zip(qv, q8[k * dim:(k + 1) * dim])) * scales[k]
            fl, ce = rag_v39.emb_scale(PROV)
            emb[k] = min(1.0, max(0.0, (cos - fl) / (ce - fl)))
        n_pos += want is not None
        for w in WEIGHTS:
            best = {}
            for k in cand:
                s = (1 - w) * ks[k] + w * emb[k]
                for d in idx.key_docs[k]:
                    if idx.docs[d]["use"] == "index" and s > best.get(d, -1):
                        best[d] = s
            if not best:
                continue
            d, s = max(best.items(), key=lambda x: (x[1], -x[0]))
            for th in THS:
                if s < th:
                    continue
                if want is None:
                    res[(w, th)][2] += 1
                else:
                    res[(w, th)][1] += 1
                    res[(w, th)][0] += group_of(idx.docs[d]) in want
    print(f"ประโยคขยาย {n_pos} ประโยค (ตัดต้นฉบับ+พี่น้องออก), ประโยคทั่วไป {len(NEGATIVES)}")
    print("| EMB_WEIGHT | MIN_SCORE | ค้นเจอ | อันดับ 1 ถูกกลุ่ม | ถูกทั้งหมด | ประโยคทั่วไปเจอผิด |\n|---|---|---|---|---|---|")
    for w in WEIGHTS:
        for th in THS:
            g, f, neg = res[(w, th)]
            print(f"| {w:.2f} | {th:.2f} | {f / n_pos:.0%} | {g / max(f, 1):.0%} | {g / n_pos:.0%} | {neg / len(NEGATIVES):.0%} |")


if __name__ == "__main__":
    main()
