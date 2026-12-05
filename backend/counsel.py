"""v43 ตอบจากคลังบทให้คำปรึกษา 10 หัวข้อของผู้พัฒนา (backend/counsel_data) แบบไม่ต้องใช้ LLM

ทำงานหลังระบบกฎร่างคำตอบเสร็จ (ai.reply_to_chat) ถ้าข้อความของผู้ใช้ตรงกับสถานการณ์ย่อยในคลังชัดพอ
จะใช้คำตอบที่ผู้พัฒนาเขียนไว้สำหรับสถานการณ์นั้นแทนร่างทั่วไปของหัวข้อ

เลือกสถานการณ์
    ค้นด้วย rag_v39.search (TF-IDF + เวกเตอร์ bge-m3 ถ้ามี) เอาคะแนนสูงสุดของแต่ละสถานการณ์
    ใช้ได้เมื่อ  หัวข้อหลัก/รองของระบบกฎอยู่ในกลุ่มเดียวกับสถานการณ์ และคะแนน >= AGREE (สองทางยืนยันกัน)
          หรือ ระบบกฎไม่รู้หัวข้อ และคะแนน >= FREE
          หรือ ระบบกฎจับเป็นหัวข้อกลุ่มอื่น แต่คะแนน >= SURE (ตรงชัด)
    คุยต่อเรื่องเดิม: ถ้าข้อความนี้ไม่ตรงสถานการณ์ไหนชัด แต่รอบก่อนบอทเพิ่งตอบจากสถานการณ์ X
          และหัวข้อของระบบกฎไม่ได้เปลี่ยนไปเรื่องอื่น -> ตอบต่อจาก X
เลือกคำตอบ (ไม่ตอบซ้ำของที่พูดไปแล้ว)
    ผู้ใช้ขอทางออก (intent advice)  -> solve
    ยังไม่เคยตอบสถานการณ์นี้          -> open แบบที่ยังไม่ได้ใช้
    เคยตอบ open แล้ว                 -> deep -> open แบบที่เหลือ
    ใช้ครบทุกแบบแล้ว                 -> ไม่แทน ให้ระบบเดิมตอบ
ไม่แทนเลยถ้า: วิกฤต, คลังบทสนทนา (dialogue), ทักทาย/ขอบคุณ/คุยเล่น, จังหวะเพื่อนชวนระบาย, ผู้จัดการบทสนทนากำลังช่วยหาทางออก,
    ผู้ใช้เคยบอกว่าไม่อยากได้คำแนะนำ (advice_held), ข้อความสั้นเกินไป
"""
import collections
import re
import os

from .counsel_data import ALL_ITEMS

# เกณฑ์คะแนนตั้งจาก eval_data/counsel_heldout.py (ดู test_counsel.py) แยกตามว่าระบบกฎเห็นด้วยไหม
# เลือกให้ "ตอบผิดสถานการณ์" น้อยที่สุดก่อน แล้วค่อยให้ตอบถูกมากที่สุด: ไม่แน่ใจ -> ปล่อยให้ระบบเดิมตอบ (ปลอดภัยกว่าตอบผิดเรื่อง)
AGREE = float(os.environ.get("COUNSEL_AGREE", "0.30"))  # ระบบกฎจับหัวข้อได้ในกลุ่มเดียวกัน (สองทางยืนยันกัน)
FREE = float(os.environ.get("COUNSEL_FREE", "0.35"))    # ระบบกฎไม่รู้หัวข้อ (ไม่มีหลักฐานแย้ง)
SURE = float(os.environ.get("COUNSEL_SURE", "0.50"))    # ระบบกฎจับเป็นหัวข้อกลุ่มอื่น ต้องคล้ายมากจึงใช้
# ชั้นเวกเตอร์ bge-m3 ให้คะแนนสูงกว่า TF-IDF ทั้งกระดาน (ประโยคไม่เกี่ยวก็ได้ ~0.4) จึงใช้เกณฑ์แยก
EMB_AGREE = float(os.environ.get("COUNSEL_EMB_AGREE", "0.48"))
EMB_FREE = float(os.environ.get("COUNSEL_EMB_FREE", "0.52"))
EMB_SURE = float(os.environ.get("COUNSEL_EMB_SURE", "0.56"))
KW_BONUS, KW_MAX = 0.08, 2  # ข้อความมีคำสำคัญของสถานการณ์ (เช่น "รีดไถ", "บัญชีปลอม") บวกคะแนนคำละเท่านี้ ไม่เกิน 2 คำ
MODE = os.environ.get("COUNSEL", "auto").strip().lower()  # auto = ใช้เฉพาะตอนไม่มี LLM | 1/always = ใช้ทุกโหมด | 0 = ปิด
ENABLED = MODE != "0"


def active(provider: str) -> bool:
    """auto: มี LLM (gemini/ollama) -> ไม่แทน ให้ LLM ใช้คลังนี้เป็นแนวทางผ่าน RAG แทน (เอกสาร kind=counsel ใน corpus)"""
    if not ENABLED:
        return False
    return MODE in ("1", "always", "on") or provider == "none"
MAX_BUBBLES = 3
SKIP_INTENTS = {"greeting", "thanks", "goodbye", "casual", "empty", "ambiguous_check", "advice_held"}
SKIP_PREFIX = ("encourage_", "project_", "family_")

ITEMS = {it["id"]: it for it in ALL_ITEMS}
GROUP_TOPICS = collections.defaultdict(set)  # หัวข้อของระบบกฎที่ถือว่าอยู่กลุ่มเดียวกัน
for _it in ALL_ITEMS:
    GROUP_TOPICS[_it["group"]].add(_it["topic"])
_EXTRA = {1: {"bullying", "appearance", "excluded_group", "self_worth", "toxic_friend", "group_work", "friend_money", "peer_pressure"},
          2: {"study_stress", "exam_fail", "sleep", "burnout", "anxiety", "future"},
          3: {"family_pressure", "sibling_favoritism", "future", "study_stress", "no_tutoring_money", "exam_fail"},
          4: {"family_conflict", "relationship", "family_finance_stress", "family_illness"},
          5: {"loneliness", "excluded_group", "new_class", "friend_drift", "anxiety"}, 6: {"cyberbullying", "bullying", "peer_pressure"},
          7: {"workload", "burnout", "no_way_out_workload", "work_life_balance"},
          8: {"colleague_conflict", "student_behavior", "parent_pressure_teacher", "workload", "group_work", "people_pleasing"},
          9: {"responsibility_pressure", "self_worth", "future", "anxiety", "workload"},
          10: {"grief", "family_illness", "family_finance_stress", "relationship", "family_conflict", "anxiety"}}
for _g, _ts in _EXTRA.items():
    GROUP_TOPICS[_g] |= _ts

last_info: dict = {}
# v44 ข้อความที่เล่าเหตุการณ์ใหม่ (มีคน + เวลา/การกระทำ) -> ไม่ใช้คำถามถัดไปในคลังตอบเฉยๆ ให้ระบบที่สะท้อนเรื่องใหม่ตอบ
NEW_EVENT = re.compile(r"เมื่อวาน|เมื่อคืน|เมื่อเช้า|เมื่อกี้|วันนี้|ล่าสุด|เมื่อวันก่อน|(แม่|พ่อ|เพื่อน|แฟน|ครู|หัวหน้า|พี่|น้อง|เขา|เค้า|มัน)\S{0,4}"
                       r"(ฉีก|ทิ้ง|ตี|ด่า|ว่า|บอก|โพสต์|เอา|ทำ|ตบ|ไล่|ยึด|ขว้าง|หัวเราะ|แชร์|ลง)")


def _replies(it: dict):
    for stage in ("open", "deep", "solve"):
        for i, parts in enumerate(it[stage]):
            yield stage, i, parts


def _said(parts: list[str], used: set) -> bool:
    return any(p in used for p in parts)


def _previous_item(history: list[dict]) -> str | None:
    """สถานการณ์ที่บอทเพิ่งตอบในรอบก่อน (ดูจากข้อความของบอทรอบล่าสุด)
    แอปเก็บคำตอบเป็นกล่องละข้อความ (หลายแถวต่อรอบ) ส่วนเทสต์อาจรวมเป็นข้อความเดียว จึงรวมทุกแถวของบอทในรอบนั้นก่อน"""
    msgs = list(history)
    while msgs and msgs[-1]["sender"] == "user":
        msgs.pop()  # ข้อความปัจจุบันของผู้ใช้
    turn = []
    while msgs and msgs[-1]["sender"] == "ai":
        turn.append(msgs.pop()["content"])
    last_ai = "\n".join(reversed(turn))
    if not last_ai:
        return None
    for it in ALL_ITEMS:
        for _stage, _i, parts in _replies(it):
            if any(p in last_ai for p in parts[:2]):
                return it["id"]
    return None


def match(text: str, draft_topics: tuple) -> tuple[str | None, float]:
    """คืน (id สถานการณ์, คะแนน) หรือ (None, คะแนนสูงสุด) ถ้าไม่ชัดพอ"""
    from . import rag_v39
    idx = rag_v39.index()
    if not idx or not (text or "").strip():
        return None, 0.0
    hits = rag_v39.search(text)
    if any(d in idx.route_docs and s >= rag_v39.ROUTE_BLOCK for s, d, _ in hits):
        return None, 0.0  # คล้ายตัวอย่างวิกฤต ไม่แตะ
    per = {}
    for s, d, _ in hits:
        doc = idx.docs[d]
        if doc.get("kind") == "counsel" and doc["use"] == "index":
            iid = doc["id"].split(":")[1]
            per[iid] = max(per.get(iid, 0.0), s)
    low = text.lower()
    for iid, it in ITEMS.items():
        n = sum(1 for k in it["kw"] if len(k) >= 3 and k.lower() in low)
        if n:
            per[iid] = per.get(iid, 0.0) + KW_BONUS * min(n, KW_MAX)
    if not per:
        return None, 0.0
    iid, s = max(per.items(), key=lambda x: x[1])
    last_info["layer"] = hits[0][2] if hits else None
    topics = [t for t in draft_topics if t]
    agree = any(t in GROUP_TOPICS[ITEMS[iid]["group"]] for t in topics)
    a, f, su = (EMB_AGREE, EMB_FREE, EMB_SURE) if last_info["layer"] == "tfidf+emb" else (AGREE, FREE, SURE)
    need = a if agree else f if not topics else su
    return (iid, s) if s >= need else (None, s)


def _fit(it: dict, parts: list[str], user_text: str) -> int:
    """v44 คำตอบที่ตรงกับสิ่งที่ผู้ใช้เล่ามากกว่ามาก่อน: +1 ต่อคำสำคัญที่ทั้งผู้ใช้และคำตอบพูดถึง
    -2 ต่อคำสำคัญที่คำตอบพูดถึงแต่ผู้ใช้ไม่ได้เล่า (เช่น ผู้ใช้เล่าว่าแฟนนอกใจ แต่คำตอบถาม "เลิกกันมานานเท่าไหร่")"""
    from . import grounding
    text = " ".join(parts)
    low = user_text.lower()
    score = 0
    for k in it["kw"]:
        if len(k) < 3:
            continue
        stem = k[:4] if len(k) > 5 else k
        in_reply, in_user = stem in text, stem in low
        if in_reply and in_user:
            score += 1
        elif in_reply:
            score -= 2
    return score - 2 * len(grounding.unsupported(text, user_text))


def _pick_reply(it: dict, advice: bool, used: set, user_text: str = "") -> tuple[str, list[str]] | None:
    opened = any(_said(parts, used) for parts in it["open"])
    for stage in (["solve"] if advice else ["deep", "open"] if opened else ["open", "deep"]):  # เปิดเรื่องแล้ว -> ถามลึก
        fresh = [parts for parts in it[stage] if not _said(parts, used)]
        if fresh:
            best = max(fresh, key=lambda ps: _fit(it, ps, user_text))  # max คืนตัวแรกเมื่อคะแนนเท่ากัน (ลำดับเดิม)
            return stage, list(best)
    return None  # ใช้ครบแล้ว -> ให้ระบบเดิมตอบ


def reply(history: list[dict], draft: dict) -> dict | None:
    """คืน {'parts', 'counsel_id', 'counsel_stage', 'counsel_score'} หรือ None (ให้ใช้ร่างเดิม)"""
    last_info.clear()
    if not ENABLED or draft.get("is_crisis") or draft.get("layout") == "dialogue":
        return None
    intent = draft.get("intent") or ""
    if intent in SKIP_INTENTS or intent.startswith(SKIP_PREFIX):
        return None
    from .select_adapt import MANAGER_SOFT_ACTIONS
    plan = draft.get("plan") or {}
    if plan and plan.get("action") not in MANAGER_SOFT_ACTIONS:
        return None  # ผู้จัดการบทสนทนากำลังพาแยกเรื่อง/หาทางออกทีละขั้น ไม่ขัดจังหวะ
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    from .nlp import content_length
    if content_length(last) < 6:
        return None
    topic = draft.get("topic")
    from . import story as S
    before = " ".join(m["content"] for m in history[:-1] if m["sender"] == "user")
    if S.third_party(last, before):
        last_info.update(why="third_party")
        return None  # v44 คนที่สามในเรื่องแฟนนอกใจ: ผู้จัดการบทสนทนารู้เรื่องทั้งหมด คลังจะเข้าใจผิดเป็นเรื่องเพื่อน/โดนแกล้งออนไลน์
    iid, score = match(last, (topic, draft.get("secondary_topic")))
    how = "match"
    if iid is None:
        prev = _previous_item(history)
        if prev and content_length(last) >= 10 and (S.kinds_of(S.clean(last)) or NEW_EVENT.search(last)):
            last_info.update(score=round(score, 3), why="new_event")
            return None  # v44 ผู้ใช้เล่าเหตุการณ์ใหม่ ("เขาด่าเราต่อหน้าคนอื่นด้วย") -> ให้ระบบที่สะท้อนเรื่องใหม่ตอบ ไม่ถามคำถามถัดไปในคลังเฉยๆ
        if prev and (topic is None or topic in GROUP_TOPICS[ITEMS[prev]["group"]]):
            iid, how = prev, "follow"  # เล่าต่อเรื่องเดิม
    if iid is None:
        last_info.update(score=round(score, 3), why="no_match")
        return None
    used = {m["content"] for m in history if m["sender"] == "ai"}
    used_parts = {p for _s, _i, ps in _replies(ITEMS[iid]) for p in ps if any(p in u for u in used)}
    all_user = " ".join(m["content"] for m in history if m["sender"] == "user")
    picked = _pick_reply(ITEMS[iid], intent == "advice", used_parts, all_user)
    if not picked:
        last_info.update(item=iid, why="all_used")
        return None
    stage, parts = picked
    it = ITEMS[iid]
    d0 = (draft.get("parts") or [""])[0]
    extra = []
    if d0.startswith("ขอบคุณที่"):  # ผู้ใช้เพิ่งยอมเล่าหลังลังเล: เก็บกล่องขอบคุณของระบบเดิมไว้ก่อน
        extra.append(("head", d0))
    if it["safety"] and not any(it["safety"] in u for u in used):  # เรื่องเสี่ยงอันตราย: บอกช่องทางขอความช่วยเหลือครั้งแรก
        extra.append(("tail", it["safety"]))
    if extra and len(parts) + len(extra) > MAX_BUBBLES:
        parts = [parts[0], parts[-1]] if len(parts) >= 2 else parts  # ตัดกล่องกลาง เก็บกล่องสะท้อนความรู้สึกกับคำถามไว้
    for where, text in extra:
        if len(parts) >= MAX_BUBBLES:
            break  # ไม่พอที่ -> ข้อความความปลอดภัยจะขึ้นในรอบถัดไปแทน (ยังไม่ถูกนับว่าพูดแล้ว)
        parts = [text] + parts if where == "head" else parts + [text]
    last_info.update(item=iid, stage=stage, score=round(score, 3), how=how)
    return {"parts": parts, "counsel_id": iid, "counsel_stage": stage, "counsel_score": round(score, 3), "counsel_how": how}
