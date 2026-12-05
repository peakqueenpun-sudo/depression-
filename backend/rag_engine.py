"""v38 RAG แบบเบา: ค้น "แนวทางการตอบ" ที่ใกล้กับข้อความของผู้ใช้ที่สุด 3 อันดับ ไปให้ Gemini ใช้เป็นกรอบ

ทำไมไม่ใช้ ChromaDB / vector DB
  - ต้อง pip install ไลบรารีใหญ่ + โมเดลแปลงข้อความเป็นเวกเตอร์ ใช้ RAM เกินที่ Render แบบฟรีมี (512 MB)
  - โมเดลเริ่มต้นของ ChromaDB ฝึกด้วยภาษาอังกฤษ จับความหมายภาษาไทยได้ไม่ดี
  - คลังของเราเล็ก (ไม่กี่ร้อยเอกสาร) ค้นแบบ TF-IDF ของชิ้นตัวอักษรภาษาไทย (character n-gram) ในหน่วยความจำ
    ได้เร็ว (ไม่ถึง 1 มิลลิวินาที) และใช้วิธีเดียวกับด่าน NLP ที่ทดสอบกับข้อความไทยมาแล้ว (nlp.py)
  - ถ้าอนาคตอยากเปลี่ยนเป็น vector DB จริง แก้แค่ _Index ในไฟล์นี้ ส่วนอื่นไม่ต้องแก้

ที่มาของ "แนวทาง" (สร้าง index ครั้งแรกที่เรียก แล้วเก็บไว้ในหน่วยความจำ)
  1) topic   : แต่ละหัวข้อใน KNOWLEDGE (chatbot.py) จับคู่ด้วยประโยคตัวอย่างใน topic_examples.py + scenarios.py
               แนวทาง = ประโยคสะท้อนความรู้สึก / ปกป้องคุณค่า / คำถามปลายเปิด (+ ทางเลือก เฉพาะตอนผู้ใช้ขอคำแนะนำ)
  2) fewshot : ตัวอย่างบทสนทนาที่ผู้พัฒนาอนุมัติ (FEWSHOT_V25 ใน ai.py)
  3) listen  : ประโยค "เพื่อนชวนระบาย" (encourage_bank.py) สำหรับคนที่ลังเล ตอบสั้น หรืออยากให้ฟังเฉยๆ

Metadata filter
  - ถ้าระบบจับหัวข้อได้ (situation.py / chatbot.py / nlp.py) ใช้เฉพาะแนวทางของหัวข้อนั้น + แนวทางทั่วไป (ไม่มีหัวข้อ)
  - ผู้ใช้ไม่ได้ขอคำแนะนำ -> ไม่ส่ง "ทางเลือก/คำแนะนำ" ไปเลย (กันการสั่งสอนที่ผู้ใช้ไม่ได้ขอ)
  - ไม่มีแนวทางที่คะแนนถึงเกณฑ์ -> คืนรายการว่าง แล้ว ai.py สั่งให้ตอบรับฟังเรียบๆ + ถามปลายเปิด 1 ข้อ
ภาวะวิกฤตไม่ผ่านไฟล์นี้เลย (chatbot.py ตอบด้วยข้อความตายตัว ไม่เรียก Gemini)

ทดสอบ: python -m backend.test_rag
"""
import math
import re
import threading
from collections import Counter

from .nlp import features

TOP_N = 3
MIN_SCORE = 0.20     # ต่ำกว่านี้ถือว่า "ไม่เกี่ยว" (ตั้งจากชุดทดสอบใน test_rag.py)
REL_SCORE = 0.55     # อันดับ 2-3 ต้องได้อย่างน้อยเท่านี้ของคะแนนอันดับ 1 (กันแนวทางที่เกี่ยวแค่นิดเดียวปนมา)
TOPIC_BONUS = 0.08
GUESS_TOPIC_MIN = 0.25  # ระบบยังจับหัวข้อไม่ได้ แต่จะดึงแนวทางของหัวข้อมาใช้ ต้องคล้ายชัดกว่าปกติ   # แนวทางของหัวข้อที่ระบบจับได้ ได้คะแนนเพิ่ม

# ผู้ใช้พูดแบบไหน -> ใช้ประโยคชุดไหนใน encourage_bank.BANK
_LISTEN_TRIGGERS = {
    "ready_to_tell": ["มีเรื่องอยากเล่า", "อยากระบาย", "ขอระบายหน่อย", "อยากคุยด้วย", "มีเรื่องจะเล่าให้ฟัง"],
    "short_nudge": ["อืม", "ไม่รู้ดิ", "ก็นั่นแหละ", "เฉยๆ", "ไม่รู้สิ"],
    "hesitate_burden": ["กลัวเป็นภาระ", "ไม่อยากรบกวน", "เดี๋ยวคนอื่นรำคาญ", "ไม่อยากให้ใครเดือดร้อนเพราะเรา"],
    "hesitate_small": ["เรื่องเล็กๆ ไม่สำคัญหรอก", "เรื่องไม่เป็นเรื่อง", "คนอื่นลำบากกว่าเรา", "ไม่น่าคิดมากเลย"],
    "hesitate_shame": ["อายที่จะเล่า", "เล่าแล้วจะดูแย่", "กลัวโดนตัดสิน", "กลัวคนว่าเรา"],
    "cant_explain": ["อธิบายไม่ถูก", "ไม่รู้จะพูดยังไง", "เรียบเรียงไม่ได้", "บอกไม่ถูกว่ารู้สึกยังไง"],
    "bottled_up": ["เก็บไว้คนเดียวมานาน", "อัดอั้นมาก", "ไม่เคยเล่าให้ใครฟัง", "เก็บกดมานาน"],
    "masking": ["ต้องยิ้มทั้งที่ไม่ไหว", "ทำเป็นโอเคต่อหน้าคนอื่น", "แกล้งทำเป็นไม่เป็นไร"],
    "want_cry": ["อยากร้องไห้", "ร้องไห้ไม่หยุด", "น้ำตาไหล"],
    "just_listen": ["ไม่ต้องแนะนำ", "แค่อยากให้ฟัง", "ขอแค่มีคนฟัง", "ไม่อยากได้คำแนะนำ"],
    "distrust_bot": ["บอทจะเข้าใจได้ไง", "คุยกับเครื่องจะช่วยอะไร", "ไม่เชื่อว่าบอทจะเข้าใจ"],
    "fake_empathy": ["พูดเหมือนหุ่นยนต์", "ตอบเหมือนเดิมทุกที", "ไม่ได้เข้าใจจริงหรอก"],
    "low_energy": ["ไม่มีแรงจะทำอะไร", "หมดแรง", "เหนื่อยจนไม่อยากขยับ"],
    "validate": ["เรารู้สึกแบบนี้ผิดไหม", "เราคิดมากไปเองหรือเปล่า", "เราผิดไหมที่รู้สึกแบบนี้"],
}
_FEWSHOT_TOPIC = {"hurt": "bullying", "appearance": "appearance", "unheard": "family_conflict", "cheating": "relationship",
                  "crush": "relationship", "divorce": "family_conflict", "entrance": "study_stress",
                  "expectation": "family_pressure", "cyber": "cyberbullying", "work": "workload", "grief": "grief"}


def _vec(text: str, idf: dict) -> dict:
    tf = features(text)
    v = {g: c * idf.get(g, 0.0) for g, c in tf.items() if g in idf}
    n = math.sqrt(sum(x * x for x in v.values()))
    return {g: x / n for g, x in v.items()} if n else {}


def _cos(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(g, 0.0) for g, x in a.items())


class _Index:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        keys = [k for d in docs for k in d["keys"]]
        df = Counter(g for k in keys for g in set(features(k)))
        self.idf = {g: math.log((1 + len(keys)) / (1 + c)) + 1 for g, c in df.items()}
        self.vecs = [[_vec(k, self.idf) for k in d["keys"]] for d in docs]

    def search(self, text: str) -> list[tuple[float, dict]]:
        q = _vec(text, self.idf)
        if not q:
            return []
        out = []
        for d, vs in zip(self.docs, self.vecs):
            sims = sorted((_cos(q, v) for v in vs), reverse=True)
            # คะแนนของเอกสาร = ค่าเฉลี่ย 2 ประโยคที่คล้ายที่สุด (ถ้ามีประโยคเดียวใช้ค่านั้น)
            out.append((sum(sims[:2]) / len(sims[:2]) if sims else 0.0, d))
        return out


def build_docs() -> list[dict]:
    """รวบรวมเอกสารแนวทางจากไฟล์เดิมของโปรเจกต์ (ไม่มีข้อความใหม่ที่ AI แต่งเอง นอกจากคำที่ใช้จับคู่ฝั่งผู้ใช้)"""
    from .ai import FEWSHOT_V25
    from .chatbot import KNOWLEDGE
    from .encourage_bank import BANK
    from .scenarios import SCENARIOS, title_for
    from .topic_examples import TOPIC_EXAMPLES

    docs = []
    for topic, kb in KNOWLEDGE.items():
        keys = list(TOPIC_EXAMPLES.get(topic, [])) + [text for t, _title, text in SCENARIOS if t == topic]
        if not keys:
            continue
        docs.append({"id": f"topic:{topic}", "kind": "topic", "topic": topic, "title": title_for(topic), "keys": keys,
                     "feel": kb["feel"][:2], "worth": kb["worth"][:1], "questions": kb["questions"][:2],
                     "options": kb["options"][:4], "safety": kb.get("safety", "")})
    for name, text in FEWSHOT_V25.items():
        lines = [ln for ln in text.split("\n") if ln.strip()]
        keys = [re.sub(r"^ผู้ใช้[^:]*:\s*", "", ln) for ln in lines if ln.startswith("ผู้ใช้")]
        if keys:
            docs.append({"id": f"fewshot:{name}", "kind": "fewshot", "topic": _FEWSHOT_TOPIC.get(name), "title": name,
                         "keys": keys, "example": text})
    for cat, triggers in _LISTEN_TRIGGERS.items():
        if BANK.get(cat):
            docs.append({"id": f"listen:{cat}", "kind": "listen", "topic": None, "title": cat, "keys": triggers,
                         "lines": BANK[cat][:2]})
    return docs


_index: _Index | None = None
_lock = threading.Lock()


def get_index() -> _Index:
    global _index
    with _lock:
        if _index is None:
            _index = _Index(build_docs())
        return _index


def retrieve(text: str, topic: str | None = None, secondary: str | None = None, sentiment: str | None = None,
             intent: str | None = None, n: int = TOP_N) -> list[dict]:
    """คืนแนวทางที่ใกล้ที่สุดไม่เกิน n อัน [{id, kind, topic, score, guide}] (เรียงคะแนนมากไปน้อย)
    v39: RAG_MODE=v39 (ค่าเริ่มต้น) ใช้ index ที่สร้างล่วงหน้า (rag_v39.py) ซึ่งคืนคำตอบที่อนุมัติแล้วด้วย / RAG_MODE=v38 ใช้แบบเดิม"""
    if rag_mode() == "v39":
        from . import rag_v39
        return rag_v39.retrieve(text, topic, secondary, sentiment, intent, n)
    return retrieve_v38(text, topic, secondary, sentiment, intent, n)


def rag_mode() -> str:
    """RAG_MODE=v38|v39 ถ้าไม่ได้ตั้ง: ตั้ง LLM_PROVIDER ไว้ -> v39, ไม่ได้ตั้งอะไรเลย (เช่น Render เดิม) -> v38 เหมือนเดิมทุกอย่าง"""
    import os
    m = os.environ.get("RAG_MODE", "").strip().lower()
    if m in ("v38", "v39"):
        return m
    return "v39" if os.environ.get("LLM_PROVIDER", "").strip() else "v38"


def retrieve_v38(text: str, topic: str | None = None, secondary: str | None = None, sentiment: str | None = None,
                 intent: str | None = None, n: int = TOP_N) -> list[dict]:
    """แบบ v38 เดิมทุกอย่าง (index สร้างตอนเรียกครั้งแรกจากไฟล์ .py)"""
    if sentiment == "crisis" or not (text or "").strip():
        return []
    allowed = {t for t in (topic, secondary) if t}
    hits = []
    for score, d in get_index().search(text):
        if allowed and d["topic"] and d["topic"] not in allowed:
            continue  # metadata filter: แนวทางของหัวข้ออื่นไม่เอา
        if d["topic"] and d["topic"] in allowed:
            score += TOPIC_BONUS
        elif not allowed and d["kind"] == "topic" and score < GUESS_TOPIC_MIN:
            continue
        if score >= MIN_SCORE:
            hits.append((score, d))
    hits.sort(key=lambda x: x[0], reverse=True)
    hits = [h for h in hits if h[0] >= hits[0][0] * REL_SCORE] if hits else []
    return [{"id": d["id"], "kind": d["kind"], "topic": d["topic"], "score": round(s, 3), "guide": _guide(d, intent)}
            for s, d in hits[:n]]


def _guide(d: dict, intent: str | None) -> str:
    if d["kind"] == "topic":
        g = (f"เรื่อง{d['title']}: สะท้อนความรู้สึกแนวนี้ \"{d['feel'][0]}\" / ปกป้องคุณค่าแนวนี้ \"{d['worth'][0]}\""
             f" / ถามปลายเปิดแนวนี้ \"{d['questions'][0]}\"")
        if intent == "advice":  # ให้ทางเลือกเฉพาะตอนผู้ใช้ขอคำแนะนำเอง
            g += " / ทางเลือกเล็กๆ ที่ใช้ได้ (เลือก 1-2 ข้อที่ตรงกับเรื่องที่เล่า): " + " | ".join(d["options"])
        if d["safety"]:
            g += f" / ความปลอดภัย: {d['safety']}"
        return g
    if d["kind"] == "fewshot":
        return "ตัวอย่างบทสนทนาที่ผู้พัฒนาอนุมัติ (ดูน้ำเสียงและลำดับ ห้ามลอกรายละเอียด): " + d["example"].replace("\n", " ")
    return "น้ำเสียงแบบเพื่อนชวนระบาย (ไม่เร่ง ไม่แนะนำ): " + " / ".join(d["lines"])


def format_block(refs: list[dict]) -> str:
    """ข้อความ [Reference Guidelines] สำหรับใส่ใน prompt"""
    if not refs:
        return ("\n[Reference Guidelines]\nไม่มีแนวทางในคลังที่ตรงกับเรื่องนี้: ให้ตอบแบบรับฟังเรียบๆ สะท้อนสิ่งที่ผู้ใช้เล่า "
                "แล้วถามคำถามปลายเปิดเบาๆ 1 ข้อเพื่อเข้าใจเพิ่ม ห้ามแต่งเรื่อง ห้ามให้คำแนะนำนอกกรอบ\n")
    return "\n[Reference Guidelines] (ยึดน้ำเสียง โครงสร้าง และขอบเขตจากแนวทางนี้เท่านั้น)\n" + \
        "\n".join(f"{i + 1}) {r['guide']}" for i, r in enumerate(refs)) + "\n"
