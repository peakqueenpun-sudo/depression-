"""v39 ตัวแปลงข้อความเป็นเวกเตอร์ (embedding) แบบเลือกผู้ให้บริการได้ ใช้แค่ urllib (ไม่ต้อง pip install)

EMBED_PROVIDER (ตั้งใน .env / Render)
    none    ค่าเริ่มต้น: ไม่ใช้เวกเตอร์ (RAG ใช้แค่ TF-IDF ชั้นที่ 1)
    ollama  ใช้ Ollama บนเครื่อง (OLLAMA_URL, OLLAMA_EMBED_MODEL เช่น bge-m3) เหมาะกับรันในเครื่อง/ที่โรงเรียน
    gemini  ใช้ Gemini embedding API (ต้องมี GEMINI_API_KEY, GEMINI_EMBED_MODEL) เหมาะกับ Render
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
        base = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
        body = _post(f"{base}/api/embed", {"model": os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3"), "input": texts,
                                           "keep_alive": "30m"}, timeout, _ollama_headers())
        return [_unit(v) for v in body["embeddings"]]
    if p == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("ไม่มี GEMINI_API_KEY")
        model = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents?key={key}"
        task_type = "RETRIEVAL_QUERY" if task == "query" else "RETRIEVAL_DOCUMENT"
        reqs = [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "taskType": task_type,
                 **({"outputDimensionality": dim} if dim else {})} for t in texts]
        body = _post(url, {"requests": reqs}, timeout)
        return [_unit(e["values"]) for e in body["embeddings"]]
    raise RuntimeError("EMBED_PROVIDER=none")
