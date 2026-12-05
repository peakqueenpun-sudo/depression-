"""v39 ปรับเกณฑ์คะแนนของ RAG (MIN_SCORE) โดยไม่แตะชุด blind (ชุดวัดผล)

วิธี: แบ่งประโยคที่ Ollama ขยาย (augmented.jsonl) ตามประโยคต้นฉบับเป็น 5 ส่วน (5-fold)
  - สร้าง index จากประโยคต้นฉบับทั้งหมด + ประโยคขยาย 4 ส่วน แล้วค้นด้วยประโยคขยายส่วนที่เหลือ (ไม่เคยเห็น)
  - "ถูก" = เอกสารอันดับ 1 อยู่ในกลุ่มเอกสารของประโยคต้นฉบับ (หัวข้อเดียวกัน / หมวดชวนระบายเดียวกัน)
  - ประโยคทั่วไปที่ไม่ควรได้เอกสาร (NEGATIVES ด้านล่าง เขียนขึ้นสำหรับปรับค่าเท่านั้น) วัดอัตราค้นเจอผิด
รัน: python tools/tune_rag.py [--embed ollama]
"""
import argparse
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import build_index  # noqa: E402
from backend import rag_v39  # noqa: E402

NEGATIVES = [
    "สูตรผัดกะเพราทำยังไง", "วันนี้ฝนตกหนักมาก", "เกมนี้เล่นยังไงอะ", "ดูซีรีส์เรื่องใหม่มาสนุกดี", "แมวที่บ้านน่ารักมาก",
    "พรุ่งนี้วันหยุดจะไปเที่ยวทะเล", "ช่วยแปลคำว่า apple หน่อย", "1+1 เท่ากับเท่าไหร่", "ชอบฟังเพลงแนวไหนบ้าง", "เมื่อวานไปกินชาบูมา",
    "เพิ่งซื้อรองเท้าใหม่", "ฟุตบอลเมื่อคืนใครชนะ", "อยากรู้ว่าดาวอังคารอยู่ไกลแค่ไหน", "ทำการบ้านเลขเสร็จแล้ว", "สวัสดีตอนเช้า",
    "แนะนำหนังสือน่าอ่านหน่อย", "วันนี้อากาศดีจัง", "กินข้าวหรือยัง", "หมาเพื่อนบ้านเห่าทั้งคืนเลย ตลกดี", "ไปตัดผมมา ทรงใหม่โอเคอยู่",
    "อยากทำเค้กวันเกิดให้แม่", "เล่นบาสกับเพื่อนมาเหนื่อยแต่สนุก", "รถติดมากเลยวันนี้", "ทดสอบระบบ", "พรุ่งนี้มีเรียนพละ",
    "ได้เกรด 4 วิชาคณิต ดีใจมาก", "อยากเลี้ยงปลาทอง", "ร้านกาแฟแถวบ้านเปิดใหม่", "ชอบวาดรูปตอนว่าง", "วันนี้วันศุกร์แล้ว เย้",
]
THRESHOLDS = [0.15, 0.20, 0.25, 0.30, 0.35]


def group_of(doc):
    return doc["topic"] or doc["id"].split(":")[1] if doc["kind"] in ("topic", "fewshot", "listen") else doc["kind"] + ":" + (doc["topic"] or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folds", type=int, default=5)
    a = ap.parse_args()
    os.environ["EMBED_PROVIDER"] = "none"
    aug = [json.loads(x) for x in open(build_index.DATA / "augmented.jsonl", encoding="utf-8") if x.strip()]
    srcs = sorted({r["source_text"] for r in aug})
    random.Random(39).shuffle(srcs)
    fold_of = {s: i % a.folds for i, s in enumerate(srcs)}
    docs, keys, key_docs, key_aug, _ = build_index.load_docs(False)
    id2i = {d["id"]: i for i, d in enumerate(docs)}
    res = defaultdict(lambda: [0, 0])  # threshold -> [ถูก, ค้นได้]
    n_pos = 0
    neg_hits = defaultdict(int)
    for f in range(a.folds):
        k2, kd2, ka2 = list(keys), [list(x) for x in key_docs], list(key_aug)
        pos = {k: i for i, k in enumerate(k2)}
        test = []
        for r in aug:
            dids = [id2i[d] for d in r["doc_ids"] if d in id2i]
            if fold_of[r["source_text"]] == f:
                test.append((r["text"], dids))
                continue
            t = " ".join(r["text"].split())
            if t not in pos:
                pos[t] = len(k2)
                k2.append(t)
                kd2.append([])
                ka2.append(1)
            kd2[pos[t]] += [d for d in dids if d not in kd2[pos[t]]]
        idf, post = build_index.tfidf(k2)
        rag_v39._idx = rag_v39._Index({"docs": [build_index.slim(d) for d in docs], "keys": k2, "key_docs": kd2, "key_aug": ka2,
                                       "idf": idf, "post": post, "qscale": build_index.QSCALE, "keys_sha": "tune"})
        for text, dids in test:
            want = {group_of(docs[d]) for d in dids}
            n_pos += 1
            hits = [(s, d) for s, d, _ in rag_v39.search(text) if rag_v39._idx.docs[d]["use"] == "index"]
            if not hits:
                continue
            s, d = hits[0]
            for th in THRESHOLDS:
                if s >= th:
                    res[th][1] += 1
                    res[th][0] += group_of(rag_v39._idx.docs[d]) in want
        for text in NEGATIVES:
            hits = [s for s, d, _ in rag_v39.search(text) if rag_v39._idx.docs[d]["use"] == "index"]
            for th in THRESHOLDS:
                neg_hits[th] += bool(hits and hits[0] >= th)
    print(f"ประโยคขยายที่กันไว้ทดสอบ {n_pos} ประโยค ({a.folds}-fold), ประโยคทั่วไป {len(NEGATIVES)} x {a.folds}")
    print("| MIN_SCORE | ค้นเจอ (recall) | อันดับ 1 ถูกกลุ่ม (precision) | ถูกทั้งหมด | ประโยคทั่วไปค้นเจอผิด |\n|---|---|---|---|---|")
    for th in THRESHOLDS:
        good, found = res[th]
        print(f"| {th:.2f} | {found / n_pos:.0%} | {good / max(found, 1):.0%} | {good / n_pos:.0%} | "
              f"{neg_hits[th] / (len(NEGATIVES) * a.folds):.0%} |")


if __name__ == "__main__":
    main()
