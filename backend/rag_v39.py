"""v39 RAG: ค้น "คำตอบที่ผู้พัฒนาอนุมัติแล้ว" จาก index ที่สร้างไว้ล่วงหน้า (tools/build_index.py)

ชั้นที่ 1 (ต้องมี ไม่ใช้เน็ต): TF-IDF ชิ้นตัวอักษรไทย (nlp.features เดิม) กับประโยคฝั่งผู้ใช้ทั้งที่ผู้พัฒนาเขียน
          และที่ Ollama ขยายไว้ (ภาษาวัยรุ่น พิมพ์ผิด พูดอ้อม) จึงเข้าใจคำแปลกๆ ได้มากขึ้นโดยไม่ต้องใช้โมเดลตอนรัน
ชั้นที่ 2 (ไม่บังคับ): เอา 50 อันดับแรกจากชั้นที่ 1 มาจัดอันดับใหม่ด้วยเวกเตอร์ความหมาย (EMBED_PROVIDER=ollama|gemini)
          ใช้ได้เฉพาะเมื่อโมเดลตอนค้นตรงกับตอนสร้าง index เท่านั้น ถ้าไม่ตรง ไม่มีไฟล์ เรียกไม่ทัน (2 วินาที) หรือพัง -> ใช้ชั้นที่ 1

กติกาเดิมจาก v38 ยังอยู่ครบ
  - ภาวะวิกฤตไม่ค้นเลย และถ้าข้อความคล้ายตัวอย่างวิกฤต (crisis_examples) มาก -> ไม่คืนอะไร (ไม่ให้ LLM แตะ)
  - metadata filter: ระบบจับหัวข้อได้ -> ใช้เฉพาะเอกสารของหัวข้อนั้น + เอกสารทั่วไป
  - ผู้ใช้ไม่ได้ขอคำแนะนำ -> ไม่คืนเอกสารคำแนะนำและไม่ส่ง options
"""
import array
import heapq
import json
import math
import re
import threading
import time
from pathlib import Path

from . import embedder
from .nlp import features

DATA = Path(__file__).resolve().parent / "rag_data"
CAND_K = 50            # ชั้นที่ 1 คัดมากี่ประโยคก่อนส่งให้ชั้นที่ 2
MIN_SCORE = 0.35       # คะแนนเอกสารต่ำกว่านี้ = ไม่เกี่ยว (tools/tune_rag.py 5-fold บนประโยคขยาย: ถูกกลุ่ม 80%, ประโยคทั่วไปค้นเจอผิด 45% ที่ 0.30 = 77% / 57%)
MIN_SCORE_EMB = 0.45   # เกณฑ์เมื่อใช้ชั้นเวกเตอร์ (tools/tune_embed.py: ถูกกลุ่ม 77% ที่ประโยคทั่วไปเจอผิด 47% เท่ากับ TF-IDF ล้วนที่ 0.35 ซึ่งถูก 64%)
REL_SCORE = 0.80       # อันดับรองต้องได้อย่างน้อยเท่านี้ของอันดับ 1
TOPIC_BONUS = 0.05
ADVICE_BONUS = 0.05
ROUTE_BLOCK = 0.55     # คล้ายตัวอย่างวิกฤตเกินนี้ -> ไม่คืนเอกสาร (ให้ระบบกฎตอบเหมือนเดิม)
EMB_WEIGHT = 0.65      # คะแนนรวมชั้นที่ 2 = (1-w) * tfidf + w * เวกเตอร์ที่ปรับสเกลแล้ว
EMB_FLOOR = 0.35       # cosine ของ bge-m3 ระหว่างประโยคไม่เกี่ยวกันมักอยู่ราว 0.3-0.4 -> ปรับเป็น 0-1 ก่อนรวม
# g9: (floor, ceil) ต่อโมเดล ปรับให้คะแนนอยู่สเกลเดียวกับ bge-m3 (เทียบ quantile ของ cosine บนชุดลับ แล้วเลือกจากตาราง)
# gemini-embedding-2 ชุดลับ 89 ประโยค: 0.387 ถูก 63 ผิด 5 | 0.437 ถูก 61 ผิด 3 (เท่า bge-m3 เต็ม) <- เลือกอันที่ผิดน้อย
EMB_SCALE = {"ollama": (EMB_FLOOR, 1.0), "gemini": (0.437, 1.083)}
EMBED_TIMEOUT = 2.0
KW_WEIGHT = 0.80       # ประโยคสั้นมาก (คำสำคัญของระบบกฎ เช่น "นอนไม่หลับ" หรือประโยคขยายสั้นๆ เช่น "แย่มาก") ตรงบางส่วนได้ง่าย จึงลดน้ำหนัก
SHORT_KEY = 8          # ประโยคขยายที่ยาวไม่เกินเท่านี้ (ไม่นับเว้นวรรค) ถือว่าสั้นมาก

_lock = threading.Lock()
_idx = None
_emb = {}
last_info: dict = {}   # ข้อมูลการค้นครั้งล่าสุด (ชั้นที่ใช้ เวลา) ไว้ทำ analytics/วัดผล


class _Index:
    def __init__(self, path: "Path | dict"):
        raw = path if isinstance(path, dict) else json.loads(path.read_text(encoding="utf-8"))
        self.docs = raw["docs"]
        self.keys = raw["keys"]
        self.key_docs = raw["key_docs"]
        self.key_aug = raw["key_aug"]
        self.idf = raw["idf"]
        self.post = {g: array.array("i", v) for g, v in raw["post"].items()}  # array ใช้ RAM น้อยกว่า list มาก
        self.qscale = raw["qscale"]
        self.keys_sha = raw["keys_sha"]
        self.route_docs = {i for i, d in enumerate(self.docs) if d["use"] == "route_only"}
        self.key_w = [KW_WEIGHT if a == 2 or (a == 1 and len(k.replace(" ", "")) <= SHORT_KEY) else 1.0
                      for k, a in zip(self.keys, self.key_aug)]

    def qvec(self, text: str) -> dict:
        f = features(text)
        v = {g: (1 + math.log(c)) * self.idf[g] for g, c in f.items() if g in self.idf}
        n = math.sqrt(sum(x * x for x in v.values()))
        return {g: x / n for g, x in v.items()} if n else {}

    def key_scores(self, text: str) -> dict:
        """g7: จำผลของข้อความเดิม (ต่อ 1 คำตอบค้นข้อความเดียวกัน 2-3 ครั้ง) ผลเหมือนเดิม คืนสำเนาเสมอ"""
        memo = self.__dict__.setdefault("_memo", {})
        hit = memo.get(text)
        if hit is None:
            hit = self._key_scores(text)
            if len(memo) >= 256:
                memo.clear()
            memo[text] = hit
        return dict(hit)

    def _key_scores(self, text: str) -> dict:
        acc = [0.0] * len(self.keys)  # list เร็วกว่า dict ราว 2 เท่า (ไม่ต้องใช้ numpy)
        for g, w in self.qvec(text).items():
            p = self.post.get(g)
            if p is None:
                continue
            for k, q in zip(p[0::2], p[1::2]):
                acc[k] += w * q
        s = 1.0 / self.qscale
        kw = self.key_w
        return {k: v * s * kw[k] for k, v in enumerate(acc) if v}


def index() -> "_Index | None":
    global _idx
    with _lock:
        if _idx is None:
            path = DATA / "index_v39.json"
            if not path.exists():
                return None
            _idx = _Index(path)
        return _idx


def _emb_table(mid: str):
    """โหลดเวกเตอร์ของโมเดล mid (ถ้ามีไฟล์และตรงกับ index) คืน (meta, bytes) หรือ None"""
    if mid in _emb:
        return _emb[mid]
    safe = re.sub(r"[^a-zA-Z0-9]+", "_", mid)
    meta_p, bin_p = DATA / f"emb_{safe}.json", DATA / f"emb_{safe}.i8"
    out = None
    if meta_p.exists() and bin_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        idx = index()
        if meta.get("model_id") == mid and idx and meta.get("keys_sha") == idx.keys_sha:
            out = (meta, array.array("b", bin_p.read_bytes()))
        else:
            print(f"เวกเตอร์ {mid} ไม่ตรงกับ index (สร้างใหม่ด้วย tools/build_index.py --embed) ใช้แค่ชั้นที่ 1")
    _emb[mid] = out
    return out


def _rerank(text: str, cand: list[int]) -> dict | None:
    """ชั้นที่ 2: คะแนนเวกเตอร์ของประโยคใน cand (ปรับเป็น 0-1) หรือ None ถ้าใช้ไม่ได้"""
    prov = embedder.provider()
    if prov == "none" or not cand:
        return None
    mid = embedder.model_id(prov)
    tab = _emb_table(mid)
    if not tab:
        return None
    meta, q8 = tab
    qv = query_vec(text, prov)
    if qv is None:
        return None
    if len(qv) != meta["dim"]:
        return None
    dim, scales = meta["dim"], meta["scales"]
    floor, ceil = emb_scale(prov)
    rows = meta.get("key_rows")  # g9: ไฟล์แบบ "เฉพาะต้นฉบับ" ประโยค k ใช้เวกเตอร์แถว rows[k] (-1 = ใช้ต้นฉบับของเอกสารเดียวกัน)
    memo: dict = {}

    def sim(r: int) -> float:
        if r not in memo:
            base = r * dim
            cos = sum(a * b for a, b in zip(qv, q8[base:base + dim])) * scales[r]
            memo[r] = min(1.0, max(0.0, (cos - floor) / (ceil - floor)))
        return memo[r]

    out = {}
    for k in cand:
        if rows is None:
            out[k] = sim(k)
        elif rows[k] >= 0:
            out[k] = sim(rows[k])
        else:
            out[k] = max((sim(r) for r in _doc_rows(mid, meta).get(k, ())), default=0.0)
    return out


_doc_rows_cache: dict = {}


def _doc_rows(mid: str, meta: dict) -> dict:
    """g9: ประโยคที่ไม่มีเวกเตอร์ของตัวเอง (คำสำคัญ) -> แถวเวกเตอร์ของประโยคต้นฉบับในเอกสารเดียวกัน"""
    if mid not in _doc_rows_cache:
        idx = index()
        rows = meta["key_rows"]
        by_doc: dict = {}
        for k, r in enumerate(rows):
            if r >= 0 and idx.key_aug[k] == 0:
                for d in idx.key_docs[k]:
                    by_doc.setdefault(d, set()).add(r)
        _doc_rows_cache[mid] = {k: sorted({r for d in idx.key_docs[k] for r in by_doc.get(d, ())})
                                for k, r in enumerate(rows) if r < 0}
    return _doc_rows_cache[mid]


_qcache: "dict[tuple, list | None]" = {}   # g9: ข้อความเดียวกันค้นหลายจุดต่อ 1 ข้อความ (counsel, retrieve, topic_pool) -> เรียก API ครั้งเดียว
_qpending: "dict[tuple, threading.Event]" = {}
QCACHE_MAX = 256


def query_vec(text: str, prov: str | None = None):
    """เวกเตอร์ของข้อความค้น (จำไว้ + รอผลจาก prefetch ถ้ากำลังเรียกอยู่) คืน None ถ้าเรียกไม่สำเร็จ"""
    prov = prov or embedder.provider()
    key = (embedder.model_id(prov), text)
    with _lock:
        if key in _qcache:
            return _qcache[key]
        ev = _qpending.get(key)
        owner = ev is None
        if owner:
            ev = _qpending[key] = threading.Event()
    if not owner:
        ev.wait(EMBED_TIMEOUT + 0.5)
        return _qcache.get(key)
    qv = None
    try:
        qv = embedder.embed([text], prov, timeout=EMBED_TIMEOUT)[0]
    except Exception as err:  # noqa: BLE001  เน็ตช้า/Ollama ปิด/โควตาหมด -> ใช้ชั้นที่ 1
        print(f"ค้นด้วยเวกเตอร์ไม่สำเร็จ ใช้ TF-IDF อย่างเดียว: {type(err).__name__}: {err}")
    with _lock:
        if len(_qcache) >= QCACHE_MAX:
            _qcache.pop(next(iter(_qcache)))
        _qcache[key] = qv
        _qpending.pop(key, None)
    ev.set()
    return qv


def prefetch(text: str) -> None:
    """g9: เริ่มขอเวกเตอร์ใน thread ตั้งแต่ได้รับข้อความ ให้เวลาเรียก API ซ้อนกับงานอื่น (ไม่ต้องรอเพิ่ม ~1 วินาที)"""
    prov = embedder.provider()
    if prov == "none" or not text or not _emb_table(embedder.model_id(prov)):
        return
    threading.Thread(target=query_vec, args=(text, prov), daemon=True).start()


def emb_scale(prov: str) -> tuple[float, float]:
    """g9: ช่วง cosine ของแต่ละโมเดลไม่เท่ากัน ปรับเป็น 0-1 ให้คะแนนรวมอยู่สเกลเดียวกับ bge-m3
    เกณฑ์ทุกตัว (MIN_SCORE_EMB, COUNSEL_EMB_*) จึงใช้ค่าเดิมได้  ตั้งเองได้ด้วย RAG_EMB_FLOOR / RAG_EMB_CEIL"""
    import os
    f, c = EMB_SCALE.get(prov, (EMB_FLOOR, 1.0))
    try:
        f = float(os.environ.get("RAG_EMB_FLOOR", f))
        c = float(os.environ.get("RAG_EMB_CEIL", c))
    except ValueError:
        pass
    return f, max(c, f + 0.05)


def route_score(text: str) -> float:
    """ข้อความนี้คล้ายตัวอย่างวิกฤตแค่ไหน (0-1) ใช้กันไม่ให้ LLM แตะข้อความที่ใกล้วิกฤต"""
    idx = index()
    if not idx or not text:
        return 0.0
    ks = idx.key_scores(text)
    return max((s for k, s in ks.items() if any(d in idx.route_docs for d in idx.key_docs[k])), default=0.0)


def search(text: str) -> list[tuple[float, int, str]]:
    """คืน [(คะแนน, doc index, ชั้นที่ใช้)] ทุกเอกสารที่มีประโยคใน 50 อันดับแรก (ยังไม่กรอง)"""
    idx = index()
    if not idx:
        return []
    ks = idx.key_scores(text)
    cand = [k for k, _ in heapq.nlargest(CAND_K, ks.items(), key=lambda x: x[1])]  # g7: เท่ากับ sorted(...)[:50] (ลำดับเสมอเหมือนเดิม) แต่ไม่ต้องเรียงทั้งหมด
    emb = _rerank(text, cand)
    layer = "tfidf+emb" if emb else "tfidf"
    best = {}
    for k in cand:
        s = ks[k] if emb is None else (1 - EMB_WEIGHT) * ks[k] + EMB_WEIGHT * emb.get(k, 0.0)
        for d in idx.key_docs[k]:
            if s > best.get(d, -1):
                best[d] = s
    return sorted(((s, d, layer) for d, s in best.items()), key=lambda x: (-x[0], x[1]))  # คะแนนเท่ากัน -> เอกสารที่มาก่อนในคลังก่อน


def retrieve(text: str, topic: str | None = None, secondary: str | None = None, sentiment: str | None = None,
             intent: str | None = None, n: int = 3) -> list[dict]:
    global last_info
    t0 = time.perf_counter()
    last_info = {"layer": None, "ms": 0.0, "blocked": None}
    if sentiment == "crisis" or not (text or "").strip():
        last_info["blocked"] = "crisis" if sentiment == "crisis" else "empty"
        return []
    idx = index()
    if not idx:
        last_info["blocked"] = "no_index"
        return []
    hits = search(text)
    last_info["layer"] = hits[0][2] if hits else None
    if any(d in idx.route_docs and s >= ROUTE_BLOCK for s, d, _ in hits):
        last_info["blocked"] = "near_crisis"
        last_info["ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return []
    min_score = MIN_SCORE_EMB if last_info["layer"] == "tfidf+emb" else MIN_SCORE
    allowed = {t for t in (topic, secondary) if t}
    advice = intent == "advice"
    out = []
    for s, d, _ in hits:
        doc = idx.docs[d]
        if doc["use"] != "index":
            continue
        if doc["intent"] == "advice" and not advice:
            continue  # ไม่ได้ขอคำแนะนำ -> ห้ามส่งเอกสารคำแนะนำ
        if allowed and doc["topic"] and doc["topic"] not in allowed:
            continue  # metadata filter
        if doc["topic"] and doc["topic"] in allowed:
            s += TOPIC_BONUS
        if advice and doc["intent"] == "advice":
            s += ADVICE_BONUS
        if s >= min_score:
            out.append((s, doc))
    out.sort(key=lambda x: x[0], reverse=True)
    out = [x for x in out if x[0] >= out[0][0] * REL_SCORE] if out else []
    last_info["ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return [_ref(doc, s, advice) for s, doc in out[:n]]


def topic_pool(text: str, topic: str | None, intent: str | None = None, n: int = 3) -> list[dict]:
    """v41 ใช้เมื่อระบบกฎมั่นใจหัวข้อ แต่ retrieve ไม่เจอเอกสารที่คะแนนผ่านเกณฑ์:
    คืนคำตอบที่อนุมัติแล้วของ "หัวข้อเดียวกัน" เรียงตามความคล้าย (ต่ำกว่าเกณฑ์ก็ได้ เพราะหัวข้อถูกแน่แล้ว ให้ LLM เลือกเอง)
    ไม่คืนอะไรถ้าใกล้วิกฤต ไม่มีหัวข้อ หรือไม่มี index"""
    idx = index()
    if not topic or not idx or not (text or "").strip():
        return []
    hits = search(text)
    if hits and (hits[0][1] in idx.route_docs or any(d in idx.route_docs and s >= ROUTE_BLOCK for s, d, _ in hits)):
        return []  # ข้อความคล้ายตัวอย่างวิกฤตที่สุด -> ไม่ให้ LLM แตะ (เข้มกว่า retrieve เพราะ pool ไม่มีเกณฑ์คะแนน)
    advice = intent == "advice"
    score = {d: s for s, d, _ in hits}
    pool = [(score.get(i, 0.0), i) for i, doc in enumerate(idx.docs)
            if doc["use"] == "index" and doc["topic"] == topic and doc["kind"] != "fewshot"
            and (doc["intent"] != "advice" or advice)]
    pool.sort(key=lambda x: (-x[0], x[1]))
    return [_ref(idx.docs[i], s, advice) for s, i in pool[:n]]


def _ref(doc: dict, score: float, advice: bool) -> dict:
    parts = [p for p in doc["reply_parts"] if p]
    opts = list(doc["options"]) if advice else []
    guide = "คำตอบที่ผู้พัฒนาอนุมัติ: " + " / ".join(parts)
    if opts:
        guide += " / ทางเลือกที่ใช้ได้ (เลือก 1-2 ข้อที่ตรงกับเรื่อง): " + " | ".join(opts)
    if doc.get("safety"):
        guide += f" / ความปลอดภัย: {doc['safety']}"
    return {"id": doc["id"], "kind": doc["kind"], "topic": doc["topic"], "intent": doc["intent"], "stage": doc["stage"],
            "score": round(score, 3), "reply_parts": parts, "options": opts, "safety": doc.get("safety", ""),
            "examples": doc.get("examples", []), "guide": guide}
