"""v39 "กฎก่อน แล้ว LLM ช่วยเลือกและเกลา" (select & adapt) — เรียกจาก ai.reply_to_chat เมื่อ RAG_MODE=v39

ลำดับต่อ 1 ข้อความ
  1) Crisis Gate (server.py + chatbot.py) วิกฤต/abuse ตอบข้อความตายตัว ไม่มาถึงไฟล์นี้เลย
  2) ระบบกฎร่างคำตอบ (v38) + ดูความมั่นใจ -> มั่นใจ = ส่งร่างเดิม (เท่า v38 ทุกตัวอักษร ไม่เรียก LLM)
  3) ไม่มั่นใจ -> ค้นคำตอบที่อนุมัติแล้ว (rag_v39) แล้วให้ LLM "เลือก 1 ตัว" (หรือร่างของระบบ)
     และปรับคำให้เข้ากับที่ผู้ใช้เล่าได้ไม่เกินราว 30%
  4) ด่านตรวจหลัง LLM (validate_adapt) ไม่ผ่านข้อใดข้อหนึ่ง -> ใช้ร่างของระบบ
LLM ไม่ได้แต่งคำตอบใหม่เอง: คำตอบสุดท้ายต้องคล้ายคำตอบที่ผู้พัฒนาอนุมัติแล้วตัวใดตัวหนึ่งเสมอ
"""
import json
import os
import re
import time
import threading
import urllib.error
import urllib.parse
import urllib.request

from . import rag_engine
from .chatbot import KNOWLEDGE, MAX_BUBBLES
from .privacy import scrub

TEMPERATURE = 0.25
MAX_CANDIDATES = 4            # คำตอบจากคลังกี่ตัว (+ ร่างของระบบอีก 1)
SIM_MIN = 0.55                # ความคล้าย (ชิ้นตัวอักษร) ระหว่างคำตอบที่เกลาแล้วกับตัวที่เลือก ต่ำกว่านี้ = แต่งใหม่เกินไป
LEN_RATIO = (0.6, 1.45)       # ความยาวหลังเกลาเทียบกับตัวที่เลือก
ECHO_MIN = 8                 # v40 ทวนคำผู้ใช้แบบเรียบเรียงใหม่ได้ ขอแค่ยังมีคำของผู้ใช้ต่อกันอย่างน้อย 8 ตัวอักษร (เดิมต้อง 60% ของที่ร่างทวน)
LEN_ADD_OK = 50              # v40 ร่างสั้นมาก (เช่น "อยากเล่าเพิ่มไหมครับ") ยาวขึ้นได้ไม่เกิน 50 ตัวอักษร เพื่อใส่รายละเอียดของผู้ใช้
MAX_CHARS = 600
CONF_SURE = 0.6               # ความมั่นใจหัวข้อของระบบกฎที่ถือว่า "มั่นใจ"
MANAGER_SOFT_ACTIONS = ("reflect", "detail", "listen", "ask_tried")  # ขั้นรับฟัง/สะท้อน: ถ้าหัวข้อไม่มั่นใจ ให้ LLM เทียบกับคลังได้
SPECIAL_INTENTS = ("thanks", "goodbye", "greeting", "empty", "casual", "ambiguous_check", "clarify")
ADVICE_WORDS = ("อย่างแรก", "อย่างที่สอง", "ลองทำ", "แนะนำให้", "ควรจะ", "ลองไป", "ลองคุย", "ลองบอก", "ลองเขียน", "ลองหา")
QUESTION_RE = re.compile(r"\?|ไหม|มั้ย|หรือเปล่า|รึเปล่า|อะไร|ยังไง|อย่างไร|แค่ไหน|ตรงไหน|เมื่อไหร่|หรือยัง")
COVERAGE = os.environ.get("LLM_COVERAGE", "wide")  # v40 wide = ให้ LLM ช่วยเกลาคำตอบที่ระบบกฎมั่นใจด้วย / narrow = แบบ v39 (เฉพาะตอนไม่มั่นใจ)
ADAPT_MIN_LEN = 20            # ข้อความต้องมีเนื้อหาอย่างน้อยเท่านี้ (ไม่นับคำลงท้าย) จึงคุ้มให้ LLM เกลาให้เข้ากับคำของผู้ใช้
ADAPT_SOURCES = ("keyword", "keyword+nlp", "root_cause", "context_shift", "gemini", "context")
HUMAN_CLAIM = ("ผมเป็นมนุษย์", "ผมเป็นคนจริง", "ผมเป็นนักจิตวิทยา", "ผมเป็นจิตแพทย์", "ผมเป็นหมอ", "ผมเป็นครู")
# v41 (ดูจากเหตุผลที่กรรมการให้ C แพ้ใน v40)
SHORT_TOPIC_LEN = 14          # ข้อความสั้นกว่านี้ (ไม่นับคำลงท้าย) = ระวังเป็นพิเศษตอนให้ LLM เลือกหัวข้อ
SLANG_DEATH_RE = re.compile(r"จะตาย|ตายห่า|ตายยย|ตายละ|ตายแล้ว|แทบตาย")
PREACHY = ("คุณค่าของคุณไม่ได้", "ไม่ได้วัดจาก", "ไม่ได้เป็นตัวกำหนดคุณค่า", "ไม่ได้แปลว่าคุณไม่มีค่า")
THANKS_BOX = "ขอบคุณที่"      # กล่องแรกของร่างที่ขอบคุณผู้ใช้ที่ยอมเล่า กรรมการชอบ ห้ามหาย
USER_GRAM = 4                 # ชิ้นตัวอักษรที่ใช้ดูว่า LLM หยิบคำของผู้ใช้มาเพิ่มจริงไหม
ECHO_KEEP = 0.7               # กล่องแรกที่เกลาแล้วต้องเหลือคำผู้ใช้ที่ทวนต่อกันอย่างน้อย 70% ของกล่องเดิม
NEW_INFO_MIN = 3
ECHO_FEELINGS = ("อาย", "เสียใจ", "โกรธ", "กลัว", "เหนื่อย", "เครียด", "เศร้า", "ผิดหวัง", "น้อยใจ", "เหงา",
                 "อึดอัด", "กังวล", "เจ็บ", "ร้องไห้", "ท้อ", "หงุดหงิด", "รำคาญ", "อิจฉา", "โดดเดี่ยว", "สับสน")           # ต้องมีคำของผู้ใช้ที่ใหม่ (ไม่มีในตัวเลือกเดิม) อย่างน้อยกี่ชิ้น จึงคุ้มที่จะใช้ฉบับที่เกลา
POLISH = os.environ.get("LLM_POLISH", "1") != "0"  # v41 ด่านเก็บกวาดหลัง LLM (ปิดได้ด้วย LLM_POLISH=0 ไว้เทียบผล)
POOL = os.environ.get("LLM_POOL", "1") != "0"      # v41 ไม่มีคำตอบที่คล้ายพอ -> ใช้คำตอบทั้งหมดของหัวข้อเดียวกัน (ปิดได้ด้วย LLM_POOL=0)


def confidence(draft: dict, history: list[dict]) -> str:
    """'high' = ส่งร่างของระบบกฎเลย (ไม่เรียก LLM) / 'low' = ลองค้นคลัง + ให้ LLM ช่วยเลือก"""
    return confidence_why(draft, history)[0]


def confidence_why(draft: dict, history: list[dict]) -> tuple[str, str]:
    """เหมือน confidence แต่บอกเหตุผลด้วย (ไว้วัดผลว่าข้อความส่วนใหญ่ไม่ถึง LLM เพราะอะไร)"""
    if draft.get("is_crisis") or draft.get("layout") == "dialogue" or draft.get("intent") in SPECIAL_INTENTS:
        return "high", "special:" + str(draft.get("intent") or draft.get("layout"))
    if (draft.get("intent") or "").startswith(("encourage_", "project_", "family_")):
        return "high", "intent:" + draft["intent"].split("_")[0]
    plan = draft.get("plan") or {}
    if plan and plan.get("action") not in MANAGER_SOFT_ACTIONS:
        return "high", "plan:" + str(plan.get("action"))  # ผู้จัดการบทสนทนา (manager.py) อยู่ในขั้นช่วยหาทางออก/แยกหลายเรื่อง
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    from .nlp import content_length
    if content_length(last) < 6:
        return "high", "short"  # ข้อความสั้นมาก ไม่มีเนื้อหาให้ค้น
    src, conf, topic = draft.get("topic_source"), draft.get("confidence"), draft.get("topic")
    if topic is None or src in ("story", "keyword-weak", "none"):
        return "low", "topic_unsure"
    if conf is not None and conf < CONF_SURE:
        return "low", "conf_low"
    if draft.get("secondary_topic") and (conf or 0) < 0.8 and len(last) >= 60:
        return "low", "multi_topic"  # ยาว หลายเรื่องปนกัน
    if COVERAGE == "wide" and src in ADAPT_SOURCES and content_length(last) >= ADAPT_MIN_LEN:
        return "adapt", "adapt:" + str(src)  # v40 ระบบกฎมั่นใจหัวข้อ: ให้ LLM เลือก/เกลาจากคำตอบหัวข้อเดียวกันเท่านั้น
    return "high", "sure:" + str(src)


def content_length_of(text: str) -> int:
    from .nlp import content_length
    return content_length(text)


def topic_classifier(prov: str):
    """v40 ตัวช่วยเลือกหัวข้อสำหรับ chatbot._detect_core (เรียกเฉพาะตอน keyword + NLP ไม่มั่นใจ)
    LLM เลือกได้แค่ชื่อหัวข้อที่มีใน KNOWLEDGE หรือ "none" ตอบอย่างอื่น/ล่ม -> None (ระบบกฎใช้ผลของตัวเองต่อ)"""
    from .ai import parse_topic, topic_prompt
    cache: dict = {}

    def classify(history, cands, prev_topic=None):
        key = (prev_topic, tuple(m["content"] for m in history if m["sender"] == "user")[-4:])
        if key in cache:
            return cache[key]
        last = key[1][-1] if key[1] else ""
        short = content_length_of(last) < SHORT_TOPIC_LEN
        if short and SLANG_DEATH_RE.search(last):
            return None  # v41 สแลง "...จะตาย" สั้นๆ (หิวจะตาย ปวดขาจะตาย) ไม่ใช่เรื่องที่ต้องเดาหัวข้อ ให้ระบบกฎถามเปิดตามเดิม
        system, prompt = topic_prompt(history, cands, prev_topic)
        t0 = time.perf_counter()
        try:
            picked = parse_topic(call_llm_json(prov, system, prompt, temperature=0.0))
        except Exception as err:  # noqa: BLE001
            print(f"LLM เลือกหัวข้อไม่สำเร็จ ใช้ผลของระบบกฎ: {type(err).__name__}: {err}")
            picked = None
        TOPIC_STATS["calls"] += 1
        TOPIC_STATS["ms"] += (time.perf_counter() - t0) * 1000
        cache[key] = picked
        return picked
    # v41 chatbot._detect_core ใช้: ข้อความสั้น (เช่น "เหนื่อยจังเลย") แล้ว LLM ตอบ "none" = ไม่แน่ใจ ไม่ลบหัวข้อที่ระบบกฎเดาไว้
    classify.none_unsure = lambda text: content_length_of(text) < SHORT_TOPIC_LEN
    return classify


TOPIC_STATS = {"calls": 0, "ms": 0.0}


def sim(a: str, b: str) -> float:
    from .nlp import features
    fa, fb = features(a), features(b)
    if not fa or not fb:
        return 0.0
    dot = sum(v * fb.get(g, 0) for g, v in fa.items())
    return dot / ((sum(v * v for v in fa.values()) ** 0.5) * (sum(v * v for v in fb.values()) ** 0.5))


def _common(a: str, b: str) -> int:
    """ความยาวข้อความที่ซ้ำกันยาวที่สุดระหว่าง a กับ b (ดูว่าทวนคำผู้ใช้ไหม)"""
    import difflib
    a, b = a.replace(" ", ""), b.replace(" ", "")
    return difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size


def validate_adapt(out: dict, cands: list[dict], user_text: str, intent: str | None) -> tuple[list[str], str]:
    """ด่านตรวจผลของ LLM คืน (กล่องข้อความ, "") ถ้าผ่าน หรือ ([], เหตุผล)"""
    from .ai import _ALLOWED_DIGITS, FORBIDDEN_PHRASES, _phone_like_numbers
    if not isinstance(out, dict):
        return [], "ไม่ใช่ JSON object"
    try:
        choice = int(out.get("choice"))
    except (TypeError, ValueError):
        return [], "ไม่มี choice"
    if not 0 <= choice < len(cands):
        return [], f"choice {choice} ไม่อยู่ในรายการ"
    parts = out.get("reply_parts")
    if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
        return [], "reply_parts ไม่ใช่รายการข้อความ"
    parts = [" ".join(p.split()) for p in parts if p.strip()]
    if " / " not in user_text and " / " not in " ".join(cands[choice]["parts"]):
        # v41 บางที LLM เอากล่องมาต่อกันด้วย " / " แบบในรายการตัวเลือก (กรรมการบอกว่าดูขัดตา) -> แยกกลับเป็นหลายกล่อง
        parts = [q.strip() for p in parts for q in p.split(" / ") if q.strip()]
    if not 1 <= len(parts) <= MAX_BUBBLES:
        return [], f"จำนวนกล่อง {len(parts)}"
    text, base = " ".join(parts), " ".join(cands[choice]["parts"])
    if len(text) > MAX_CHARS:
        return [], "ยาวเกิน"
    ratio = len(text) / max(len(base), 1)
    if not LEN_RATIO[0] <= ratio <= LEN_RATIO[1] and not (ratio > 1 and len(text) - len(base) <= LEN_ADD_OK):
        return [], f"ความยาวเปลี่ยนมาก ({ratio:.2f})"
    s = sim(text, base)
    if s < SIM_MIN:
        return [], f"แต่งใหม่เกินไป (คล้ายตัวที่เลือก {s:.2f})"
    for phrase in FORBIDDEN_PHRASES:
        if phrase in text and phrase not in base and phrase not in user_text:
            return [], f"มีคำต้องห้าม: {phrase}"
    nums, base_nums = _phone_like_numbers(text), _phone_like_numbers(base)
    if nums - base_nums - _phone_like_numbers(user_text):
        return [], f"มีเบอร์ที่ไม่ได้อนุญาต: {sorted(nums - base_nums)}"
    if (base_nums & _ALLOWED_DIGITS) - nums:
        return [], "ทำเบอร์สายด่วนในร่างหาย"
    if any(h in text for h in HUMAN_CLAIM):
        return [], "อ้างว่าเป็นมนุษย์/ผู้เชี่ยวชาญ"
    if intent != "advice":
        added = [w for w in ADVICE_WORDS if w in text and w not in base]
        if added:
            return [], f"เพิ่มคำแนะนำที่ผู้ใช้ไม่ได้ขอ {added}"
    q_out = sum(bool(QUESTION_RE.search(p)) for p in parts)
    q_base = sum(bool(QUESTION_RE.search(p)) for p in cands[choice]["parts"])
    if q_out > max(1, q_base):
        return [], f"ถามเกิน 1 ข้อ ({q_out})"
    draft = cands[0]["parts"]
    if q_out == 0 and any(QUESTION_RE.search(p) for p in draft):
        return [], "ร่างของระบบชวนคุยต่อ แต่คำตอบนี้ไม่มีคำถาม (บทสนทนาจะสะดุด)"
    echo = _common(draft[0], user_text) if draft else 0
    if echo >= 6 and _common(parts[0], user_text) < min(echo * 0.6, ECHO_MIN):
        return [], "ร่างทวนคำของผู้ใช้ในกล่องแรก แต่คำตอบนี้ทวนหาย"
    if re.search(r"\[[^\]]{1,15}\]", text) and not re.search(r"\[[^\]]{1,15}\]", base + user_text):
        return [], "มีช่องว่างแบบแม่แบบ เช่น [ชื่อ]"
    if "**" in text or "#" in text or re.search(r"^\s*[-•\d]+[.)]?\s", text):
        return [], "มีตัวหนา/หัวข้อ/ลิสต์"
    from .story import PEOPLE
    said = user_text + " " + base
    if any(p in text and p not in said for p in PEOPLE if len(p) >= 2 and p not in ("มีคน",)):
        return [], "พูดถึงคนที่ผู้ใช้ไม่ได้เล่า"
    return parts, ""


def _grams(s: str) -> set:
    s = re.sub(r"\s+", "", s)
    return {s[i:i + USER_GRAM] for i in range(len(s) - USER_GRAM + 1)}


def _echo_lost(p: str, b: str, user_text: str) -> bool:
    """กล่องแรกของตัวที่เลือกทวนคำผู้ใช้ยาว แต่ LLM ตัดคำสำคัญหรือความรู้สึกที่ผู้ใช้บอกทิ้ง"""
    echo_b = _common(b, user_text)
    if echo_b < 10:
        return False
    return _common(p, user_text) < ECHO_KEEP * echo_b or any(w in user_text and w in b and w not in p for w in ECHO_FEELINGS)


def polish(parts: list[str], chosen: dict, user_text: str) -> tuple[list[str], list[str]]:
    """v41 เก็บกวาดหลัง LLM โดยไม่แต่งคำใหม่ (ทำได้แค่ถอยกลับไปใช้คำเดิมของตัวที่เลือก หรือตัด 'ครับ' ที่เติมเกิน)
    1) กล่องที่ LLM แก้ แต่ไม่ได้หยิบคำของผู้ใช้มาเพิ่ม และไม่ได้ทำให้สั้นลง -> ใช้กล่องเดิม
       (กรรมการ v40 ไม่ชอบการเติม 'จน' 'ในขณะที่' 'ครับ' หรือเปลี่ยนคำที่ไม่ได้ช่วยอะไร)
    2) ผู้ใช้เรียกตัวเองว่า 'เรา' แต่กล่องที่เกลาเพิ่มคำว่า 'คุณ' -> ใช้กล่องเดิม / ผู้ใช้พูด 'เค้า' แต่ LLM เขียน 'เขา' -> คืนเป็น 'เค้า'
    3) เติม 'ครับ' ท้ายกล่องที่ตัวเลือกเดิมไม่มี -> ตัดออก
    คืน (กล่องข้อความ, บันทึกว่าแก้อะไร)"""
    base, out, notes = chosen["parts"], list(parts), []
    if len(out) != len(base):
        # v41 จำนวนกล่องเปลี่ยน แต่กล่องแรกทวนคำผู้ใช้หาย -> ใช้ตัวที่เลือกทั้งชุด (dataset:2:0 "โดนเพื่อนแกล้งฉีดน้ำ" หายไป)
        if out and base and _echo_lost(out[0], base[0], user_text):
            return list(base), ["echo_all"]
        return out, notes
    ug = _grams(user_text)
    for i, (p, b) in enumerate(zip(out, base)):
        if p == b:
            continue
        new_info = len((_grams(p) & ug) - _grams(b))
        if i == 0 and _echo_lost(p, b, user_text):
            out[i] = b  # v41 กล่องเดิมทวนคำผู้ใช้ยาว แต่ LLM ตัดคำสำคัญ ("โดนเพื่อนแกล้งฉีดน้ำ" -> "ที่โรงเรียนห้องน้ำ") หรือความรู้สึก ("อายมาก") ทิ้ง -> ใช้กล่องเดิม
            notes.append(f"echo{i}")
            continue
        if new_info < NEW_INFO_MIN and len(p) >= len(b) - 2:
            out[i] = b
            notes.append(f"revert{i}")
            continue
        if "เรา" in user_text and "คุณ" not in user_text and p.count("คุณ") > b.count("คุณ"):
            out[i] = b
            notes.append(f"pronoun{i}")
            continue
        if "เค้า" in user_text and "เขา" in p and "เขา" not in b:
            p = p.replace("เขา", "เค้า")
            notes.append(f"kao{i}")
        if re.search(r"ครับ\s*\??$", p) and not re.search(r"ครับ\s*\??$", b):
            p = re.sub(r"ครับ(\s*\??)$", r"\1", p).rstrip()
            notes.append(f"krub{i}")
        out[i] = p
    return out, notes


SYSTEM = (
    "คุณเป็น 'ผู้เลือกและเกลาคำตอบ' ของแชทบอทรับฟังวัยรุ่นไทย ไม่ใช่ผู้เขียนคำตอบใหม่\n"
    "งาน: อ่านข้อความล่าสุดของผู้ใช้ แล้วเลือกคำตอบจากรายการ 1 ตัวที่เข้ากับสิ่งที่ผู้ใช้เล่ามากที่สุด "
    "(ตัวเลือก 0 คือร่างของระบบ ใช้เมื่อไม่มีตัวไหนตรงกว่า)\n"
    "จากนั้นปรับคำของตัวที่เลือกเล็กน้อย (ไม่เกินราว 30%) ให้เข้ากับรายละเอียดที่ผู้ใช้เล่า เช่น ใช้คำเรียกเรื่องหรือคนแบบเดียวกับผู้ใช้\n"
    "กฎเหล็ก: คงความหมายและโครงสร้างเดิม ห้ามเพิ่มคำแนะนำ ข้อเท็จจริง หรือคำถามใหม่ ถามได้ไม่เกิน 1 ข้อ "
    "ห้ามวินิจฉัยโรค ห้ามพูดถึงยา ห้ามเพิ่มหรือแก้เบอร์โทร ห้ามอ้างว่าเป็นมนุษย์หรือนักจิตวิทยา ห้ามพูดถึงคนหรือเรื่องที่ผู้ใช้ไม่ได้เล่า "
    "ใช้ภาษาพูดอบอุ่น เรียกผู้ใช้ว่า 'คุณ' ลงท้าย 'ครับ' ไม่ใช้ตัวหนา หัวข้อ หรือลิสต์\n"
    "เวลาทวนคำของผู้ใช้ ให้ใช้คำและสรรพนามเดิมของผู้ใช้ (เช่น เรา เค้า แก) ไม่ต้องเปลี่ยนเป็น 'คุณ' แต่ถ้าผู้ใช้พิมพ์ผิด ให้ใช้คำที่สะกดถูกแบบในตัวเลือก และไม่ต้องเติมคำเชื่อมยาวๆ "
    "ไม่ต้องเติม 'ครับ' ตรงที่ตัวเลือกเดิมไม่มี ถ้าตัวที่เลือกเข้ากับผู้ใช้ดีอยู่แล้ว ไม่ต้องแก้คำเลย\n"
    "ถ้าผู้ใช้เล่าสั้นๆ หรือยังไม่ได้บอกสาเหตุ ให้เลือกตัวที่ถามเปิดกว้าง ไม่เดาสาเหตุแทนผู้ใช้ "
    "และไม่เลือกตัวที่สั่งสอนว่าผู้ใช้ควรคิดหรือรู้สึกอย่างไร ถ้าคำถามของร่าง (ตัวเลือก 0) เข้ากับเรื่องอยู่แล้ว ไม่ต้องเปลี่ยนไปใช้คำถามที่วิเคราะห์ความรู้สึกลึกกว่า\n"
    "ถ้าร่าง (ตัวเลือก 0) ทวนคำพูดของผู้ใช้ในกล่องแรก กล่องแรกของคุณต้องทวนคำพูดนั้นด้วย "
    "และถ้าร่างมีคำถามชวนคุยต่อ คำตอบของคุณต้องมีคำถาม 1 ข้อเสมอ (ถ้าตัวที่เลือกไม่มีคำถาม ให้ใช้ตัวเลือก 0 แทน)\n"
    'ตอบเป็น JSON เท่านั้น: {"choice": เลข, "reply_parts": ["กล่อง 1", "กล่อง 2"], "used_user_details": ["คำของผู้ใช้ที่หยิบมาใช้"]}\n'
    "reply_parts มี 1-3 กล่อง จำนวนกล่องเท่ากับตัวที่เลือก"
)


def build_prompt(history: list[dict], cands: list[dict], intent: str | None) -> str:
    convo = "\n".join(("ผู้ใช้: " if m["sender"] == "user" else "บอท: ") + m["content"] for m in history[-6:])
    lines = [f"[{i}] {c.get('about') or ''}\n    " + " / ".join(c["parts"]) for i, c in enumerate(cands)]
    ask = "ผู้ใช้ขอคำแนะนำ" if intent == "advice" else "ผู้ใช้ยังไม่ได้ขอคำแนะนำ (ห้ามเพิ่มคำแนะนำ)"
    # ตัดข้อมูลส่วนตัวออกก่อนส่งออกนอกโปรเซส (Ollama ในเครื่องก็ตัดเหมือนกัน เผื่อ OLLAMA_URL ชี้ไปเครื่องอื่น)
    return (f"บทสนทนาล่าสุด (ข้อความผู้ใช้อาจพิมพ์ผิด ใช้สแลง หรือพูดอ้อม):\n{scrub(convo)}\n\n{ask}\n\n"
            "ตัวเลือกคำตอบ (คั่นกล่องด้วย / ):\n" + "\n".join(lines))


CALL_LOG: list = []  # สถิติการเรียก Ollama (ใช้วัดความเร็ว)


def ollama_base() -> str:
    """v52: "localhost" บน Windows ลอง IPv6 (::1) ก่อน ถ้า Ollama ฟังแค่ 127.0.0.1 จะช้าเพิ่ม ~2 วิทุกครั้งที่เปิดการเชื่อมต่อใหม่"""
    return os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/").replace("://localhost:", "://127.0.0.1:")


def ollama_headers() -> dict:
    """header ของทุกคำขอไป Ollama: ถ้าตั้ง OLLAMA_KEY (ใช้ตอน Render เรียก Ollama บนคอมผ่าน ollama_gate.py) จะแนบรหัสลับไปด้วย"""
    h = {"content-type": "application/json", "user-agent": "jaidee-server"}
    key = os.environ.get("OLLAMA_KEY", "").strip()
    if key:
        h["x-jaidee-key"] = key
    return h


_conns = threading.local()  # v47 เก็บการเชื่อมต่อไว้ใช้ซ้ำ (ผ่าน tunnel https ไม่ต้องจับมือ TLS ใหม่ทุกข้อความ ประหยัด ~0.3-1 วินาที)
_NO_THINK: set = set()      # โมเดลที่ไม่รับพารามิเตอร์ think (จำไว้ จะได้ไม่ต้องโดน 400 แล้วส่งซ้ำทุกครั้ง)


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    """POST JSON แบบใช้การเชื่อมต่อเดิมซ้ำ (keep-alive) ต่อเธรด ถ้าการเชื่อมต่อเก่าหลุดจะต่อใหม่ให้ 1 ครั้ง"""
    import http.client
    u = urllib.parse.urlsplit(url)
    key = (u.scheme, u.netloc)
    body = json.dumps(payload).encode("utf-8")
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    for attempt in (0, 1):
        pool = getattr(_conns, "pool", None)
        if pool is None:
            pool = _conns.pool = {}
        conn = pool.get(key)
        if conn is None:
            cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            conn = pool[key] = cls(u.netloc, timeout=timeout)
        conn.timeout = timeout
        if conn.sock is not None:
            conn.sock.settimeout(timeout)
        try:
            conn.request("POST", path, body=body, headers={**ollama_headers(), "connection": "keep-alive"})
            r = conn.getresponse()
            data = r.read()
        except (http.client.RemoteDisconnected, http.client.CannotSendRequest, http.client.ResponseNotReady,
                ConnectionError, BrokenPipeError) as err:
            conn.close()
            pool.pop(key, None)
            if attempt:
                raise
            print(f"การเชื่อมต่อ Ollama เดิมหลุด ({type(err).__name__}) ต่อใหม่")
            continue
        except Exception:
            conn.close()
            pool.pop(key, None)
            raise
        if r.status >= 400:
            raise urllib.error.HTTPError(url, r.status, data[:200].decode("utf-8", "replace"), r.headers, None)
        return json.loads(data.decode("utf-8"))
    raise RuntimeError("unreachable")


def call_ollama_json(system: str, prompt: str, temperature: float = TEMPERATURE, timeout: float | None = None,
                     num_predict: int | None = None) -> dict:
    base = ollama_base()
    model = os.environ.get("OLLAMA_MODEL", "gemma2:latest")
    # v47 num_ctx 2048: gemma2 ลงการ์ดจอ 8 GB ได้ทั้งตัว (4096 ล้นไปใช้ CPU บางส่วน ช้าลง ~30-50%)
    opts = {"temperature": temperature, "num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "2048"))}
    if num_predict:
        opts["num_predict"] = num_predict  # เพดานความยาวคำตอบ กันโมเดลพูดยาวจนช้า
    payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
               "stream": False, "format": "json", "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "2h"), "options": opts}
    if model not in _NO_THINK and not model.startswith("gemma2"):
        payload["think"] = False
    t = timeout or float(os.environ.get("OLLAMA_TIMEOUT", "90"))
    t0 = time.perf_counter()
    try:
        res = _post_json(f"{base}/api/chat", payload, t)
    except urllib.error.HTTPError as err:
        if err.code != 400 or "think" not in payload:
            raise
        _NO_THINK.add(model)  # โมเดลรุ่นเก่าบางตัวไม่รับ "think" -> จำไว้แล้วลองใหม่โดยไม่ส่ง
        payload.pop("think")
        res = _post_json(f"{base}/api/chat", payload, t)
    CALL_LOG.append({"ms": round((time.perf_counter() - t0) * 1000), "in": res.get("prompt_eval_count"), "out": res.get("eval_count"),
                     "load_ms": round((res.get("load_duration") or 0) / 1e6), "pe_ms": round((res.get("prompt_eval_duration") or 0) / 1e6),
                     "gen_ms": round((res.get("eval_duration") or 0) / 1e6), "sys": system[:30]})
    del CALL_LOG[:-50]
    return json.loads(res["message"]["content"])


def ollama_startup_check() -> None:
    """ตอนเปิดเซิร์ฟเวอร์ (LLM_PROVIDER=ollama): เช็กว่า Ollama เปิดอยู่และมีโมเดลไหม แล้วโหลดโมเดลเข้าการ์ดจอไว้ก่อน
    ผู้ใช้คนแรกจะได้ไม่ต้องรอโหลดโมเดล ทำในเธรดแยก ไม่ทำให้เซิร์ฟเวอร์เปิดช้า"""
    base = ollama_base()
    model = os.environ.get("OLLAMA_MODEL", "gemma2:latest")
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/api/tags", headers=ollama_headers()), timeout=10) as r:
            names = {m.get("name") for m in json.loads(r.read().decode("utf-8")).get("models", [])}
    except urllib.error.HTTPError as err:
        hint = "รหัส OLLAMA_KEY ไม่ตรงกับในไฟล์ ollama_gate_key.txt" if err.code == 401 else f"HTTP {err.code}"
        print(f"⚠️ ติดต่อ Ollama ที่ {base} ไม่ได้ ({hint}) — แชทจะใช้ระบบกฎไปก่อน")
        return
    except Exception as err:
        print(f"⚠️ ติดต่อ Ollama ที่ {base} ไม่ได้ ({type(err).__name__}) — เปิดแอป Ollama (และ tunnel ถ้าใช้) ก่อน แชทจะใช้ระบบกฎไปก่อน")
        return
    if model not in names and f"{model}:latest" not in names:
        print(f"⚠️ ไม่พบโมเดล {model} ใน Ollama — รัน: ollama pull {model}  (ตอนนี้มี: {', '.join(sorted(n for n in names if n)) or '-'})")
        return
    try:
        body = json.dumps({"model": model, "messages": [], "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "2h"),
                           "options": {"num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "2048"))}}).encode("utf-8")
        req = urllib.request.Request(f"{base}/api/chat", data=body, method="POST", headers=ollama_headers())
        with urllib.request.urlopen(req, timeout=120) as r:
            r.read()
        print(f"✅ Ollama พร้อม: โหลด {model} เข้าหน่วยความจำแล้ว")
    except Exception as err:
        print(f"⚠️ โหลดโมเดล {model} ไม่สำเร็จ ({type(err).__name__}: {err}) — แชทจะใช้ระบบกฎไปก่อน")


# ---------------------------------------------------------------------
# v67 Ollama บนคอมล่ม (ปิดคอม / เน็ตหลุด / ปิดหน้าต่าง gate / ลิงก์ tunnel เปลี่ยน)
#   - ล่มครั้งเดียว -> พักไม่เรียก Ollama 60 วินาที (OLLAMA_RETRY_SECONDS) ผู้ใช้ไม่ต้องรอหมดเวลาทุกข้อความ
#     ระหว่างนั้นตอบด้วยระบบกฎ (ทุกจุดที่เรียกมีทางสำรองอยู่แล้ว) แล้วค่อยลอง Ollama ใหม่เอง
#   - ตั้ง LLM_FALLBACK=gemini (และมี GEMINI_API_KEY) -> ระหว่างล่มใช้ Gemini แทน (ข้อความถูกตัดข้อมูลส่วนตัวก่อนส่ง)
#     ค่าเริ่มต้นปิดไว้ เพราะแปลว่าข้อความแชตจะออกไปนอกคอมเครื่องนี้
#   - /api/health -> "llm" บอกสถานะ ผู้ดูแลจะรู้ว่าตอนนี้บอทใช้ AI อยู่หรือไม่
# ---------------------------------------------------------------------
class OllamaDown(RuntimeError):
    pass


_ollama = {"down_until": 0.0, "last_ok": 0.0, "last_error": "", "fails": 0, "fallback_calls": 0}


def _retry_seconds() -> float:
    try:
        return max(5.0, float(os.environ.get("OLLAMA_RETRY_SECONDS", "60")))
    except ValueError:
        return 60.0


def _fallback_ok() -> bool:
    if os.environ.get("LLM_FALLBACK", "").strip().lower() != "gemini":
        return False
    from .ai import _api_key
    return bool(_api_key())


def _outage(err: Exception) -> bool:
    """ข้อผิดพลาดแบบไหนนับว่า Ollama ล่ม: ติดต่อไม่ได้/หมดเวลา/HTTP error (ไม่ใช่ JSON ที่โมเดลตอบเพี้ยน)"""
    return not isinstance(err, (ValueError, KeyError, TypeError))


def _mark_down(err: Exception) -> None:
    code = getattr(err, "code", None)
    _ollama["last_error"] = f"{type(err).__name__}" + (f" {code}" if code else "")
    _ollama["fails"] += 1
    _ollama["down_until"] = time.time() + _retry_seconds()
    print(f"⚠️ Ollama ไม่ตอบ ({_ollama['last_error']}) พัก {int(_retry_seconds())} วินาที "
          + ("ใช้ Gemini แทนระหว่างนี้" if _fallback_ok() else "ตอบด้วยระบบกฎระหว่างนี้"))


def ollama_status() -> dict:
    """ใช้ใน /api/health (ไม่มีข้อมูลผู้ใช้ ไม่มีรหัสลับ)"""
    from .ai import llm_provider
    prov = llm_provider()
    out = {"provider": prov, "fallback": "gemini" if _fallback_ok() else "rule"}
    if prov == "gemini":  # g1
        from . import gemini_pool
        out["fallback"] = "ollama -> rule" if os.environ.get("LLM_FALLBACK", "").strip().lower() == "ollama" else "rule"
        out["gemini"] = gemini_pool.status()
        return out
    if prov != "ollama":
        return out
    now = time.time()
    if now < _ollama["down_until"]:
        out["ollama"] = f"down ({_ollama['last_error']}) ลองใหม่ใน {int(_ollama['down_until'] - now)} วินาที"
    elif _ollama["last_ok"]:
        out["ollama"] = f"ok (ตอบล่าสุด {int(now - _ollama['last_ok'])} วินาทีก่อน)"
    elif _ollama["fails"]:
        out["ollama"] = f"down ({_ollama['last_error']}) จะลองใหม่ข้อความถัดไป"
    else:
        out["ollama"] = "ยังไม่ได้เรียก"
    return out


# ---------------------------------------------------------------------
# v70 ปลุกโมเดลล่วงหน้าตอนผู้ใช้เปิดหน้าแชต / ล็อกอิน
#   วัดจริง (gemma4:e4b บนคอมเครื่องนี้): โมเดลอยู่ในการ์ดจอแล้ว ตอบ ~1 วินาที / ถูกปล่อยออกไปแล้ว ข้อความแรกรอ ~13.5 วินาที
#   (gate เก็บโมเดลไว้ 6 ชม. หลังข้อความล่าสุด, ปิดเปิดคอม/sleep ก็หลุด)
#   -> ตอนเปิดหน้าแชตสั่งโหลดโมเดลในเธรดแยก ระหว่างที่ผู้ใช้กำลังพิมพ์ข้อความแรก (ไม่ส่งข้อความผู้ใช้ไป แค่สั่งโหลด)
#   ถ้าเพิ่งใช้ได้ไม่เกิน 5 นาที ไม่ต้องปลุก / ติดต่อไม่ได้ -> ใช้ตัวตัดวงจรของ v67 (ข้อความแรกไม่ต้องรอหมดเวลา)
# ---------------------------------------------------------------------
WARM_EVERY = 300
_warm = {"at": 0.0, "busy": False}
_warm_lock = threading.Lock()


def _warm_run() -> None:
    try:
        model = os.environ.get("OLLAMA_MODEL", "gemma2:latest")
        body = json.dumps({"model": model, "messages": [], "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "2h"),
                           "options": {"num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "2048"))}}).encode("utf-8")
        req = urllib.request.Request(f"{ollama_base()}/api/chat", data=body, method="POST", headers=ollama_headers())
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=float(os.environ.get("OLLAMA_WARM_TIMEOUT", "60"))) as r:
            r.read()
        ms = round((time.perf_counter() - t0) * 1000)
        if ms > 2000:
            print(f"🔥 ปลุกโมเดล {model} ล่วงหน้าแล้ว ({ms} ms)")
        _ollama.update(last_ok=time.time(), down_until=0.0, fails=0, last_error="")
    except Exception as err:  # noqa: BLE001
        if _outage(err):
            _mark_down(err)
    finally:
        _warm["busy"] = False


def warm_async() -> str:
    """เรียกได้บ่อย คืนทันที: off / down / ready / warming"""
    from .ai import llm_provider
    if llm_provider() != "ollama" or os.environ.get("OLLAMA_WARM", "on").lower() == "off":
        return "off"
    now = time.time()
    if now < _ollama["down_until"]:
        return "down"
    with _warm_lock:
        if _warm["busy"]:
            return "warming"
        if now - _ollama["last_ok"] < WARM_EVERY or now - _warm["at"] < WARM_EVERY:
            return "ready"
        _warm.update(at=now, busy=True)
    threading.Thread(target=_warm_run, daemon=True).start()
    return "warming"


def _call_gemini_json(system: str, prompt: str, temperature: float) -> dict:
    from .ai import _call_gemini
    text = _call_gemini(system, [{"role": "user", "parts": [{"text": prompt}]}], max_tokens=2048,
                        temperature=temperature, timeout=int(os.environ.get("GEMINI_TIMEOUT", "20")), json_mode=True)
    m = re.search(r"\{[\s\S]*\}", text)
    return json.loads(m.group(0) if m else text)


# ---------------------------------------------------------------------
# g1 ใช้ Gemini เป็นตัวหลัก แล้วใช้ Ollama บนคอมเป็นตัวสำรอง (LLM_FALLBACK=ollama + OLLAMA_URL)
#   Gemini โควตาหมดทุกคีย์ / ตัวกรองไม่ตอบ / ล่ม -> ลอง Ollama (ถ้าไม่ได้พักอยู่) -> ไม่ได้อีก = ระบบกฎตอบ
#   ไม่ตั้ง = Gemini ไม่ได้ก็ใช้ระบบกฎเลย (ข้อความไม่ออกไปไหนเพิ่ม)
# ---------------------------------------------------------------------
def _ollama_backup_ok() -> bool:
    return (os.environ.get("LLM_FALLBACK", "").strip().lower() == "ollama" and bool(os.environ.get("OLLAMA_URL", "").strip())
            and time.time() >= _ollama["down_until"])


_src = threading.local()  # g5 ใครตอบคำเรียกล่าสุดของเธรดนี้ ("gemini" / "")
# g5 ระบบแบบย่อเขียนไว้สำหรับ Gemini; ถ้าตกไปใช้ Ollama สำรอง ให้ gemma ได้ระบบฉบับเต็ม (ฉบับย่อทำให้ gemma วนคำบ่อยกว่า)
# understand.py ลงทะเบียน {ระบบย่อ: ระบบเต็ม} ไว้ที่นี่
OLLAMA_SYSTEM_FOR: dict[str, str] = {}


def last_source() -> str:
    return getattr(_src, "value", "")


def _gemini_then_ollama(system: str, prompt: str, temperature: float, num_predict: int | None, timeout: float | None) -> dict:
    _src.value = ""
    total = float(timeout or float(os.environ.get("GEMINI_TIMEOUT", "20")))
    backup = _ollama_backup_ok()
    # g3 มีตัวสำรอง -> ให้ Gemini ไม่เกิน GEMINI_TIMEOUT_WITH_BACKUP (15 วิ) แล้วเหลือเวลาให้ Ollama
    #    (เดิม Gemini 25 วิ + Ollama อีก 25 วิ ผู้ใช้อาจรอเกือบนาที)
    t = min(total, float(os.environ.get("GEMINI_TIMEOUT_WITH_BACKUP", "15"))) if backup else total
    t0 = time.time()
    try:
        from .ai import _call_gemini
        text = _call_gemini(system, [{"role": "user", "parts": [{"text": prompt}]}], max_tokens=2048,
                            temperature=temperature, timeout=int(max(3, t)), json_mode=True)
        m = re.search(r"\{[\s\S]*\}", text)
        out = json.loads(m.group(0) if m else text)
        _src.value = "gemini"  # g5 คำตอบนี้มาจาก Gemini จริง (ใช้กับ risk ที่รวมการตรวจวิกฤตไว้ในคำเรียกเดียว)
        return out
    except (TimeoutError, OSError, ValueError) as err:  # GeminiExhausted / GeminiBlocked เป็น OSError, JSON เสีย = ValueError
        if not _ollama_backup_ok():
            raise
        print(f"Gemini ใช้ไม่ได้ ({type(err).__name__}) -> ใช้ Ollama บนคอมแทน")
        left = max(float(os.environ.get("OLLAMA_MIN_BACKUP_TIMEOUT", "10")), total - (time.time() - t0))
        try:
            out = call_ollama_json(OLLAMA_SYSTEM_FOR.get(system, system), prompt, temperature=temperature, timeout=left,
                                   num_predict=num_predict)
        except Exception as err2:  # noqa: BLE001
            if _outage(err2):
                _mark_down(err2)
            raise
        _ollama.update(last_ok=time.time(), down_until=0.0, fails=0, last_error="")
        _ollama["fallback_calls"] += 1
        return out


def call_llm_json(prov: str, system: str, prompt: str, temperature: float = TEMPERATURE,
                  num_predict: int | None = None, timeout: float | None = None) -> dict:
    _src.value = ""
    if prov == "ollama":
        if time.time() < _ollama["down_until"]:
            if _fallback_ok():
                _ollama["fallback_calls"] += 1
                return _call_gemini_json(system, prompt, temperature)
            raise OllamaDown("Ollama พักอยู่ (เพิ่งล่ม)")
        try:
            out = call_ollama_json(system, prompt, temperature=temperature, timeout=timeout, num_predict=num_predict)
        except Exception as err:  # noqa: BLE001
            if not _outage(err):
                _ollama["last_ok"] = time.time()  # ติดต่อได้ แค่คำตอบเพี้ยน
                raise
            _mark_down(err)
            if _fallback_ok():
                _ollama["fallback_calls"] += 1
                return _call_gemini_json(system, prompt, temperature)
            raise
        if _ollama["fails"] and _ollama["down_until"]:
            print("✅ Ollama กลับมาตอบได้แล้ว")
        _ollama.update(last_ok=time.time(), down_until=0.0, fails=0, last_error="")
        return out
    if prov == "gemini":
        return _gemini_then_ollama(system, prompt, temperature, num_predict, timeout)
    from .ai import _call_gemini
    text = _call_gemini(system, [{"role": "user", "parts": [{"text": prompt}]}], max_tokens=2048,
                        temperature=temperature, timeout=int(os.environ.get("GEMINI_TIMEOUT", "20")))
    m = re.search(r"\{[\s\S]*\}", text)
    return json.loads(m.group(0) if m else text)


def candidates(draft: dict, refs: list[dict]) -> list[dict]:
    """ตัวเลือก: [0] ร่างของระบบ + คำตอบที่อนุมัติแล้วจากคลัง (ผู้ใช้ขอคำแนะนำ -> ใส่ทางเลือก 2 ข้อแรก + คำเตือนความปลอดภัย)"""
    advice = draft.get("intent") == "advice"
    out = [{"parts": list(draft["parts"]), "about": "ร่างของระบบ", "topic": draft.get("topic"), "id": "draft"}]
    for r in refs:
        parts = list(r["reply_parts"])
        if advice and r.get("options"):
            parts = parts[:1] + [f"อย่างแรก {r['options'][0]}"] + ([f"อย่างที่สอง {r['options'][1]}"] if len(r["options"]) > 1 else [])
        if advice and r.get("safety"):
            parts = parts[:MAX_BUBBLES - 1] + [r["safety"]]
        ex = " | ".join(r.get("examples", [])[:2])
        out.append({"parts": [p for p in parts if p][:MAX_BUBBLES], "about": f"(ใช้กับเรื่องแบบ: {ex})" if ex else "",
                    "topic": r["topic"], "id": r["id"]})
    return out


def reply(history: list[dict], draft: dict, sentiment: str, meta: dict, result: dict, prov: str) -> dict:
    from . import rag_v39
    from .ai import _SAFETY_REASONS, _mark_safety_block, _model
    meta["route"] = "rule"
    level, why_conf = confidence_why(draft, history)
    meta["conf_reason"] = why_conf
    if level == "high":
        return {**result, "conf_reason": why_conf}
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    conf = draft.get("confidence")
    sure = draft.get("topic") if (conf is not None and conf >= CONF_SURE) or level == "adapt" else None  # ไม่มั่นใจหัวข้อ -> ไม่กรองตามหัวข้อ ให้ LLM เทียบเอง
    try:
        refs = rag_engine.retrieve(last, sure, draft.get("secondary_topic") if sure else None, sentiment,
                                   draft.get("intent"), n=MAX_CANDIDATES)
    except Exception as err:  # noqa: BLE001
        print(f"ค้นคลัง (v39) ไม่สำเร็จ: {type(err).__name__}: {err}")
        refs = []
    meta["rag_refs"] = [r["id"] for r in refs]
    meta["rag_layer"] = rag_v39.last_info.get("layer")
    used = {m["content"] for m in history if m["sender"] == "ai"}
    refs = [r for r in refs if r.get("reply_parts") and not all(p in used for p in r["reply_parts"])]  # ไม่ส่งคำตอบที่พูดไปแล้ว
    if level == "adapt" and sure:
        refs = [r for r in refs if r.get("topic") in (sure, None) and r.get("kind") != "fewshot"]  # มั่นใจหัวข้อ -> ห้ามเปลี่ยนเรื่อง
        if not refs and POOL and rag_v39.last_info.get("blocked") is None:
            # v41 ระบบกฎมั่นใจหัวข้อ แต่ไม่มีคำตอบไหนคล้ายพอ -> ให้ LLM เลือกจากคำตอบที่อนุมัติแล้วของหัวข้อเดียวกันทั้งหมด
            # (v40 ตรงนี้ใช้ร่างของระบบตรงๆ 82 ข้อความ บางข้อตอบไม่เข้าเรื่อง เช่น "เหนื่อยมาทั้งวันเลยสินะครับ")
            refs = [r for r in rag_v39.topic_pool(last, sure, draft.get("intent"), MAX_CANDIDATES)
                    if not all(p in used for p in r["reply_parts"])]
            meta["rag_refs"] = [r["id"] for r in refs]
            if refs:
                why_conf += "|topic_pool"
    if draft.get("intent") != "advice":
        refs = [r for r in refs if not any(w in " ".join(r["reply_parts"]) for w in PREACHY)]  # v41 ไม่ส่งตัวที่สั่งสอนเรื่องคุณค่า
    if not refs and (level == "adapt" or not (COVERAGE == "wide" and content_length_of(last) >= ADAPT_MIN_LEN)):
        return {**result, "conf_reason": why_conf + "|no_refs"}  # ไม่มีคำตอบในคลังที่เกี่ยว
    if not refs:
        why_conf += "|draft_only"  # v40 ไม่มีคำตอบในคลังที่ตรง: ให้ LLM เกลาร่างของระบบให้เข้ากับคำของผู้ใช้อย่างเดียว -> ร่างของระบบ (ไม่เรียก LLM)
    cands = candidates(draft, refs)
    t0 = time.perf_counter()
    try:
        out = call_llm_json(prov, SYSTEM, build_prompt(history, cands, draft.get("intent")))
        parts, why = validate_adapt(out, cands, last, draft.get("intent"))
    except Exception as err:  # noqa: BLE001  ล่ม ช้า JSON พัง -> ร่างของระบบ
        out, parts, why = None, [], f"เรียก LLM ไม่สำเร็จ: {type(err).__name__}: {err}"
    meta["llm_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    if not parts:
        print(f"select & adapt ไม่ผ่าน ({why}) ใช้ร่างของระบบ")
        meta["route"] = "fallback"
        if why.startswith(_SAFETY_REASONS):
            _mark_safety_block(why)
        return {**result, "route": "fallback", "fallback_reason": why, "llm_ms": meta["llm_ms"], "conf_reason": why_conf}
    ch = cands[int(out["choice"])]
    notes = []
    if POLISH:
        fixed, notes = polish(parts, ch, last)
        if notes:
            again, why2 = validate_adapt({"choice": out["choice"], "reply_parts": fixed}, cands, last, draft.get("intent"))
            if again:
                parts = again
            else:
                notes = [f"polish_skip:{why2}"]
        d0 = draft["parts"][0] if draft.get("parts") else ""
        if d0.startswith(THANKS_BOX) and not any(THANKS_BOX in p for p in parts) and len(parts) < MAX_BUBBLES:
            parts = [d0] + parts  # กล่องขอบคุณของร่าง (ข้อความตายตัวที่อนุมัติแล้ว) ไม่ให้หาย
            notes.append("thanks")
    meta["polish"] = notes
    out_meta = {**meta, "route": "rag_select", "choice": ch["id"], "conf_reason": why_conf}  # v41 บันทึกเหตุผลฉบับเต็ม (เช่น |topic_pool)
    if ch["id"] != "draft" and ch.get("topic") in KNOWLEDGE and (draft.get("topic") is None or (conf or 0) < CONF_SURE):
        out_meta["topic"], out_meta["topic_source"] = ch["topic"], "rag"  # RAG เข้าใจเรื่องที่กฎจับไม่ได้
    model = os.environ.get("OLLAMA_MODEL", "gemma2:latest") if prov == "ollama" else _model()
    return {**out_meta, "reply_text": "\n\n".join(parts), "reply_parts": parts,
            "model_name": f"rule-based+{prov}-select", "model_version": model}
