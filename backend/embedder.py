"""v39 ตัวแปลงข้อความเป็นเวกเตอร์ (embedding) แบบเลือกผู้ให้บริการได้ ใช้แค่ urllib (ไม่ต้อง pip install)

EMBED_PROVIDER (ตั้งใน .env / Render)
    none    ค่าเริ่มต้น: ไม่ใช้เวกเตอร์ (RAG ใช้แค่ TF-IDF ชั้นที่ 1)
    ollama  ใช้ Ollama บนเครื่อง (OLLAMA_URL, OLLAMA_EMBED_MODEL เช่น bge-m3) เหมาะกับรันในเครื่อง/ที่โรงเรียน
    gemini  ใช้ Gemini embedding API (คีย์ชุดเดียวกับแชท, GEMINI_EMBED_MODEL, GEMINI_EMBED_DIM=768) เหมาะกับ Render
            ข้อควรรู้: เปิดแล้วข้อความผู้ใช้ (หลังตัดข้อมูลส่วนตัวด้วย privacy.scrub) จะถูกส่งไป Google เพิ่มอีกครั้ง
            ต้องแจ้งในข้อความขอความยินยอม (PDPA) ก่อนเปิด

เวกเตอร์ตอนค้นต้องมาจาก "โมเดลเดียวกับตอนสร้าง index" เสมอ rag_engine จะเทียบ model_id ก่อนใช้
"""
import json
import math
import os
import urllib.request

from .privacy import scrub


def provider() -> str:
    p = os.environ.get("EMBED_PROVIDER", "none").strip().lower()
    return p if p in ("ollama", "gemini") else "none"


def model_id(p: str | None = None) -> str:
    """ชื่อที่ใช้เทียบกับ index เช่น ollama:bge-m3 / gemini:gemini-embedding-001"""
    p = p or provider()
    if p == "ollama":
        return "ollama:" + os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3")
    if p == "gemini":
        return "gemini:" + os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    return "none"


def _ollama_headers() -> dict:
    from .select_adapt import ollama_headers  # แนบรหัสลับ OLLAMA_KEY เหมือนการเรียกแชท (เฉพาะคำขอไป Ollama)
    return ollama_headers()


def _post(url: str, payload: dict, timeout: float, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers=headers or {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def embed(texts: list[str], p: str | None = None, timeout: float = 2.0, task: str = "query", dim: int | None = None) -> list[list[float]]:
    """คืนเวกเตอร์ความยาว 1 (unit) ของแต่ละข้อความ ถ้าเรียกไม่สำเร็จจะ raise ให้ผู้เรียกตัดสินใจ (rag_engine จะข้ามชั้นเวกเตอร์)"""
    p = p or provider()
    texts = [scrub(t) for t in texts]  # ตัดข้อมูลส่วนตัวก่อนส่งออกนอกโปรเซสเสมอ
    if p == "ollama":
        from .select_adapt import ollama_base
        base = ollama_base()
        body = _post(f"{base}/api/embed", {"model": os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3"), "input": texts,
                                           "keep_alive": "30m"}, timeout, _ollama_headers())
        return [_unit(v) for v in body["embeddings"]]
    if p == "gemini":
        return _gemini_embed(texts, timeout, task, dim)
    raise RuntimeError("EMBED_PROVIDER=none")


_bad_keys: dict = {}   # g9: คีย์ที่เพิ่งโดน 429/403 -> เวลาที่จะลองใหม่ (ข้ามไปคีย์ถัดไปทันที ไม่เสียเวลารอ)


def gemini_dim() -> int:
    """g9: ความยาวเวกเตอร์ Gemini (ค่าเริ่มต้น 768 ไฟล์เล็ก 4.9 MB คุณภาพใกล้ 3072 ตามเอกสาร Google)"""
    try:
        return int(os.environ.get("GEMINI_EMBED_DIM", "768"))
    except ValueError:
        return 768


def _gemini_embed(texts: list[str], timeout: float, task: str, dim: int | None) -> list[list[float]]:
    """g9: ใช้คีย์ชุดเดียวกับแชท (GEMINI_API_KEYS / GEMINI_KEYS_FILE / GEMINI_API_KEY) สลับคีย์เมื่อโดนโควตา
    ส่งคีย์ใน header (ไม่ใส่ใน URL จะได้ไม่หลุดไปใน log)"""
    import time
    import urllib.error
    from .gemini_pool import keys as pool_keys
    ks = pool_keys()
    if not ks:
        raise RuntimeError("ไม่มี GEMINI_API_KEY")
    model = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
    task_type = "RETRIEVAL_QUERY" if task == "query" else "RETRIEVAL_DOCUMENT"
    reqs = [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "taskType": task_type,
             "outputDimensionality": dim or gemini_dim()} for t in texts]
    now = time.time()
    order = [k for k in ks if _bad_keys.get(k, 0) <= now] or ks
    last = None
    for key in order:
        try:
            body = _post(url, {"requests": reqs}, timeout,
                         {"content-type": "application/json", "x-goog-api-key": key})
            _bad_keys.pop(key, None)
            return [_unit(e["values"]) for e in body["embeddings"]]
        except urllib.error.HTTPError as err:
            last = RuntimeError(f"Gemini embed HTTP {err.code}")
            if err.code in (429, 403):
                _bad_keys[key] = now + (60 if err.code == 429 else 3600)
                continue
            raise last from None
    raise last or RuntimeError("Gemini embed ล้มเหลว")
