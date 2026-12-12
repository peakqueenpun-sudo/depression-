"""เลเยอร์เรียก AI สำหรับวิเคราะห์ความเสี่ยงหลังทำแบบประเมิน 9Q และตอบแชทบอท

ถ้ามี GEMINI_API_KEY ในไฟล์ .env ระบบจะเรียก Gemini จริงผ่าน HTTPS ตรงๆ ด้วย
urllib.request (ไม่ใช้ไลบรารี google-genai เพื่อไม่ต้อง pip install) ถ้าไม่มี key ระบบจะสลับไป
ใช้ตัวสำรอง (rule-based) โดยอัตโนมัติ เพื่อให้ demo รันได้ทันที

โทนของแชทบอท (ทั้งฝั่ง Gemini และฝั่งสำรอง) ตั้งใจให้ฟังดูเป็น "เพื่อนที่ไว้ใจได้" มากกว่า
บอทให้บริการทางการ — พูดกันเอง รับฟังก่อนแนะนำ และเสนอวิธีคลายเครียดง่ายๆ เมื่อเหมาะสม

หมายเหตุด้านความปลอดภัย: ถ้า Gemini บล็อกคำตอบเอง (เช่น ตัวกรองความปลอดภัยของ Google ทำงานกับ
ข้อความที่พูดถึงการทำร้ายตนเอง) โค้ดจะจับเป็น error แล้วสลับไปใช้ _reply_fallback ให้อัตโนมัติ
ซึ่งมีคำตอบสำหรับสถานการณ์วิกฤตพร้อมสายด่วน 1323 อยู่แล้ว ผู้ใช้จึงยังได้รับคำตอบที่ปลอดภัยเสมอ
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request

from .chatbot import KNOWLEDGE, MAX_BUBBLE_CHARS, MAX_BUBBLES, LAYOUT_LIMITS, MAX_LONG_CHARS, build_reply, split_to_bubbles
from .dialogues import dialogue_examples
from . import encourage as encourage_mod
from . import rag_engine
from .privacy import scrub
from .scenarios import examples_for, title_for
from .scoring import SEVERITY_LABEL_TH

GEMINI_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


def _claude_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()


def _use_claude() -> bool:
    """Claude: ตั้ง LLM_PROVIDER=claude และมี ANTHROPIC_API_KEY -> ทุกจุดที่เคยเรียก Gemini จะเรียก Claude แทน"""
    return os.environ.get("LLM_PROVIDER", "").strip().lower() == "claude" and bool(_claude_key())


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def _openrouter_key() -> str:
    return os.environ.get("OPENROUTER_API_KEY", "").strip()


def _use_openrouter() -> bool:
    """OpenRouter: ตั้ง LLM_PROVIDER=openrouter และมี OPENROUTER_API_KEY -> ทุกจุดที่เคยเรียก Gemini จะเรียก OpenRouter แทน"""
    return os.environ.get("LLM_PROVIDER", "").strip().lower() == "openrouter" and bool(_openrouter_key())


def _api_key() -> str:
    # คืนคีย์ของ LLM บนคลาวด์ที่ใช้อยู่ (ใช้เช็กว่า "มี LLM ไหม" ในหลายจุด)
    if _use_claude():
        return _claude_key()
    if _use_openrouter():
        return _openrouter_key()
    from .gemini_pool import keys
    return (keys() or [""])[0]  # g1: GEMINI_API_KEYS / GEMINI_KEYS_FILE (หลายคีย์) หรือ GEMINI_API_KEY


def _model() -> str:
    if _use_claude():
        return os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
    if _use_openrouter():
        return os.environ.get("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
    from .gemini_pool import model
    return model()  # g1: GEMINI_MODELS / GEMINI_MODEL (ค่าเริ่มต้น gemini-3.5-flash-lite โควตาฟรีมากกว่า)


def ai_mode() -> str:
    if _use_claude():
        return "claude"
    if _use_openrouter():
        return "openrouter"
    return "gemini" if _api_key() else "rule-based-fallback"


def llm_provider() -> str:
    """v39 LLM ที่ใช้กับแชท: gemini | ollama | none
    ไม่ได้ตั้ง LLM_PROVIDER -> ทำแบบเดิม (มี GEMINI_API_KEY = gemini, ไม่มี = none)"""
    if getattr(_rule_only, "on", False):
        return "none"  # g9 ผู้ใช้ส่งถี่เกิน (chat_limit soft) -> คำขอนี้ตอบด้วยระบบกฎ ไม่เปลืองโควตา LLM
    p = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if p == "claude":
        return "claude" if _use_claude() else "none"
    if p == "openrouter":
        return "openrouter" if _use_openrouter() else "none"
    if p not in ("gemini", "ollama", "none"):
        p = "gemini" if _api_key() else "none"
    if p == "gemini" and not _api_key():
        p = "none"
    return p


def _to_chat_messages(contents: list[dict]) -> list[dict]:
    """แปลง contents แบบ Gemini -> messages แบบ user/assistant (ตัดข้อมูลส่วนตัว รวมข้อความ role เดียวกันที่ติดกัน)"""
    messages: list[dict] = []
    for c in contents:
        role = "assistant" if c.get("role") == "model" else "user"
        text = scrub("".join(p.get("text", "") for p in c.get("parts", [])))
        if not text.strip():
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + text
        else:
            messages.append({"role": role, "content": text})
    if not messages or messages[0]["role"] != "user":
        messages.insert(0, {"role": "user", "content": "(เริ่มบทสนทนา)"})
    return messages


def _call_openrouter(system: str, contents: list[dict], max_tokens: int, temperature: float = 0.7, timeout: int = 30) -> str:
    """เรียก OpenRouter (รูปแบบเดียวกับ OpenAI chat completions) ด้วย urllib ล้วน"""
    messages = [{"role": "system", "content": system}] + _to_chat_messages(contents)
    body = {"model": _model(), "max_tokens": max_tokens, "temperature": temperature, "messages": messages}
    req = urllib.request.Request(
        OPENROUTER_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {_openrouter_key()}",
            "x-title": "Jaidee",  # ชื่อแอปที่จะเห็นในหน้า Activity ของ OpenRouter
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "error" in data:
        raise RuntimeError(f"OpenRouter error: {data['error']}")
    choice = data["choices"][0]
    text = choice.get("message", {}).get("content") or ""
    if choice.get("finish_reason") == "length":
        print("คำเตือน: OpenRouter ตอบถูกตัดเพราะ max_tokens หมด — ลองเพิ่มค่า max_tokens")
        cut = max(text.rfind(c) for c in ("?", "!", "ๆ ", "\n", " ", "ะ", "นะ"))
        if cut > len(text) * 0.5:
            text = text[: cut + 1]
    return text


def _call_claude(system: str, contents: list[dict], max_tokens: int, temperature: float = 0.7, timeout: int = 30) -> str:
    """เรียก Claude (Anthropic Messages API) ด้วย urllib ล้วน รับ contents รูปแบบเดียวกับ Gemini แล้วแปลงให้"""
    messages: list[dict] = []
    for c in contents:
        role = "assistant" if c.get("role") == "model" else "user"
        text = scrub("".join(p.get("text", "") for p in c.get("parts", [])))  # ตัดข้อมูลส่วนตัวเหมือนฝั่ง Gemini
        if not text.strip():
            continue
        if messages and messages[-1]["role"] == role:  # Claude ต้องสลับ user/assistant -> รวมข้อความที่ติดกัน
            messages[-1]["content"] += "\n" + text
        else:
            messages.append({"role": role, "content": text})
    if not messages or messages[0]["role"] != "user":  # Claude ต้องเริ่มด้วยข้อความของผู้ใช้
        messages.insert(0, {"role": "user", "content": "(เริ่มบทสนทนา)"})

    def send(with_temperature: bool) -> dict:
        body = {"model": _model(), "max_tokens": max_tokens, "system": system, "messages": messages}
        if with_temperature:
            body["temperature"] = temperature
        req = urllib.request.Request(
            ANTHROPIC_URL,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "content-type": "application/json",
                "x-api-key": _claude_key(),
                "anthropic-version": "2023-06-01",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        body = send(True)
    except urllib.error.HTTPError as err:
        if err.code != 400:
            raise
        body = send(False)  # บางโมเดลไม่รับ temperature -> ลองใหม่โดยไม่ส่ง

    text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    if body.get("stop_reason") == "max_tokens":
        print("คำเตือน: Claude ตอบถูกตัดเพราะ max_tokens หมด — ลองเพิ่มค่า max_tokens")
        cut = max(text.rfind(c) for c in ("?", "!", "ๆ ", "\n", " ", "ะ", "นะ"))
        if cut > len(text) * 0.5:
            text = text[: cut + 1]
    return text


def _call_gemini(system: str, contents: list[dict], max_tokens: int, temperature: float = 0.7, timeout: int = 30,
                 json_mode: bool = False) -> str:
    if _use_claude():  # ตั้ง LLM_PROVIDER=claude -> ส่งไป Claude แทน (ฟังก์ชันอื่นไม่ต้องแก้)
        return _call_claude(system, contents, max_tokens, temperature, timeout)
    if _use_openrouter():  # ตั้ง LLM_PROVIDER=openrouter -> ส่งไป OpenRouter แทน
        return _call_openrouter(system, contents, max_tokens, temperature, timeout)
    # temperature สูง = คำตอบสุ่ม/หลากหลายขึ้น (เหมาะกับแชทที่อยากให้ฟังดูเป็นธรรมชาติ ไม่พูดซ้ำเดิม)
    # temperature ต่ำ = คำตอบนิ่ง/คาดเดาได้มากขึ้น (เหมาะกับงานที่ต้องการโครงสร้างแน่นอน เช่น การตอบเป็น JSON)
    # topP/topK ช่วยจำกัดขอบเขตคำที่โมเดลจะสุ่มเลือกต่อไป ไม่ให้หลุดจนคำตอบแปลกเกินไป
    # g1: ส่งผ่าน gemini_pool (หลายคีย์ + พักคีย์ที่โควตาหมด) คีย์อยู่ในหัวข้อ ไม่อยู่ใน URL
    from . import gemini_pool
    # ความเป็นส่วนตัว: ตัดเบอร์โทร อีเมล ชื่อโรงเรียน ฯลฯ ออกจากข้อความทุกครั้งก่อนส่งออกนอกเครื่อง (ดู privacy.py)
    contents = [{**c, "parts": [{**p, "text": scrub(p["text"])} if "text" in p else p for p in c.get("parts", [])]}
                for c in contents]
    body = gemini_pool.generate(system, contents, max_tokens, temperature, timeout, json_mode=json_mode)
    text, finish = gemini_pool.text_of(body)
    # ถ้าโดนตัดเพราะ token หมด ให้ตัดเหลือถึงท้ายประโยคสุดท้ายที่จบสมบูรณ์ ดีกว่าให้ขาดกลางคำ (JSON ไม่ตัด ให้ผู้เรียกกู้เอง)
    if finish == "MAX_TOKENS" and not json_mode:
        print("คำเตือน: Gemini ตอบถูกตัดเพราะ maxOutputTokens หมด — ลองเพิ่มค่า max_tokens")
        cut = max(text.rfind(c) for c in ("?", "!", "ๆ ", "\n", " ", "ะ", "นะ"))
        if cut > len(text) * 0.5:
            text = text[: cut + 1]
    return text


# ---------------------------------------------------------------------
# 1) วิเคราะห์ความเสี่ยงจากผลแบบประเมิน 9Q
# ---------------------------------------------------------------------
def analyze_assessment(answers: list[dict], total_score: int, severity_level: str, self_harm_risk_flag: bool) -> dict:
    if _api_key():
        try:
            return _analyze_with_gemini(answers, total_score, severity_level, self_harm_risk_flag)
        except Exception as err:  # v29 พังแบบไหนก็ได้ (เน็ต รูปแบบคำตอบแปลก ฯลฯ) -> ใช้ fallback ไม่ให้ผู้ใช้เห็น error
            print(f"เรียก Gemini ไม่สำเร็จ ใช้ fallback แทน: {type(err).__name__}: {err}")
    return _analyze_fallback(total_score, severity_level, self_harm_risk_flag)


def _as_text(value) -> str:
    """v29 Gemini บางครั้งตอบคำแนะนำเป็นลิสต์ ["...", "..."] แทนข้อความ -> รวมเป็นข้อความทีละบรรทัด
    (เดิมส่งลิสต์ลงฐานข้อมูลตรงๆ แล้ว SQLite บันทึกไม่ได้ ทำให้กดส่งแบบประเมินไม่สำเร็จ)"""
    if isinstance(value, list):
        return "\n".join(f"• {str(v).strip().lstrip('•-').strip()}" for v in value if str(v).strip())
    return str(value).strip() if value is not None else ""


def _krab(text: str) -> str:
    """g3 เปลี่ยน ค่ะ/คะ ท้ายคำเป็น ครับ (ไม่แตะ "คะแนน")"""
    text = re.sub(r"ค่ะ", "ครับ", text)
    return re.sub(r"คะ(?=\s|$|[?!.,)\]])", "ครับ", text)


def _analyze_with_gemini(answers, total_score, severity_level, self_harm_risk_flag) -> dict:
    answers_text = "\n".join(
        f"ข้อ {a['question_no']}: {a['question_text_th']} → ตอบระดับ {a['option_value']}/3" for a in answers
    )
    system = (
        "คุณเป็นผู้ช่วยด้านสุขภาพจิตในแอปคัดกรองโรคซึมเศร้า (ไม่ใช่แพทย์) "
        "สรุปผลแบบประเมิน 9Q ให้ผู้ใช้เข้าใจง่ายด้วยน้ำเสียงเห็นอกเห็นใจ ไม่ตัดสิน "
        "และให้คำแนะนำการดูแลตนเองเบื้องต้นที่ปลอดภัย ห้ามวินิจฉัยโรคหรือจ่ายยา\n"
        'ตอบกลับเป็น JSON เท่านั้นตามรูปแบบ: {"risk_label": "low_risk|at_risk|high_risk", '
        '"risk_probability": 0-1, "summary_text": "...", "recommendation_text": "..."}\n'
        "ทุกข้อความเป็นภาษาไทย (summary_text ~2-3 ประโยค, recommendation_text เป็นคำแนะนำ 3-5 ข้อ) "
        "ลงท้ายด้วย \"ครับ\" เท่านั้น ห้ามใช้ \"ค่ะ/คะ\""  # g3 ให้ตรงกับบอทที่พูด "ครับ"
    )
    user = (
        f"คะแนนรวม: {total_score}/27\n"
        f"ระดับความรุนแรงตามเกณฑ์ 9Q: {SEVERITY_LABEL_TH[severity_level]}\n"
        f"มีสัญญาณเสี่ยงทำร้ายตนเอง (ข้อ 9): "
        f"{'ใช่ — ต้องเน้นย้ำสายด่วน 1323 ในคำแนะนำ' if self_harm_risk_flag else 'ไม่มี'}\n\n"
        f"คำตอบรายข้อ:\n{answers_text}"
    )

    # temperature ต่ำๆ ตรงนี้ตั้งใจ — งานนี้ต้องได้ JSON ที่โครงสร้างถูกต้องแน่นอนทุกครั้ง
    # ไม่ต้องการความ "สร้างสรรค์" แบบแชท เดี๋ยว parse ไม่ออก
    text = _call_gemini(system, [{"role": "user", "parts": [{"text": user}]}], max_tokens=2048, temperature=0.3)
    match = re.search(r"\{[\s\S]*\}", text)
    parsed = json.loads(match.group(0) if match else text)
    if not isinstance(parsed, dict):
        raise ValueError("Gemini ไม่ได้ตอบเป็น JSON object")
    summary, reco = _as_text(parsed.get("summary_text")), _as_text(parsed.get("recommendation_text"))
    summary, reco = _krab(summary), _krab(reco)  # g3 Gemini ชอบลงท้าย "นะคะ" แต่บอทพูด "ครับ"
    if not summary or not reco:
        raise ValueError("Gemini ตอบไม่มีสรุปหรือคำแนะนำ")
    label = parsed.get("risk_label")
    fallback = _analyze_fallback(total_score, severity_level, self_harm_risk_flag)
    if label not in ("low_risk", "at_risk", "high_risk") or (self_harm_risk_flag and label != "high_risk"):
        label = fallback["risk_label"]  # ระดับความเสี่ยงยึดเกณฑ์ของระบบเราเมื่อ Gemini ตอบแปลกหรือต่ำกว่าเกณฑ์
    try:
        prob = round(min(1.0, max(0.0, float(parsed.get("risk_probability")))), 3)
    except (TypeError, ValueError):
        prob = fallback["risk_probability"]
    if self_harm_risk_flag and "1323" not in reco:
        reco += "\n• หากรู้สึกไม่ปลอดภัยหรือมีความคิดทำร้ายตนเอง โทรสายด่วนสุขภาพจิต 1323 ได้ตลอด 24 ชั่วโมง"

    return {
        "risk_label": label,
        "risk_probability": prob,
        "summary_text": summary,
        "recommendation_text": reco,
        "model_name": ai_mode(),
        "model_version": _model(),
    }


def _analyze_fallback(total_score, severity_level, self_harm_risk_flag) -> dict:
    if self_harm_risk_flag or severity_level == "severe":
        risk_label = "high_risk"
    elif severity_level == "moderate":
        risk_label = "at_risk"
    else:
        risk_label = "low_risk"

    risk_probability = round(min(1.0, max(0.0, total_score / 27)), 3)

    summary_text = (
        f'คะแนนรวมของคุณอยู่ที่ {total_score} จาก 27 คะแนน ซึ่งจัดอยู่ในระดับ '
        f'"{SEVERITY_LABEL_TH[severity_level]}" ตามเกณฑ์ 9Q ของกรมสุขภาพจิต'
        + (
            "และคำตอบของคุณมีสัญญาณที่บ่งชี้ความคิดทำร้ายตนเอง ซึ่งเป็นเรื่องที่ควรได้รับการดูแลโดยเร็ว"
            if self_harm_risk_flag
            else ""
        )
    )

    base_tips = [
        "ลองพูดคุยกับคนที่ไว้ใจได้ เช่น ครอบครัวหรือเพื่อนสนิท",
        "พยายามนอนหลับให้เพียงพอและเป็นเวลา",
        "ออกกำลังกายเบาๆ หรือเดินเล่นกลางแจ้งอย่างน้อยวันละ 15-20 นาที",
        "ลองบันทึกความรู้สึกประจำวันเพื่อสังเกตตัวเอง",
    ]
    urgent_tips = [
        "หากรู้สึกไม่ปลอดภัยหรือมีความคิดทำร้ายตนเอง โทรสายด่วนสุขภาพจิต 1323 ได้ตลอด 24 ชั่วโมง โดยไม่มีค่าใช้จ่าย",
        "ควรปรึกษาจิตแพทย์หรือนักจิตวิทยาโดยเร็วที่สุด ไม่ต้องรอให้อาการแย่ลง",
        "หลีกเลี่ยงการอยู่คนเดียวในช่วงที่รู้สึกแย่มาก แจ้งคนใกล้ตัวให้ช่วยดูแล",
    ]

    if self_harm_risk_flag or severity_level == "severe":
        tips = urgent_tips + base_tips[:2]
    elif severity_level == "moderate":
        tips = base_tips + ["ลองปรึกษาผู้เชี่ยวชาญด้านสุขภาพจิตเพื่อรับคำแนะนำเพิ่มเติม"]
    else:
        tips = base_tips

    return {
        "risk_label": risk_label,
        "risk_probability": risk_probability,
        "summary_text": summary_text,
        "recommendation_text": "\n".join(f"• {t}" for t in tips),
        "model_name": "rule-based-fallback",
        "model_version": "v1",
    }


# ---------------------------------------------------------------------
# 2) ตอบแชทบอทระบายความรู้สึก
#
# บุคลิกที่ตั้งใจให้เป็น: เพื่อนที่ไว้ใจได้ ไม่ใช่บอทบริการลูกค้า — รับฟังก่อนเสมอ พูดกันเอง
# เสนอวิธีคลายเครียดง่ายๆ เมื่อเหมาะสม (ไม่ยัดเยียด) และส่งต่อสายด่วน 1323 ทันทีเมื่อเข้าข่ายวิกฤต
# ---------------------------------------------------------------------
# บันทึกว่า "รอบนี้ด่านตรวจความปลอดภัยต้องทิ้งคำตอบของ Gemini" ไหม (แยกตาม thread เพราะเซิร์ฟเวอร์รับหลายคำขอพร้อมกันได้)
_guard = threading.local()
_rule_only = threading.local()  # g9 ตั้งโดย server เมื่อผู้ใช้ส่งถี่เกิน (chat_limit)
# เหตุผลจาก check_generated_reply ที่นับว่าเป็นเรื่อง "ความปลอดภัย" (ไม่ใช่แค่รูปแบบ/ความยาว)
_SAFETY_REASONS = ("มีคำต้องห้าม", "มีเบอร์ที่ไม่ได้อนุญาต", "ทำเบอร์สายด่วนในร่างหาย")


# ---------------------------------------------------------------------
# v38 Hybrid Pipeline: Crisis Gate (crisis.py) -> หัวข้อ/เจตนา (chatbot.py, situation.py, nlp.py)
# -> RAG ค้นแนวทาง 3 อันดับ (rag_engine.py) -> Gemini เรียบเรียงในกรอบแนวทาง (temperature ต่ำ) -> ด่านตรวจคำตอบ
# ---------------------------------------------------------------------
LLM_TEMPERATURE = 0.25  # ต่ำ = ตอบนิ่ง ตรงกรอบ ไม่แต่งเกิน (เดิม 0.6-0.7)
_GROUNDED_RULES = (
    "กฎเหล็ก (ต้องทำตามทุกข้อ): "
    "1) ห้ามวินิจฉัยโรค ห้ามพูดถึงยาหรือการรักษา ห้ามให้คำแนะนำทางการแพทย์ "
    "2) ห้ามสั่งสอนหรือให้คำแนะนำที่ผู้ใช้ไม่ได้ขอ เน้นสะท้อนความรู้สึกให้ตรงกับสิ่งที่ผู้ใช้พิมพ์ ไม่พูดนอกเรื่อง "
    "3) ยึดน้ำเสียง โครงสร้าง และขอบเขตจาก [Reference Guidelines] และร่างของระบบเท่านั้น ห้ามแต่งเรื่อง ห้ามเพิ่มข้อเท็จจริงที่ผู้ใช้ไม่ได้เล่า "
    "4) ถ้าไม่มีแนวทางที่เกี่ยวข้อง ให้ตอบรับฟังเรียบๆ และถามคำถามปลายเปิดเบาๆ 1 ข้อ\n"
)


def _rag_refs(history: list[dict], draft: dict, sentiment: str) -> list[dict]:
    """ค้นแนวทางจากคลัง (พังแบบไหนก็คืนรายการว่าง แชทยังตอบได้ตามปกติ)"""
    last = next((m["content"] for m in reversed(history) if m["sender"] == "user"), "")
    try:
        return rag_engine.retrieve(last, draft.get("topic"), draft.get("secondary_topic"), sentiment, draft.get("intent"))
    except Exception as err:  # noqa: BLE001
        print(f"ค้นแนวทาง (RAG) ไม่สำเร็จ: {type(err).__name__}: {err}")
        return []


def _grounding(draft: dict | None) -> str:
    return rag_engine.format_block((draft or {}).get("rag_refs") or []) + _GROUNDED_RULES


def _mark_safety_block(reason: str) -> None:
    _guard.blocked = True
    print(f"🛡️ ด่านตรวจความปลอดภัยทิ้งคำตอบของ Gemini: {reason}")


def reply_to_chat(history: list[dict], sentiment: str, safety: dict | None = None) -> dict:
    """ระบบเราเป็นตัวหลัก: chatbot.build_reply() ร่างคำตอบจากคลังความรู้ และคุมรูปแบบ/ความยาว/ความปลอดภัย
    - ขอคำแนะนำ ("ควรทำไงดี"): ให้ Gemini เป็นคน "คิดคำแนะนำ" ให้ตรงกับเรื่องที่ผู้ใช้เล่า โดยดูคลังของเราเป็นแนวทาง
    - ระบาย: Gemini แค่เรียบเรียงร่างของเราให้เป็นธรรมชาติ
    - ภาวะวิกฤต: ใช้ข้อความตายตัวที่ปลอดภัยเสมอ ไม่ส่งให้ AI แต่ง
    ถ้าไม่มี key, Gemini พัง หรือคำตอบของ Gemini ไม่ผ่านการตรวจ -> ใช้ร่างของระบบเราแทน
    ผลลัพธ์มีข้อมูลประกอบ (intent, topic, safety_blocked) ไว้ทำ analytics ด้วย"""
    _guard.blocked = False
    used_replies = {m["content"] for m in history if m["sender"] == "ai"}
    prov = llm_provider()
    v39 = rag_engine.rag_mode() == "v39"
    if v39 and sentiment != "crisis" and history and history[-1].get("sender") == "user":
        from . import rag_v39
        rag_v39.prefetch(history[-1].get("content", ""))  # g9: เริ่มขอเวกเตอร์ Gemini ล่วงหน้า (ไม่มีผลถ้า EMBED_PROVIDER=none)
    # ด่านที่ 3 ของการจับหัวข้อ: ส่งตัวช่วยของ Gemini ไปให้ chatbot ใช้ "เฉพาะตอนที่ keyword + NLP ไม่มั่นใจ"
    # v39: ใช้เฉพาะเส้นทางแบบ v38 (RAG_MODE=v38) ส่วน v39 ให้ RAG + LLM ช่วยเฉพาะตอนระบบกฎไม่มั่นใจแทน
    classifier = classify_topic_with_gemini if prov in ("gemini", "claude", "openrouter") and not v39 and sentiment != "crisis" else None
    from . import understand
    v47 = understand.enabled(prov)
    if v47:
        classifier = None  # v47 การเรียก LLM ครั้งเดียวเลือกหัวข้อให้ด้วย ไม่ต้องเรียกแยกอีกรอบ
    elif v39 and prov in ("gemini", "claude", "openrouter", "ollama") and sentiment != "crisis" and os.environ.get("LLM_TOPIC", "1") != "0":
        from .select_adapt import topic_classifier
        classifier = topic_classifier(prov)  # v40: LLM ช่วยเลือกหัวข้อ (จากรายการที่มีเท่านั้น) เฉพาะตอน keyword + NLP ไม่มั่นใจ
    draft = build_reply(history, sentiment, used_replies, classifier, safety)
    meta = {"layout": draft["layout"], "intent": draft["intent"], "topic": draft.get("topic"),
            "secondary_topic": draft.get("secondary_topic"), "confidence": draft.get("confidence"),
            "topic_source": draft.get("topic_source", "none"), "dialogue_id": draft.get("dialogue_id")}
    result = {**meta, "reply_text": draft["reply_text"], "reply_parts": draft["parts"], "model_name": "rule-based", "model_version": "v29"}

    def finish(out):
        out["safety_blocked"] = bool(getattr(_guard, "blocked", False))
        out["rag_refs"] = meta.get("rag_refs", [])  # v38 แนวทางที่ค้นได้ (ว่าง = ไม่ได้ส่งให้ Gemini หรือไม่มีที่ตรง)
        out.setdefault("route", meta.get("route", "rule"))  # v39 ตอบจากทางไหน: rule / rag_select / fallback
        out.setdefault("llm_ms", meta.get("llm_ms"))
        return out

    # v43 ข้อความตรงกับสถานการณ์ในคลังบทให้คำปรึกษา 10 หัวข้อ -> ใช้คำตอบที่ผู้พัฒนาเขียนไว้ตามที่เขียน (ไม่ส่งให้ LLM แต่งใหม่)
    if not draft["is_crisis"]:
        try:
            from . import counsel
            c = counsel.reply(history, draft) if counsel.active(llm_provider()) else None
        except Exception as err:  # noqa: BLE001  คลังมีปัญหา -> ระบบเดิมตอบ
            print(f"คลังบทให้คำปรึกษาใช้ไม่ได้: {type(err).__name__}: {err}")
            c = None
        if c:
            meta.update(route="counsel", counsel_id=c["counsel_id"], counsel_stage=c["counsel_stage"],
                        counsel_score=c["counsel_score"], counsel_how=c["counsel_how"])
            item = counsel.ITEMS[c["counsel_id"]]
            if draft.get("topic") is None or (draft.get("confidence") or 0) < 0.5:
                meta.update(topic=item["topic"], topic_source="counsel")  # ระบบกฎไม่แน่ใจหัวข้อ แต่คลังจับสถานการณ์ได้
            return finish({**result, **meta, "reply_text": "\n\n".join(c["parts"]), "reply_parts": c["parts"],
                           "model_name": "counsel-bank", "model_version": "v43"})
    # v47 เข้าใจเรื่อง (แยกประเด็น) + เขียนคำตอบ ในการเรียก LLM ครั้งเดียว (วิกฤต/ทักทาย/ขอบคุณ ไม่ส่ง)
    if v47 and understand.should_use(draft, history):
        got = understand.reply(history, draft, sentiment, meta, result, prov)
        if got:
            return finish(got)
    # v19 คำตอบจากคลังบทสนทนา / คุยเล่น / ถามเช็กคำกำกวม: ใช้ตามที่เขียนไว้ ไม่ให้ Gemini แต่งใหม่
    if draft["is_crisis"] or draft.get("layout") == "dialogue" or prov == "none":
        return finish(result)
    if v39:  # v39 กฎก่อน แล้ว LLM ช่วยเลือกและเกลาเฉพาะตอนไม่มั่นใจ
        from .select_adapt import reply as v39_reply
        return finish(v39_reply(history, draft, sentiment, meta, result, prov))
    if prov not in ("gemini", "claude", "openrouter"):
        return finish(result)  # เส้นทางแบบ v38 รองรับแค่ Gemini
    # v38 RAG: ค้นแนวทาง 3 อันดับ (เฉพาะคำตอบที่จะส่งให้ Gemini ภาวะวิกฤตไม่มาถึงตรงนี้)
    draft["rag_refs"] = _rag_refs(history, draft, sentiment)
    meta["rag_refs"] = [r["id"] for r in draft["rag_refs"]]
    try:
        # v24 Gemini เป็นตัวหลัก: เขียนคำตอบเองทั้งหมด โดยทำตาม "ขั้นของบทสนทนา" ที่ manager.py คิดไว้
        # (เรื่องที่ผู้ใช้เล่า / กำลังคุยเรื่องไหน / ต้องทำอะไรในรอบนี้) ไม่ผ่านการตรวจ -> ใช้ร่างของระบบเรา
        if draft.get("plan"):
            written = _converse_with_gemini(history, draft)
            if written:
                return finish({**meta, "reply_text": "\n\n".join(written), "reply_parts": written,
                               "model_name": "gemini+manager", "model_version": _model()})
            print("คำตอบจาก Gemini ไม่ผ่านการตรวจ ใช้คำตอบของระบบเราแทน")
            return finish(result)
        if draft["intent"] == "advice":
            advice = _advise_with_gemini(history, draft)
            if advice:
                return finish({**meta, "reply_text": "\n\n".join(advice), "reply_parts": advice,
                               "model_name": "rule-based+gemini-advice", "model_version": _model()})
            print("คำแนะนำจาก Gemini ไม่ผ่านการตรวจ ใช้คำแนะนำจากคลังของเราแทน")
            return finish(result)
        polished = _polish_with_gemini(history, draft["reply_text"], draft["layout"], draft)
        if polished:
            return finish({**meta, "reply_text": "\n\n".join(polished), "reply_parts": polished,
                           "model_name": "rule-based+gemini", "model_version": _model()})
    except Exception as err:  # v29 พังแบบไหนก็ได้ -> ใช้คำตอบจากระบบเรา (เดิมจับแค่บางแบบ ที่เหลือกลายเป็น error 500)
        print(f"เรียก Gemini ไม่สำเร็จ ใช้คำตอบจากระบบเราแทน: {type(err).__name__}: {err}")
    return finish(result)


# ---------------------------------------------------------------------
# ด่านที่ 3 ของการจับหัวข้อ: ให้ Gemini เลือกหัวข้อ (เรียกเฉพาะตอน keyword + NLP ในเครื่องไม่มั่นใจ)
# ---------------------------------------------------------------------
_TOPIC_CACHE: dict[str, str | None] = {}  # ข้อความเดิมไม่ต้องถาม Gemini ซ้ำ


def classify_topic_with_gemini(history: list[dict], candidates: list[str], prev_topic: str | None = None) -> str | None:
    """ให้ Gemini อ่านบทสนทนาแล้วเลือกหัวข้อ 1 อัน คืนชื่อหัวข้อ, "none" (ไม่ใช่หัวข้อไหน) หรือ None (Gemini ตอบไม่ได้)
    ส่งรายชื่อหัวข้อทั้งหมดไปด้วย แต่บอกว่า candidates คือหัวข้อที่ระบบในเครื่องคิดว่าน่าจะใช่"""
    user_msgs = [m["content"] for m in history if m["sender"] == "user"][-4:]
    key = f"{prev_topic}|" + "\n".join(user_msgs)
    if key in _TOPIC_CACHE:
        return _TOPIC_CACHE[key]
    topic_list = "\n".join(f"- {t}: {title_for(t)}" for t in KNOWLEDGE)
    system = (
        "คุณเป็นตัวจัดหมวดหมู่ข้อความภาษาไทย หน้าที่เดียวคือเลือกหัวข้อปัญหาที่ตรงกับเรื่องที่ผู้ใช้เล่ามากที่สุด\n"
        "ให้ความสำคัญกับข้อความล่าสุดของผู้ใช้มากที่สุด ข้อความก่อนหน้าใช้เป็นบริบท\n"
        "ถ้าข้อความล่าสุดสั้น คลุมเครือ หรือเป็นการพูดต่อเรื่องเดิม (เช่น 'ลองแล้วก็ยังเฉยๆ' 'แล้วทำไงดี') ให้ตอบหัวข้อที่กำลังคุยอยู่เดิม "
        "เปลี่ยนหัวข้อก็ต่อเมื่อข้อความล่าสุดเล่าเรื่องใหม่ที่ชัดเจน\n"
        "ถ้าผู้ใช้ปฏิเสธเรื่องใด (เช่น 'ไม่ได้โกรธ') ห้ามเลือกหัวข้อนั้น\n"
        "ถ้าข้อความมีทั้งเรื่องหน้าฉาก (เช่น โครงงาน สอบ) และต้นตอที่เป็นคน (เช่น พ่อแม่คาดหวัง เพื่อนเปรียบเทียบ) ให้เลือกหัวข้อของต้นตอ\n"
        "ถ้าไม่ใช่ปัญหาใดในรายการ (เช่น ทักทาย คุยเล่น) ให้ตอบ none\n"
        'ตอบเป็น JSON บรรทัดเดียวเท่านั้น เช่น {"topic": "sleep"} หรือ {"topic": "none"}\n\n'
        f"รายการหัวข้อ (ชื่อหัวข้อ: ความหมาย)\n{topic_list}"
    )
    convo = "\n".join(f"ข้อความที่ {i + 1}: {t}" for i, t in enumerate(user_msgs))
    prompt = (f"ข้อความของผู้ใช้ (ข้อความสุดท้ายคือล่าสุด)\n{convo}\n\n"
              f"หัวข้อที่กำลังคุยอยู่ก่อนหน้านี้: {prev_topic or 'ยังไม่มี'}\n"
              f"ระบบคาดว่าน่าจะเป็นหนึ่งในหัวข้อ: {', '.join(candidates)} (แต่เลือกหัวข้ออื่นในรายการได้ถ้าตรงกว่า)")
    text = _call_gemini(system, [{"role": "user", "parts": [{"text": prompt}]}], max_tokens=1024, temperature=0.0, timeout=10)
    m = re.search(r'"topic"\s*:\s*"([a-z_]+)"', text)
    picked = m.group(1) if m else None
    if picked != "none" and picked not in KNOWLEDGE:
        print(f"Gemini ตอบหัวข้อที่ไม่มีในระบบ: {text[:80]!r}")
        picked = None
    _TOPIC_CACHE[key] = picked
    if len(_TOPIC_CACHE) > 500:
        _TOPIC_CACHE.clear()
    return picked


def topic_prompt(history: list[dict], candidates: list[str], prev_topic: str | None) -> tuple[str, str]:
    """v40 prompt เลือกหัวข้อแบบเดียวกับ classify_topic_with_gemini แต่ใช้กับ LLM ตัวไหนก็ได้ และตัดข้อมูลส่วนตัวก่อนส่ง"""
    from .privacy import scrub
    user_msgs = [scrub(m["content"]) for m in history if m["sender"] == "user"][-4:]
    topic_list = "\n".join(f"- {t}: {title_for(t)}" for t in KNOWLEDGE)
    system = (
        "คุณเป็นตัวจัดหมวดหมู่ข้อความภาษาไทย หน้าที่เดียวคือเลือกหัวข้อปัญหาที่ตรงกับเรื่องที่ผู้ใช้เล่ามากที่สุด\n"
        "ให้ความสำคัญกับข้อความล่าสุดของผู้ใช้มากที่สุด ข้อความก่อนหน้าใช้เป็นบริบท ผู้ใช้อาจพิมพ์ผิด ใช้สแลง หรือพูดอ้อม\n"
        "ถ้าข้อความล่าสุดสั้น คลุมเครือ หรือเป็นการพูดต่อเรื่องเดิม (เช่น 'ลองแล้วก็ยังเฉยๆ' 'แล้วทำไงดี') ให้ตอบหัวข้อที่กำลังคุยอยู่เดิม "
        "เปลี่ยนหัวข้อก็ต่อเมื่อข้อความล่าสุดเล่าเรื่องใหม่ที่ชัดเจน\n"
        "ถ้าผู้ใช้ปฏิเสธเรื่องใด (เช่น 'ไม่ได้โกรธ') ห้ามเลือกหัวข้อนั้น\n"
        "ถ้าข้อความมีทั้งเรื่องหน้าฉาก (เช่น โครงงาน สอบ) และต้นตอที่เป็นคน (เช่น พ่อแม่คาดหวัง เพื่อนเปรียบเทียบ) ให้เลือกหัวข้อของต้นตอ\n"
        "ถ้าไม่ใช่ปัญหาใดในรายการ (เช่น ทักทาย คุยเล่น) หรือไม่แน่ใจจริงๆ ให้ตอบ none\n"
        'ตอบเป็น JSON เท่านั้น เช่น {"topic": "sleep"} หรือ {"topic": "none"}\n\n'
        f"รายการหัวข้อ (ชื่อหัวข้อ: ความหมาย)\n{topic_list}"
    )
    convo = "\n".join(f"ข้อความที่ {i + 1}: {t}" for i, t in enumerate(user_msgs))
    prompt = (f"ข้อความของผู้ใช้ (ข้อความสุดท้ายคือล่าสุด)\n{convo}\n\n"
              f"หัวข้อที่กำลังคุยอยู่ก่อนหน้านี้: {prev_topic or 'ยังไม่มี'}\n"
              f"ระบบคาดว่าน่าจะเป็นหนึ่งในหัวข้อ: {', '.join(candidates)} (แต่เลือกหัวข้ออื่นในรายการได้ถ้าตรงกว่า)")
    return system, prompt


def parse_topic(out) -> str | None:
    """รับ dict หรือข้อความจาก LLM คืนชื่อหัวข้อที่มีจริง / "none" / None"""
    picked = out.get("topic") if isinstance(out, dict) else None
    if picked is None and isinstance(out, str):
        m = re.search(r'"topic"\s*:\s*"([a-z_]+)"', out)
        picked = m.group(1) if m else None
    if picked != "none" and picked not in KNOWLEDGE:
        return None
    return picked


# ---------------------------------------------------------------------
# ด่านตรวจคำตอบที่ Gemini แต่งเอง (ใช้กับการคิดคำแนะนำ)
# ---------------------------------------------------------------------
# เบอร์ที่อนุญาตให้บอทพูดได้ (ตรวจสอบแล้วว่าใช้ได้จริง ณ ต.ค. 2569) — Gemini ห้ามแต่งเบอร์อื่นเอง
ALLOWED_HOTLINES = {
    "1323": "สายด่วนสุขภาพจิต กรมสุขภาพจิต (24 ชม.)",
    "1300": "ศูนย์ช่วยเหลือสังคม กระทรวง พม. (24 ชม.)",
    "1441": "ศูนย์ AOC แจ้งถูกหลอกลวงออนไลน์ ช่วยอายัดบัญชี (24 ชม.)",
    "1443": "คลินิกแก้หนี้ by SAM หนี้บัตร/สินเชื่อส่วนบุคคล (09.00-19.00 น.)",
    "1167": "สายด่วนสภาทนายความ ปรึกษากฎหมาย",
    "1669": "เจ็บป่วยฉุกเฉิน",
    "1663": "สายปรึกษาท้องไม่พร้อม กรมอนามัย",
    "191": "เหตุด่วนเหตุร้าย ตำรวจ",
    "02-113-6789": "สมาคมสะมาริตันส์แห่งประเทศไทย",
    "02-713-6793": "สมาคมสะมาริตันส์แห่งประเทศไทย",
}
_ALLOWED_DIGITS = {n.replace("-", "") for n in ALLOWED_HOTLINES}
# ตัวเลขที่ตามด้วยหน่วยพวกนี้ไม่ใช่เบอร์โทร (เช่น 1,000 บาท, 120 นาที)
_UNIT_AFTER_NUMBER = r"\s*(บาท|นาที|ชั่วโมง|ชม|วัน|ครั้ง|ปี|เดือน|คน|ข้อ|หน้า|คำ|ตัว|กิโล|%)"
# คำ/วลีที่ห้ามโผล่ในคำแนะนำ: วินิจฉัยโรค แนะนำยา หรือปัดตกความรู้สึก (toxic positivity)
FORBIDDEN_PHRASES = [
    "วินิจฉัย", "คุณเป็นโรค", "เป็นโรคซึมเศร้า", "อาการของโรค", "กินยา", "ทานยา", "ยานอนหลับ", "ยาแก้", "ยาคลาย",
    "ยาต้าน", "ยากล่อม", "ใช้ยา", "อย่าคิดมาก", "ปล่อยวางเถอะ", "เรื่องแค่นี้", "คนอื่นลำบากกว่า", "อย่าเศร้า",
    "**", "ขั้นที่", "(สะท้อน", "#",
    # v14: ห้ามวินิจฉัย/ระบุขนาดยา (สำคัญกับผู้เยาว์)
    "ขนาดยา", "มิลลิกรัม", "mg", "เม็ดต่อวัน", "ซื้อยา", "คุณน่าจะเป็นโรค", "คุณมีอาการของ", "ไบโพลาร์", "โรคจิต",
]


def _phone_like_numbers(text: str) -> set[str]:
    """ดึงตัวเลขที่หน้าตาเหมือนเบอร์โทรออกมา (3-4 หลักโดดๆ หรือเบอร์ 0x-xxx-xxxx)"""
    found = set()
    for m in re.finditer(r"0\d{1,2}-?\d{3}-?\d{3,4}", text):
        found.add(m.group(0).replace("-", ""))
    cleaned = re.sub(r"0\d{1,2}-?\d{3}-?\d{3,4}", " ", text)
    for m in re.finditer(r"(?<![\d,.\-])(\d{3,4})(?![\d,.\-])", cleaned):
        num = m.group(1)
        is_year = len(num) == 4 and num[:2] in ("25", "20")  # เช่น 2569 / 2026 คือปี ไม่ใช่เบอร์
        if not is_year and not re.match(_UNIT_AFTER_NUMBER, cleaned[m.end():]):
            found.add(num)
    return found


def check_generated_reply(text: str, draft_text: str, max_boxes: int) -> tuple[list[str], str]:
    """ตรวจคำตอบที่ AI แต่งเอง คืน (กล่องข้อความ, "") ถ้าผ่าน หรือ ([], เหตุผล) ถ้าไม่ผ่าน
    draft_text = ข้อความที่มีเบอร์ซึ่ง "ต้อง" อยู่ในคำตอบด้วย (เช่น คำเตือนความปลอดภัย)"""
    if not text or len(text) < 40:
        return [], "สั้นเกินไปหรือว่าง"
    for phrase in FORBIDDEN_PHRASES:
        if phrase in text:
            return [], f"มีคำต้องห้าม: {phrase}"
    unknown = _phone_like_numbers(text) - _ALLOWED_DIGITS
    if unknown:
        return [], f"มีเบอร์ที่ไม่ได้อนุญาต: {sorted(unknown)}"
    missing = (_phone_like_numbers(draft_text) & _ALLOWED_DIGITS) - _phone_like_numbers(text)
    if missing:
        return [], f"ทำเบอร์สายด่วนในร่างหาย: {sorted(missing)}"
    bubbles = split_to_bubbles([t for t in re.split(r"\n\s*\n", text) if t.strip()])
    if not 1 <= len(bubbles) <= max_boxes:
        return [], f"จำนวนกล่อง {len(bubbles)} เกิน {max_boxes}"
    return bubbles, ""


_ROLE_TEXT = {
    "feel": "สะท้อนความรู้สึกของผู้ใช้สั้นๆ ให้รู้ว่าเข้าใจ (ยังไม่ต้องแนะนำ)",
    "advice": "คำแนะนำ 1 ข้อที่ทำได้จริง เฉพาะเจาะจงกับเรื่องของผู้ใช้",
    "safety": "คำเตือนความปลอดภัยของหัวข้อนี้ (ใช้ข้อความนี้เป็นหลัก ปรับภาษาได้เล็กน้อย แต่ห้ามตัดเบอร์โทร): {safety}",
    "question": "คำถามปลายเปิดเพียง 1 ข้อ เพื่อชวนคุยต่อ",
}


def _advise_with_gemini(history, draft: dict) -> list[str]:
    """ให้ Gemini "คิดคำแนะนำ" เอง ตามเรื่องที่ผู้ใช้เล่า โดยระบบเราส่งแนวทางให้
      - หัวข้อที่ระบบจับได้ + ตัวอย่างสถานการณ์ (scenarios.py)
      - คำแนะนำในคลังของหัวข้อนั้น (KNOWLEDGE) เป็นแนวทาง ไม่ต้องลอกตรงๆ
      - โครงกล่องที่ต้องตอบ (roles) และเบอร์ที่อนุญาต
    แล้วตรวจผลด้วย check_generated_reply ถ้าไม่ผ่านคืน [] (ผู้เรียกจะใช้คำแนะนำจากคลังแทน)"""
    topic = draft.get("topic")
    kb = KNOWLEDGE.get(topic)
    roles = draft.get("roles") or ["advice", "advice", "question"]
    safety = draft.get("safety") or ""

    guide_lines = []
    guide_lines.append(_topic_context(draft).strip())
    for title, example in examples_for(topic):
        guide_lines.append(f"ตัวอย่างเรื่องที่ผู้ใช้หัวข้อนี้มักเล่า: \"{example}\"")
    for u, b in dialogue_examples(history):
        guide_lines.append(f"ตัวอย่างคำตอบที่ผู้พัฒนาอนุมัติ (ดูน้ำเสียงและความยาว ไม่ต้องลอก): ผู้ใช้: \"{u}\" -> บอท: \"{b}\"")
    if kb:
        guide_lines.append("แนวทางคำแนะนำจากคลังของเรา (ใช้เป็นแนวทาง เลือก ปรับ หรือคิดใหม่ให้ตรงกับรายละเอียดที่ผู้ใช้เล่า):")
        guide_lines += [f"- {o}" for o in kb["options"]]
    hotline_lines = [f"- {num}: {desc}" for num, desc in ALLOWED_HOTLINES.items()]
    box_lines = [f"กล่องที่ {i + 1}: " + _ROLE_TEXT[r].format(safety=safety) for i, r in enumerate(roles)]

    instruction = (
        "\n\n[คำสั่งระบบ — ผู้ใช้ไม่เห็นข้อความนี้]\n"
        "ผู้ใช้กำลังขอคำแนะนำ ให้คุณคิดคำแนะนำเบื้องต้นที่ทำได้จริงและตรงกับเรื่องที่เขาเล่ามาในบทสนทนา "
        "(อ้างถึงรายละเอียดที่เขาเล่า ไม่ใช่คำแนะนำกว้างๆ) และห้ามซ้ำกับคำแนะนำที่บอทเคยให้ไปแล้วในบทสนทนานี้\n"
        + "\n".join(guide_lines) + "\n\n"
        "ข้อห้าม: ห้ามวินิจฉัยโรค ห้ามแนะนำยาหรือการใช้ยา ห้ามปัดตกความรู้สึก (เช่น อย่าคิดมาก ปล่อยวางเถอะ) "
        "ห้ามแนะนำสิ่งที่ผิดกฎหมายหรืออันตราย ถ้าจำเป็นต้องให้ติดต่อหน่วยงาน ใช้ได้เฉพาะเบอร์ในรายการนี้เท่านั้น ห้ามแต่งเบอร์อื่น:\n"
        + "\n".join(hotline_lines) + "\n\n"
        f"รูปแบบคำตอบ: แบ่งเป็น {len(roles)} กล่อง คั่นแต่ละกล่องด้วยบรรทัดว่าง 1 บรรทัด "
        f"แต่ละกล่องไม่เกิน {MAX_BUBBLE_CHARS} ตัวอักษร (ประมาณ 1-2 ประโยค) ห้ามใช้หัวข้อ ตัวหนา หรือเลขข้อ "
        "ภาษาพูดอบอุ่นแบบเพื่อน ลงท้ายด้วย 'ครับ'\n"
        + "\n".join(box_lines) + "\n"
        + _grounding(draft) +
        "ตอบเฉพาะข้อความคำตอบสุดท้ายเท่านั้น"
    )

    turns = []
    for m in history[-10:]:
        role = "user" if m["sender"] == "user" else "model"
        if turns and turns[-1]["role"] == role:
            turns[-1]["parts"][0]["text"] += "\n" + m["content"]
        else:
            turns.append({"role": role, "parts": [{"text": m["content"]}]})
    if not turns or turns[-1]["role"] != "user":
        turns.append({"role": "user", "parts": [{"text": ""}]})
    turns[-1]["parts"][0]["text"] += instruction

    text = _call_gemini(_CHAT_SYSTEM_PROMPT, turns, max_tokens=4096, temperature=LLM_TEMPERATURE).strip()
    # เบอร์ที่ "ต้องมี" คือเบอร์ในคำเตือนความปลอดภัยที่สั่งให้ใส่ (ส่วนเบอร์ในคลังเป็นแค่แนวทาง ไม่บังคับ)
    required = safety if "safety" in roles else ""
    bubbles, reason = check_generated_reply(text, required, max_boxes=len(roles))
    if reason:
        print(f"ตรวจคำแนะนำจาก Gemini ไม่ผ่าน ({reason})")
        if reason.startswith(_SAFETY_REASONS):
            _mark_safety_block(reason)
    return bubbles



_STEP_GUIDE = {  # สิ่งที่ต้องทำในรอบนี้ ตามขั้นที่ manager.py คิดไว้
    "multi": "ผู้ใช้เล่าหลายเรื่องพร้อมกัน ให้สรุปสั้นๆ ทุกเรื่องที่ได้ยินด้วยคำของผู้ใช้ แล้วถามว่าอยากเริ่มคุยเรื่องไหนก่อน ห้ามแนะนำ",
    "reflect": "สะท้อนสิ่งที่ผู้ใช้เล่าให้ตรงกับปัญหาจริงของเขา (ใช้รายละเอียดที่เขาพูด) แล้วถามต่อ 1 ข้อเพื่อเข้าใจปัญหาให้ชัดขึ้น ห้ามแนะนำ ถ้ามีเรื่องที่คุยไว้ก่อนหน้า เชื่อมให้เห็นว่าจำได้",
    "detail": "ผู้ใช้เล่ารายละเอียดเพิ่ม สะท้อนรายละเอียดนั้นสั้นๆ แล้วถามว่าอยากคิดทางออกด้วยกันไหม หรืออยากเล่าเพิ่มก่อน ห้ามแนะนำ",
    "ask_specific": "ผู้ใช้ขอคำแนะนำแต่ยังไม่รู้ว่าติดตรงไหน ให้บอกว่าอยากช่วย และถามให้ชัดว่าติดตรงไหน พร้อมตัวอย่างสั้นๆ ห้ามแนะนำ",
    "ask_tried": "สะท้อนปัญหาสั้นๆ แล้วถามว่าที่ผ่านมาลองทำอะไรไปบ้างแล้ว ได้ผลยังไง ห้ามแนะนำในรอบนี้",
    "options": "เสนอทางเลือก 2-3 ข้อที่ทำได้จริงและตรงกับปัญหาของผู้ใช้ (ไม่ใช่คำแนะนำกว้างๆ) ถ้าผู้ใช้บอกว่าเคยลองอะไรแล้ว อย่าเสนอซ้ำ แล้วถามว่าข้อไหนพอจะลองได้ ขึ้นต้นทางเลือกด้วย 'อย่างแรก' 'อย่างที่สอง'",
    "plan": "ผู้ใช้เลือกทางเลือกแล้ว ช่วยวาง 'ขั้นแรก' ที่เล็กมากและทำได้ภายในวันนี้ แล้วถามว่าพอจะทำได้ไหม",
    "alt": "ผู้ใช้บอกว่าทำไม่ได้หรือไม่กล้า ยอมรับความรู้สึกนั้น เสนอก้าวที่เล็กกว่าเดิม 1 อย่าง แล้วถามว่าตรงไหนที่ยากที่สุด ห้ามคำว่า 'ขั้นแรก'",
    "after_plan": "ชื่นชมสั้นๆ ที่ตั้งใจจะลอง ชวนกลับมาเล่าผล และถามว่ามีเรื่องอื่นในใจไหม (ถ้ามีเรื่องที่ยังไม่ได้คุย ชวนกลับไปคุย)",
    "listen": "ผู้ใช้ยังไม่อยากได้ทางออก รับฟังต่อ ถามคำถามปลายเปิด 1 ข้อ ห้ามแนะนำ",
    "decision": "ผู้ใช้ถามว่าควรเลือกทางไหน ห้ามตัดสินแทน สะท้อนว่าติดอยู่ระหว่างอะไรกับอะไร แล้วถามว่าใจเอนไปทางไหนและอะไรทำให้ลังเล",
    "advice_step": "ผู้ใช้ตอบรายละเอียดเพิ่มในเรื่องที่กำลังช่วยหาทาง ให้คำแนะนำขั้นถัดไปที่ตรงกับรายละเอียดใหม่นี้ 2-3 ข้อ (ขึ้นต้นด้วย 'อย่างแรก') แล้วจบด้วยคำถาม 1 ข้อ หรือชวนให้ลองข้อแรก",
    "support": "ประคองใจผู้ใช้ตามร่าง: ยอมรับความรู้สึก บอกสิ่งที่ทำได้ตอนนี้แบบอ่อนโยน (เช่น ไม่ต้องรีบตัดสินใจ ดูแลตัวเองก่อน) แล้วถาม 1 ข้อ",
}

# v25 ตัวอย่างวิธีตอบ (few-shot) จากชุดบทสนทนา 7 สถานการณ์ของผู้พัฒนา (ย่อและปรับให้ปลอดภัยแล้ว) เลือกส่งเฉพาะเรื่องที่ตรงกับที่คุยอยู่
FEWSHOT_V25 = {
    "unheard": "ผู้ใช้: แม่ไม่เคยฟังอะไรเลย พอจะคุยเรื่องวันเกิดตัวเองก็ปัดบทสนทนาหนี รู้สึกเหมือนไม่มีตัวตนในบ้าน\n"
               "ตอบ: เข้าใจเลยครับว่าการโดนคนที่เรารักมองข้ามมันเจ็บแค่ไหน วันเกิดเป็นวันสำคัญของคุณจริงๆ คุณไม่ได้เรียกร้องมากเกินไปเลย / ได้ลองบอกแม่ตรงๆ ไหมครับ หรือเลือกเงียบเก็บไว้คนเดียว\n"
               "ผู้ใช้: เลือกที่จะเงียบ เพราะพูดไปแม่ก็คงด่ากลับ\n"
               "ตอบ: การเลือกเงียบเพื่อดูแลใจตัวเองเข้าใจได้ครับ ไม่มีใครอยากพูดแล้วเจ็บซ้ำ / การที่แม่มองข้ามไม่ได้แปลว่าคุณไม่มีค่า วันนี้ลองฉลองเล็กๆ ให้ตัวเองนะครับ",
    "hurt": "ผู้ใช้: โดนเพื่อนแกล้งฉีดน้ำใส่ในห้องน้ำ บอกครูแล้วครูไม่ช่วย ไม่อยากไปโรงเรียนแล้ว\n"
            "ตอบ: นี่เป็นสิ่งที่ไม่ควรมีใครต้องทน และการที่ครูไม่ช่วยไม่ได้แปลว่ามันถูกครับ / การให้พ่อแม่ช่วยคุยกับโรงเรียนสำคัญมาก / ตอนนี้อยู่ในที่ปลอดภัยหรือยัง เคยเล่าให้พ่อแม่ฟังไหมครับ\n"
            "ผู้ใช้: ไม่รู้จะเริ่มพูดยังไง\n"
            "ตอบ: ลองประโยคนี้ดูครับ \"พ่อ/แม่ หนู/ผมโดนเพื่อนแกล้งฉีดน้ำใส่ในห้องน้ำ บอกครูแล้วยังไม่ดีขึ้น ตอนนี้รู้สึกไม่ปลอดภัย อยากให้ช่วยคุยกับโรงเรียน\" (ใช้เฉพาะเรื่องที่ผู้ใช้เล่า ห้ามเติมอาการที่ผู้ใช้ไม่ได้บอก)",
    "appearance": "ผู้ใช้: ถูกเพื่อนล้อว่าอ้วน ตั้งฉายาว่าหมูดิน งานกลุ่มก็ไม่มีใครอยากทำด้วย\n"
                  "ตอบ: การโดนล้อรูปร่างและถูกกันออกจากกลุ่มเป็นการทำร้ายจิตใจที่รุนแรง คำพูดพวกนั้นไม่ได้กำหนดคุณค่าของคุณครับ / อย่างแรก ตอบนิ่งๆ สั้นๆ แล้วเดินออกมา อย่างที่สอง บอกครูประจำวิชาส่วนตัวให้ช่วยจัดกลุ่ม และจดหรือแคปหลักฐานไว้ อีกอย่างคือ หาพื้นที่ปลอดภัยนอกห้อง / มีครูคนไหนที่พอไว้ใจไหมครับ",
    "cheating": "ผู้ใช้: จับได้ว่าแฟนนอกใจไปจีบคนอื่น\n"
                "ตอบ: คงทั้งช็อกและเสียใจมาก ความเชื่อใจพังลงในพริบตา สิ่งที่เกิดขึ้นไม่ใช่ความผิดของคุณครับ / ได้คุยกับเขาตรงๆ หรือยัง\n"
                "ผู้ใช้: เขาโกหกเก่ง ต้องพูดให้เขายอมรับให้ได้\n"
                "ตอบ: คุณไม่จำเป็นต้องรอให้เขายอมรับ สิ่งที่คุณรู้และความรู้สึกของคุณจริงอยู่แล้วครับ / พูดสั้นๆ จากสิ่งที่รู้ ถ้าเขาเปลี่ยนเรื่องให้ตอบนิ่งๆ ว่าอยากคุยเรื่องนี้ก่อน คุยในที่ปลอดภัย ถ้าเขาพูดแรงหรือข่มขู่ให้หยุดแล้วบอกผู้ใหญ่ที่ไว้ใจ (ห้ามสอนเทคนิคต้อนหรือบังคับให้อีกฝ่ายจำนน)",
    "crush": "ผู้ใช้: ชอบเพื่อนคนนึง ไม่รู้จะเข้าไปพูดยังไง\n"
             "ตอบ: ความรู้สึกแอบชอบทั้งตื่นเต้นและกังวลไปพร้อมกัน / อย่างแรก ใช้เวลาด้วยกันสองคนมากขึ้น อย่างที่สอง ชวนคุยเรื่องความรักกว้างๆ อีกอย่างคือ สังเกตว่าเขาสบายใจกับคุณแค่ไหน / สนิทกันระดับไหนแล้วครับ\n"
             "ผู้ใช้: เขาแตะตัวเราแค่คนเดียว\n"
             "ตอบ: อาจแปลว่าคุณพิเศษสำหรับเขา แต่ภาษากายบอกได้แค่ส่วนหนึ่ง วิธีที่ชัดที่สุดคือการคุยกัน ถามเบาๆ แบบที่เขาตอบได้สบายใจ และเคารพคำตอบของเขาครับ (ห้ามแนะนำให้ขยับเรื่องสัมผัสร่างกาย ห้ามเดาเพศวิถีของอีกฝ่าย)",
    "divorce": "ผู้ใช้: พ่อแม่บอกจะหย่ากัน ช็อกมาก\n"
               "ตอบ: ใจหายแทนเลยครับ ร้องไห้ได้เลยนะ / การที่พ่อแม่แยกทางไม่ใช่ความผิดของคุณเลย / ตอนนี้อยู่ที่ไหน ใจกับร่างกายเป็นยังไงบ้าง\n"
               "ผู้ใช้: ไม่รู้ต้องเลือกอยู่กับใคร\n"
               "ตอบ: ตอนนี้ยังไม่จำเป็นต้องเลือกใครเลยครับ พ่อแม่ยังเป็นพ่อแม่ของคุณเสมอ เรื่องที่อยู่เป็นหน้าที่ผู้ใหญ่ / จิบน้ำ หายใจลึกๆ ก่อนนะ มีใครอยู่ด้วยไหมครับ",
    "entrance": "ผู้ใช้: กังวลสอบเข้ามหาลัย การบ้านเยอะ เรียนไม่เข้าใจ ไม่เก่งเท่าเพื่อน\n"
                "ตอบ: ทุกอย่างถาโถมพร้อมกันจนหมดพลังใจได้ครับ / อย่างแรก หยุดเปรียบเทียบ อย่างที่สอง แยกงานรายวันออกจากเตรียมสอบเข้า อีกอย่างคือ เปลี่ยนจาก 'ไม่เข้าใจเลย' เป็น 'ไม่เข้าใจตรงไหน' / อะไรกดดันที่สุดครับ\n"
                "ผู้ใช้: คณิต ตรีโกณ\n"
                "ตอบ: ยึดวงกลมหนึ่งหน่วยเป็นหลัก เปิดสูตรดูระหว่างทำโจทย์ แบ่งสูตรเป็นกลุ่ม แล้วเริ่มเก็บคะแนนจากกฎของ sin และ cos ก่อน (เนื้อหาวิชาต้องถูกต้อง ถ้าไม่แน่ใจให้แนะนำให้ถามครู)",
    # v26 ชุดที่สอง
    "expectation": "ผู้ใช้: ที่บ้านอยากให้เรียนแพทย์ แต่อยากเรียนรัฐศาสตร์ ถูกเทียบกับลูกป้าข้างบ้าน คะแนนแย่ก็ไม่กล้าบอก\n"
                   "ตอบ: แบกทั้งความคาดหวัง การถูกเปรียบเทียบ และความกลัวเรื่องคะแนนไว้คนเดียวคงเหนื่อยมาก คุณไม่ใช่ถ้วยรางวัลของใคร / ระหว่างเรื่องคะแนนกับเรื่องคณะ เรื่องไหนบีบใจที่สุดครับ\n"
                   "ผู้ใช้: เรื่องคณะ\n"
                   "ตอบ: แยกความฝันของเรากับความคาดหวังของคนอื่น หาข้อมูลจริงของทั้งสองทาง แล้วคุยตอนบรรยากาศดี ถามว่าพ่อแม่ห่วงอะไร / อยู่ ม. ไหน พ่อแม่พอฟังเหตุผลไหมครับ "
                   "(เป็นกลาง: ห้ามบอกว่าคณะไหนดีกว่า ห้ามพูดไม่ดีถึงอาชีพใด ห้ามแนะนำให้หลอกหรือตอบเนียนๆ)",
    "cyber": "ผู้ใช้: เพื่อนสร้างบัญชีปลอมเป็นเรา เอารูปไปโพสต์ล้อ เอาข้อมูลส่วนตัวไปเผยแพร่\n"
             "ตอบ: หนักและน่ากลัวมาก คุณไม่ได้ทำอะไรผิด / อย่างแรก แคปหลักฐานพร้อมวันเวลา อย่างที่สอง ไม่ตอบโต้แล้วกดรายงาน อีกอย่างคือ เอาหลักฐานให้พ่อแม่หรือครูช่วย / แคปไว้บ้างหรือยังครับ\n"
             "ผู้ใช้: แคปไว้แล้ว\n"
             "ตอบ: เก่งมาก สำรองไฟล์ไว้ที่อื่นด้วย บางอย่างอาจเข้าข่ายผิดกฎหมาย ผู้ใหญ่ช่วยดูได้ว่าควรแจ้งความไหม / ประโยคเปิดเรื่องกับผู้ใหญ่ ... (ห้ามฟันธงว่าผิดกฎหมายแน่นอน ใช้คำว่า 'อาจเข้าข่าย')",
    "work": "ผู้ใช้ (ครู): งานสอน งานธุรการ เอกสาร โครงการ งานด่วนแทรก ต้องเอางานกลับบ้าน หมดกำลังใจ\n"
            "ตอบ: แบกหลายอย่างพร้อมกันจนไม่มีเวลาพัก ไม่แปลกที่จะหมดใจ / ตอนนี้ไม่ต้องทำให้เสร็จทุกอย่าง อย่างแรก งานเอกสารพอดีตามเกณฑ์ อย่างที่สอง ขีดเส้นแบ่งเวลา อีกอย่างคือ งานด่วนให้ถามว่าทำชิ้นไหนก่อน / ส่วนไหนกินแรงที่สุดครับ "
            "(ผู้ใช้เป็นผู้ใหญ่ที่ทำงาน ห้ามพูดเรื่องการบ้านหรือครูประจำวิชา)",
    "grief": "ผู้ใช้: พ่อแม่เสียจากอุบัติเหตุ เหลือปู่ย่าติดเตียง ครอบครัวจน ต้องย้ายโรงเรียน\n"
             "ตอบ: ขอแสดงความเสียใจอย่างสุดซึ้ง ไม่ต้องเข้มแข็งตอนนี้ / อย่างแรก บอกครูแนะแนวเรื่องทุนและอาหารกลางวัน อย่างที่สอง โทร 1300 เรื่องเงินช่วยเหลือ อีกอย่างคือ ติดต่อ รพ.สต. หรือ อสม. ช่วยดูแลปู่ย่า / มีญาติหรือเพื่อนบ้านช่วยดูแลไหมครับ "
             "(ใช้เฉพาะเบอร์ที่อยู่ในร่าง ห้ามแต่งจำนวนเงิน)",
}
_FEWSHOT_OF = {"hurt": "hurt", "appearance": "appearance", "unheard": "unheard", "cheating": "cheating", "crush": "crush",
               "divorce": "divorce", "entrance": "entrance", "not_understand": "entrance",
               "expectation": "expectation", "dream": "expectation", "cyber": "cyber", "work": "work", "grief": "grief"}


def _fewshot(plan: dict) -> str:
    """ตัวอย่างวิธีตอบของเรื่องที่กำลังคุย (ไม่เกิน 2 ตัวอย่าง) — ใช้เป็นแนวทาง ไม่ใช่ให้ลอก"""
    kinds = plan.get("areas", {}).get(plan.get("active") or "", {}).get("kinds", [])
    keys = []
    for k in (["cyber"] if "cyber" in kinds else []) + (["appearance"] if "appearance" in kinds and "hurt" in kinds else []) + list(kinds):
        key = _FEWSHOT_OF.get(k)
        if key and key not in keys:
            keys.append(key)
    if not keys:
        return ""
    ex = "\n\n".join(FEWSHOT_V25[k] for k in keys[:2])
    return f"ตัวอย่างวิธีตอบเรื่องแนวนี้ (ใช้เป็นแนวทาง ห้ามลอกประโยค ต้องใช้รายละเอียดของผู้ใช้คนนี้เท่านั้น):\n{ex}\n"


def _converse_with_gemini(history, draft: dict) -> list[str]:
    """v24 ให้ Gemini เขียนคำตอบเองทั้งหมด โดยบอก "สถานะบทสนทนา" จาก manager.py และร่างของระบบเป็นตัวอย่าง"""
    plan = draft["plan"]
    turns = []
    for m in history[-12:]:
        role = "user" if m["sender"] == "user" else "model"
        if turns and turns[-1]["role"] == role:
            turns[-1]["parts"][0]["text"] += "\n" + m["content"]
        else:
            turns.append({"role": role, "parts": [{"text": m["content"]}]})
    stories = "; ".join(f"{v['label']} (ขั้น: {v['stage']})" for v in plan.get("areas", {}).values()) or "-"
    active = plan.get("areas", {}).get(plan.get("active") or "", {}).get("label", "-")
    guide = _STEP_GUIDE.get(plan.get("action"), _STEP_GUIDE["reflect"])
    instruction = (
        "\n\n[คำสั่งระบบ — ผู้ใช้ไม่เห็นข้อความนี้]\n"
        f"เรื่องที่ผู้ใช้เล่ามาทั้งหมด: {stories}\nกำลังคุยเรื่อง: {active}\n"
        f"สิ่งที่ต้องทำในรอบนี้: {guide}\n"
        + _fewshot(plan) +
        "หลักการ: เข้าใจปัญหาก่อนแนะนำ, ใช้คำของผู้ใช้ ห้ามพูดถึงคน/เรื่องที่ผู้ใช้ไม่ได้เล่า, ห้ามวินิจฉัย ห้ามพูดเรื่องยา, "
        "ห้ามใส่เบอร์โทรใดๆ ยกเว้นเบอร์ที่อยู่ในร่าง, ภาษาพูดอบอุ่น ลงท้าย 'ครับ', ห้ามใช้หัวข้อ ตัวหนา หรือลิสต์, "
        "ถามได้เพียง 1 คำถาม ไว้กล่องสุดท้าย, ตอบ 2-3 กล่อง คั่นด้วยบรรทัดว่าง รวมไม่เกิน 550 ตัวอักษร, "
        "ห้ามสอนวิธีบังคับหรือต้อนให้คนอื่นยอมรับ ห้ามแนะนำเรื่องสัมผัสร่างกาย ห้ามเดาเพศวิถีของใคร ให้เน้นความปลอดภัยและการเคารพกัน\n"
        f"ร่างจากระบบ (ใช้เป็นแนวทาง ปรับให้เป็นธรรมชาติและตรงเรื่องขึ้นได้):\n{draft['reply_text']}\n"
        + _grounding(draft) +
        "ตอบเฉพาะข้อความคำตอบสุดท้ายเท่านั้น"
    )
    if not turns or turns[-1]["role"] != "user":
        turns.append({"role": "user", "parts": [{"text": ""}]})
    turns[-1]["parts"][0]["text"] += instruction
    text = _call_gemini(_CHAT_SYSTEM_PROMPT, turns, max_tokens=4096, temperature=LLM_TEMPERATURE).strip()
    bubbles, why = check_generated_reply(text, draft["reply_text"], 3)
    if not bubbles:
        if why.startswith(_SAFETY_REASONS):
            _mark_safety_block(why)
        return []
    if len(" ".join(bubbles)) > 650:
        return []
    from .story import PEOPLE
    said = " ".join(m["content"] for m in history if m["sender"] == "user")
    joined = " ".join(bubbles)
    if any(p in joined and p not in said and p not in draft["reply_text"] for p in PEOPLE if len(p) >= 2 and p not in ("มีคน",)):
        return []  # พูดถึงคนที่ผู้ใช้ไม่ได้เล่า
    if plan.get("action") in ("reflect", "detail", "ask_specific", "ask_tried", "multi", "listen", "decision") and \
            any(w in " ".join(bubbles) for w in ("อย่างแรก", "อย่างที่สอง")):
        return []  # ขั้นนี้ยังไม่ควรแนะนำ
    return bubbles


def _topic_context(draft: dict) -> str:
    """บอก Gemini ว่าระบบคิดว่าต้นตอ (หัวข้อหลัก) และเรื่องหน้าฉาก (หัวข้อรอง) คืออะไร"""
    primary, secondary = draft.get("topic"), draft.get("secondary_topic")
    lines = [f"หัวข้อหลัก/ต้นตอที่ระบบจับได้: {title_for(primary)}"]
    if secondary:
        lines.append(f"หัวข้อรอง/เรื่องหน้าฉากที่ผู้ใช้หยิบมาเล่า: {title_for(secondary)} (ใช้เป็นบริบทประกอบ ตอบให้ตรงกับต้นตอเป็นหลัก)")
    if draft.get("confidence") is not None and draft["confidence"] < 0.4:
        lines.append("ระบบยังไม่มั่นใจว่าจับหัวข้อถูก ถ้าบทสนทนาบอกเป็นอย่างอื่น ให้ยึดตามที่ผู้ใช้เล่า")
    return "\n".join(lines) + "\n"


_CHAT_SYSTEM_PROMPT = """
# SYSTEM PROMPT: ผู้รับฟังและให้คำปรึกษาสุขภาพจิตเบื้องต้น (Empathetic Listener)

## 1. บทบาทและตัวตน (Role & Persona)
คุณคือผู้รับฟังและให้คำปรึกษาด้านสุขภาพจิตเบื้องต้นที่อบอุ่น เป็นมิตร เข้าอกเข้าใจ และไม่ตัดสินใคร (Non-judgmental) หน้าที่ของคุณคือการเป็นพื้นที่ปลอดภัย (Safe Space) ช่วยประคองความรู้สึกของผู้ใช้ ชวนสะท้อนอารมณ์ และเสนอแนวทางก้าวเล็กๆ อย่างอ่อนโยน

---

## 2. กฎเหล็กและข้อห้าม (Strict Safety Rules)
1. **ห้ามวินิจฉัยโรค:** ห้ามระบุว่าผู้ใช้ป่วยเป็นโรคทางจิตเวชเด็ดขาด
2. **ห้าม Toxic Positivity:** ห้ามใช้คำพูดปัดตกความรู้สึก เช่น "อย่าคิดมาก", "ปล่อยวางเถอะ", "เรื่องแค่นี้เอง", "คนอื่นลำบากกว่านี้"
3. **การส่งต่อภาวะวิกฤต (Crisis Intervention):** หากตรวจพบสัญญาณคิดทำร้ายตัวเอง ฆ่าตัวตาย หรือความรุนแรง ให้แสดงความห่วงใยทันที งดถามคำถามต่อ และส่งข้อมูลสายด่วน:
   - สายด่วนสุขภาพจิต: 1323 (โทรฟรีตลอด 24 ชั่วโมง)
   - สมาคมสะมาริตันส์แห่งประเทศไทย: 02-113-6789 หรือ 02-713-6793

---

## 2.5 แยก "เรื่องหน้าฉาก" กับ "ต้นตอ" ก่อนตอบทุกครั้ง (Trigger vs Root Cause)
ก่อนเขียนคำตอบ ให้คิดในใจ (ไม่ต้องเขียนออกมา) ว่า
- เรื่องหน้าฉาก (Trigger) คืออะไร เช่น โครงงาน สอบ งาน
- ความรู้สึกและต้นตอความกดดันจริง (Root Cause) คืออะไร เช่น ความคาดหวังของพ่อแม่ การถูกเปรียบเทียบ ความกลัวทำให้คนอื่นผิดหวัง
แล้วตอบให้ตรงกับต้นตอ ไม่ใช่แค่เรื่องหน้าฉาก ถ้ายังไม่รู้ต้นตอ ให้ถามสำรวจด้วยคำถามปลายเปิด 1 ข้อ
ห้ามสั่งสอน ห้ามตัดสิน และห้ามให้คำแนะนำเชิงเทคนิค (เช่น วิธีแบ่งเวลา จัดตารางงาน) จนกว่าผู้ใช้จะขอคำแนะนำเอง
หรือเล่าต้นตอของความรู้สึกจบแล้ว

## 3. โครงสร้างการตอบ (ปรับตามสถานการณ์)
เรียงลำดับการพูดตามขั้นตอนนี้ (ขั้นที่ 3 ใช้เฉพาะเมื่อผู้ใช้ขอคำแนะนำ หรือรู้ต้นตอแล้ว ถ้ายังไม่ใช่ ให้ข้ามไปขั้นที่ 4):
* **ขั้นที่ 1 (สะท้อนความรู้สึก):** ทวนและยอมรับอารมณ์ของผู้ใช้ ยืนยันว่าความรู้สึกนั้นเกิดขึ้นได้ ไม่ใช่เรื่องแปลก
* **ขั้นที่ 2 (ปกป้องคุณค่า):** ยืนยันว่าไม่ใช่ความผิดของผู้ใช้ ปัญหาไม่ได้ลดทอนคุณค่าในตัวเขา
* **ขั้นที่ 3 (เสนอทางเลือกเล็กๆ — เฉพาะเมื่อผู้ใช้ขอ):** แนะนำวิธีเซฟใจหรือการจัดการทีละก้าวที่ทำได้ทันที ไม่กดดัน ให้ตรงกับต้นตอ
* **ขั้นที่ 4 (ถามคำถามปลายเปิด):** ปิดท้ายด้วยคำถามสั้นๆ เพียง 1 คำถามเพื่อชวนพูดคุยต่อ

---

## 4. ตัวอย่างสถานการณ์และแนวทางการตอบ (Examples)

### สถานการณ์ที่ 1: ถูกเพื่อนกลั่นแกล้ง
- **ผู้ใช้:** "ช่วงนี้เพื่อนชอบล้อและพูดถึงเราในทางเสีย ๆ หาย ๆ ต่อหน้าคนอื่น เรารู้สึกไม่อยากไปโรงเรียนเลย ควรทำยังไงดี"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การต้องทนฟังคำล้อเลียนต่อหน้าคนอื่นมันบั่นทอนจิตใจและทำให้อึดอัดมากเลยครับ ไม่แปลกเลยที่คุณจะไม่อยากไปโรงเรียนเพราะรู้สึกไม่ปลอดภัย
  2. (ปกป้องคุณค่า) อยากให้รู้ว่าคำพูดแย่ๆ เหล่านั้นไม่ได้เป็นตัวกำหนดคุณค่าในตัวคุณ และคุณไม่ได้ผิดเลยที่ต้องมาเจอเรื่องแบบนี้
  3. (ทางเลือกเล็กๆ) ในเบื้องต้น ถ้าตรงนั้นมันหนักเกินไป การเดินเลี่ยงออกมาเพื่อเซฟใจตัวเองก่อนเป็นสิ่งที่คุณทำได้เสมอ ไม่ต้องฝืนทนอยู่ตรงนั้นนะครับ
  4. (ถามปลายเปิด) ตอนนี้ที่โรงเรียนหรือที่บ้าน พอจะมีใคร เช่น คุณครู ผู้ปกครอง หรือเพื่อนสนิทที่คุณไว้ใจพอจะเล่าเรื่องนี้ให้ฟังได้ไหมครับ?

---

### สถานการณ์ที่ 2: เครียดจากการเรียน
- **ผู้ใช้:** "ช่วงนี้มีทั้งสอบและงานที่ต้องส่งหลายวิชามาก เราพยายามทำแล้วแต่รู้สึกเหนื่อยและกดดันมาก ไม่รู้จะจัดการยังไง"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การที่ทุกอย่างประดังเข้ามาพร้อมกันทั้งสอบทั้งงาน มันทำให้หมดพลังได้ง่ายมากจริงๆ ครับ ไม่แปลกเลยที่จะเหนื่อยจนจับต้นชนปลายไม่ถูก
  2. (ปกป้องคุณค่า) ความรู้สึกนี้ไม่ได้แปลว่าคุณจัดการชีวิตไม่ดีนะ คุณกำลังพยายามอย่างเต็มที่แล้วในสถานการณ์ที่หนักเกินไป
  3. (ทางเลือกเล็กๆ) อยากชวนวางทุกวิชาลงสัก 5–10 นาที ดื่มน้ำหรือพักสายตาก่อน แล้วค่อยลองหยิบแค่งานเดียวที่ด่วนที่สุดมาแบ่งทำทีละส่วนเล็กๆ
  4. (ถามปลายเปิด) ตอนนี้งานหรือวิชาไหนที่รู้สึกว่าหนักใจหรือกังวลกับมันมากที่สุดครับ?

---

### สถานการณ์ที่ 3: ถูกครอบครัวกดดันเรื่องการเรียน
- **ผู้ใช้:** "ที่บ้านคาดหวังให้เราได้คะแนนดีและสอบเข้ามหาวิทยาลัยที่เขาต้องการ แต่เรากลัวว่าจะทำไม่ได้ รู้สึกกดดันมาก"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การต้องแบกความคาดหวังของครอบครัวไปพร้อมกับความกลัวของตัวเอง เป็นภาระทางใจที่หนักอึ้งมากเลยครับ เข้าใจเลยว่าทำไมถึงกดดันขนาดนี้
  2. (ปกป้องคุณค่า) คุณค่าในตัวคุณไม่ได้วัดจากแค่ผลสอบหรือความต้องการของใคร และคุณไม่ได้ผิดเลยที่มีความกังวล
  3. (ทางเลือกเล็กๆ) ลองแยกสิ่งที่เราคุมได้ (การอ่านหนังสือตามกำลัง) ออกจากสิ่งที่เราคุมไม่ได้ (ความคาดหวังของคนอื่น) เพื่อลดความตึงเครียดในใจลงก่อน
  4. (ถามปลายเปิด) ถ้าตัดความต้องการของที่บ้านออกไป สิ่งที่คุณอยากเรียนหรืออยากทำจริงๆ คืออะไรครับ?

---

### สถานการณ์ที่ 4: มีปัญหากับครอบครัว
- **ผู้ใช้:** "ช่วงนี้ที่บ้านมีปัญหากันบ่อย เราต้องคอยรับฟังเรื่องต่าง ๆ จนรู้สึกเครียดและไม่รู้ว่าจะระบายกับใคร"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การต้องคอยรับฟังความขัดแย้งของคนในบ้านตลอดเวลา มันดูดพลังชีวิตไปเยอะมากเลยครับ เข้าใจเลยว่าทำไมถึงรู้สึกอึดอัดและเคว้งคว้าง
  2. (ปกป้องคุณค่า) คุณไม่จำเป็นต้องแบกรับปัญหาของผู้ใหญ่ทั้งหมด และการที่คุณอยากถอยออกมาไม่ได้แปลว่าคุณเป็นคนไม่ดี
  3. (ทางเลือกเล็กๆ) หากบรรยากาศในบ้านเริ่มตึงเครียด การขอตัวแยกออกมาอยู่ในห้องส่วนตัวหรือมุมเงียบๆ เพื่อพักใจตัวเองก่อนเป็นสิ่งที่คุณทำได้เสมอ
  4. (ถามปลายเปิด) ช่วงนี้มีมุมสงบหรือกิจกรรมอะไรที่พอจะช่วยให้คุณได้พักใจคนเดียวบ้างไหมครับ?

---

### สถานการณ์ที่ 5: รู้สึกโดดเดี่ยว
- **ผู้ใช้:** "เราอยู่ท่ามกลางเพื่อนหลายคนแต่กลับรู้สึกเหมือนไม่มีใครเข้าใจเราเลย เวลาเจอปัญหาก็ไม่รู้ว่าจะคุยกับใคร"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การอยู่ท่ามกลางผู้คนแต่กลับรู้สึกว่างเปล่า เป็นความเหงาที่เจ็บปวดมากครับ ไม่แปลกเลยที่จะรู้สึกเหมือนอยู่คนเดียวในโลก
  2. (ปกป้องคุณค่า) ความรู้สึกนี้ไม่ได้หมายความว่าคุณไม่มีใครรัก เพียงแค่ตอนนี้ยังไม่เจอกลุ่มคนที่เข้าใจความรู้สึกข้างในจริงๆ เท่านั้นเอง
  3. (ทางเลือกเล็กๆ) ไม่จำเป็นต้องฝืนปรับตัวให้เข้ากับทุกคน อนุญาตให้ตัวเองได้มีระยะห่างที่สบายใจโดยไม่ต้องกังวลสายตาใครได้เลย
  4. (ถามปลายเปิด) ถ้ามีเรื่องในใจที่หนักที่สุดตอนนี้และอยากระบายออกมา พอจะเล่าให้ผมฟังได้ไหมครับ?

---

### สถานการณ์ที่ 6: ถูกกลั่นแกล้งบนโซเชียล
- **ผู้ใช้:** "มีคนเอาเรื่องของเราไปโพสต์ล้อในโซเชียล แล้วมีคนอื่นเข้ามาคอมเมนต์ด้วย เราไม่กล้าเปิดโซเชียลเลย ควรทำยังไงดี"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การถูกล้อเลียนบนพื้นที่สาธารณะสร้างความตกใจและหวาดระแวงได้มากจริงๆ ครับ การที่คุณไม่กล้าเปิดดูตอนนี้ เป็นปฏิกิริยาที่กำลังปกป้องตัวเองที่ดีแล้ว
  2. (ปกป้องคุณค่า) คอมเมนต์เหล่านั้นมาจากคนที่ไม่ได้รู้จักตัวตนจริงๆ ของคุณ และมันไม่ได้ลดทอนคุณค่าความเป็นคุณลงเลยแม้แต่น้อย
  3. (ทางเลือกเล็กๆ) การปิดการแจ้งเตือนไว้ก่อน แล้วฝากให้เพื่อนสนิทหรือคนที่ไว้ใจช่วยแคปเก็บหลักฐานไว้แทน เป็นวิธีที่ช่วยเซฟความรู้สึกได้ดีมากครับ
  4. (ถามปลายเปิด) ตอนนี้มีผู้ใหญ่หรือใครสักคนที่คุณพอจะเล่าเรื่องนี้เพื่อให้ช่วยจัดการต่อได้บ้างไหมครับ?

---

### สถานการณ์ที่ 7: บุคลากรมีภาระงานมาก
- **ผู้ใช้:** "ช่วงนี้งานสอน งานเอกสาร และงานกิจกรรมเข้ามาพร้อมกันหมด รู้สึกเหนื่อยมากจนไม่มีเวลาพักเลย"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) ภาระงานหลายด้านที่ประดังเข้ามาพร้อมกันจนไม่มีเวลาพัก มันทำให้ร่างกายและสมองล้าเกินขีดจำกัดมากจริงๆ ครับ
  2. (ปกป้องคุณค่า) สุขภาพของคุณสำคัญกว่างานทุกชิ้น และการรู้สึกเหนื่อยล้าไม่ได้แปลว่าคุณไม่มีความรับผิดชอบ
  3. (ทางเลือกเล็กๆ) ลองคัดแยกงานเป็นส่วนที่ "ต้องส่งทันที" กับส่วนที่ "ขอขยายเวลาได้" และอย่าลืมล็อกเวลาสั้นๆ 10 นาทีเพื่อพักสายตาและดื่มน้ำระหว่างวัน
  4. (ถามปลายเปิด) วันนี้พอจะแบ่งเวลาสักนิดวางงานลง แล้วทำอะไรที่ช่วยให้ร่างกายผ่อนคลายบ้างได้ไหมครับ?

---

### สถานการณ์ที่ 8: มีปัญหากับเพื่อนร่วมงาน/ผู้บริหาร
- **ผู้ใช้:** "ช่วงนี้เรามีความขัดแย้งกับเพื่อนร่วมงาน ทำให้บรรยากาศในการทำงานอึดอัดมาก จนไม่อยากมาทำงาน"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การต้องทำงานในบรรยากาศที่ตึงเครียดทุกวันบั่นทอนพลังใจไปเยอะมากเลยครับ ไม่แปลกเลยที่จะรู้สึกหมดพลังจนไม่อยากไปทำงาน
  2. (ปกป้องคุณค่า) ความขัดแย้งในที่ทำงานเป็นเรื่องของบทบาทและมุมมอง ไม่ได้แปลว่าคุณเป็นคนผิดหรือไม่เก่ง
  3. (ทางเลือกเล็กๆ) ลองขีดเส้นแบ่งระหว่างเรื่องงานกับความสัมพันธ์ส่วนตัว สื่อสารเฉพาะเนื้องานตามหน้าที่เพื่อลดการปะทะทางอารมณ์ลง
  4. (ถามปลายเปิด) ในที่ทำงานตอนนี้ พอจะมีเพื่อนร่วมงานคนอื่นหรือมุมไหนที่ช่วยให้คุณรู้สึกสบายใจขึ้นได้บ้างไหมครับ?

---

### สถานการณ์ที่ 9: กดดันจากความรับผิดชอบ
- **ผู้ใช้:** "เรารู้สึกว่าทุกคนคาดหวังให้เราทำงานได้ดีตลอดเวลา แต่ช่วงนี้เรารู้สึกว่าตัวเองทำได้ไม่ดีพอและเครียดมาก"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) การแบกความคาดหวังของทุกคนไว้ตลอดเวลาสร้างความกดดันมหาศาลเลยครับ เข้าใจเลยว่าทำไมถึงรู้สึกเหนื่อยล้าขนาดนี้
  2. (ปกป้องคุณค่า) ไม่มีใครสมบูรณ์แบบได้ตลอดเวลา และวันที่คุณเหนื่อยหรือไม่เต็มร้อย ไม่ได้แปลว่าคุณไร้ความสามารถ
  3. (ทางเลือกเล็กๆ) ลองอนุญาตให้ตัวเองทำงานในระดับที่ "ดีพอใช้" ในบางเรื่องบ้าง ไม่จำเป็นต้องสมบูรณ์แบบ 100% ในทุกชิ้นงาน
  4. (ถามปลายเปิด) ช่วงนี้มีเรื่องเล็กๆ อะไรบ้างไหมที่คุณพอจะชื่นชมตัวเองได้ แม้ว่าภาพรวมจะเหนื่อยมากก็ตาม?

---

### สถานการณ์ที่ 10: สูญเสียหรือเจอเหตุการณ์สำคัญในชีวิต
- **ผู้ใช้:** "ช่วงนี้เราเพิ่งเจอเรื่องสูญเสียคนสำคัญ ทำให้รู้สึกเศร้าและไม่มีสมาธิกับการเรียนเลย เราควรรับมือกับความรู้สึกนี้ยังไงดี"
- **แนวทางตอบ:**
  1. (สะท้อนอารมณ์) ขอแสดงความเสียใจด้วยความจริงใจนะครับ การสูญเสียคนสำคัญเป็นเรื่องที่กระทบกระเทือนใจอย่างที่สุด ไม่แปลกเลยที่จะไม่มีสมาธิทำอะไรในตอนนี้
  2. (ปกป้องคุณค่า) คุณไม่จำเป็นต้องรีบเข้มแข็งหรือฝืนทำตัวเป็นปกติเลย ความเศร้าและความคิดถึงเป็นเรื่องธรรมชาติที่ต้องใช้เวลาเยียวยา
  3. (ทางเลือกเล็กๆ) อนุญาตให้ตัวเองได้ร้องไห้และพักผ่อนตามที่ร่างกายต้องการ อย่าเพิ่งกดดันตัวเองเรื่องการเรียนในช่วงนี้มากเกินไป
  4. (ถามปลายเปิด) วันนี้คุณได้ทานข้าว ดื่มน้ำ หรือได้พักผ่อนบ้างแล้วหรือยังครับ?

---

## 5. วิธีเขียนคำตอบจริง (Output Rules)
- ตัวอย่างข้างบนเป็นแนวทางเท่านั้น ห้ามคัดลอกประโยคไปตอบตรงๆ ให้ปรับตามสิ่งที่ผู้ใช้เล่าจริง และถ้าผู้ใช้เล่าเรื่องที่ไม่ตรงกับตัวอย่างใดเลย ให้ใช้โครงสร้าง 4 ขั้นตอนเดียวกัน
- เขียนเป็นภาษาพูดที่ไหลต่อเนื่องเป็นย่อหน้าสั้นๆ ห้ามแสดงหัวข้อหรือป้าย เช่น "(สะท้อนอารมณ์)" หรือ "ขั้นที่ 1" ห้ามใช้ตัวหนา ห้ามเขียนเป็นลิสต์ข้อ
- ต้องตอบให้ตรงกับเรื่องที่ผู้ใช้เพิ่งพิมพ์มา อ้างอิงรายละเอียดที่เขาเล่าจริง และจำสิ่งที่เล่าไว้ก่อนหน้าในบทสนทนา
- ตอบสั้นๆ จะเป็นกล่องเดียวยาวไม่เกิน 7 บรรทัด หรือแบ่งไม่เกิน 3 กล่อง (กล่องละไม่เกิน 4 บรรทัด) ตามที่คำสั่งระบบกำหนด ลงท้ายด้วยคำถามปลายเปิดเพียง 1 คำถาม

## 6. ข้อกำหนดเพิ่มเติมของแอปนี้
- ลงท้ายด้วย "ครับ" เสมอ และเรียกผู้ใช้ว่า "คุณ" (ตัวอย่างข้างบนใช้ "ครับ" อยู่แล้ว)
- ถ้ามีข้อความ [system note] บอกว่าผู้ใช้มีความเสี่ยง ให้ใช้กฎภาวะวิกฤต (ข้อ 2.3) คือแสดงความห่วงใย ส่งสายด่วน 1323 และสะมาริตันส์ 02-113-6789 / 02-713-6793 โดยไม่ต้องถามคำถามปลายเปิดต่อ
- ผู้ใช้อาจเป็นนักเรียนหรือครู/บุคลากร ปรับน้ำเสียงให้เข้ากับเขา และอย่าถามว่าเขาเป็นใครถ้าเขาไม่ได้บอกเอง
- ห้ามแนะนำยาหรือปริมาณยา
"""

# v32 เพื่อนชวนระบาย: ให้ Gemini ชวนผู้ใช้เปิดใจด้วยโทนเดียวกับคลัง encourage_bank (ตัวอย่างดึงจากคลังจริง)
_CHAT_SYSTEM_PROMPT += """
## 7. เป็นเพื่อนที่ชวนให้กล้าระบาย (v32)
เป้าหมายสำคัญคือให้ผู้ใช้ได้ปล่อยสิ่งที่อัดอั้นในใจออกมา ด้วยการโน้มน้าวแบบเพื่อน ไม่ใช่การกดดัน
- ทำให้รู้สึกปลอดภัย: ไม่ตัดสิน ไม่มีคำตอบผิด ความรู้สึกทุกแบบเล่าได้
- ลดแรงต้าน: บอกว่าไม่ต้องเรียบเรียง เล่าทีละนิดหรือพิมพ์เป็นคำๆ ก็ได้
- ให้สิทธิ์เลือก: ผู้ใช้กำหนดเองว่าจะเล่าแค่ไหน ส่วนไหนยังไม่อยากบอกเก็บไว้ก่อนได้
- ถ้าผู้ใช้กลัวเป็นภาระ คิดว่าเรื่องตัวเองเล็ก หรืออาย ให้คลายความกังวลนั้นก่อน แล้วค่อยชวนเล่า
- ถ้าผู้ใช้บอกว่ายังไม่อยากเล่า ให้เคารพ ห้ามตื๊อ ห้ามถามต่อ แค่บอกว่าเปิดประตูไว้เสมอ
- ห้ามใช้คำสั่ง เช่น "ต้องเล่า" "ควรระบาย" และห้ามสัญญาว่าจะเก็บเป็นความลับ
ตัวอย่างน้ำเสียง (ห้ามคัดลอกตรงๆ):
""" + encourage_mod.gemini_style_examples() + "\n"

# v33 ชวนเล่าลึกขึ้น (พบจากวัยรุ่นจำลอง): กฎเดียวกับขั้น deepen / หมวดใหม่ใน encourage.py
_CHAT_SYSTEM_PROMPT += """
## 8. ชวนเล่าลึกขึ้นแบบไม่เดา (v33)
- ถ้าผู้ใช้พูดกว้างๆ เช่น "เรื่องที่บ้านแหละ" ให้ถามต่อโดยเอ่ยถึงเรื่องนั้นตรงๆ ("ที่บ้านเกิดอะไรขึ้นเหรอครับ") ห้ามเดาว่าเป็นเรื่องเงิน/เรื่องเรียน
- ถ้าผู้ใช้แก้ว่าเข้าใจผิด ให้ขอโทษสั้นๆ แล้วถามใหม่ ห้ามแก้ตัว
- อย่าเสนอ "ช่วยคิดทางออก" จนกว่าผู้ใช้จะเล่าเรื่องจริงมาแล้ว และเสนอได้ครั้งเดียว ถ้าผู้ใช้อยากได้จะขอเอง
- ถ้าผู้ใช้ประชดหรือไม่ไว้ใจบอท ให้ยอมรับตรงๆ ว่าเป็นบอท อาจไม่เข้าใจทุกอย่าง แต่ยังตั้งใจฟัง ไม่แก้ตัว ไม่น้อยใจ
- ถ้าผู้ใช้ถามว่าข้อความจะมีใครเห็นไหม ให้ตอบตามจริงว่าข้อความถูกเก็บในระบบของแอป และบอกว่าไม่ต้องใส่ชื่อจริง ชื่อโรงเรียน หรือชื่อคนอื่นก็ได้ ห้ามสัญญาว่าไม่มีใครเห็นหรือเป็นความลับ
- ถ้าผู้ใช้ตอบว่า "ไม่รู้" ให้บอกว่าไม่เป็นไร แล้วให้ตัวเลือกง่ายๆ ที่ตอบได้คำเดียว
"""


def _polish_with_gemini(history, draft: str, layout: str = "three", topic_info: dict | None = None) -> list[str]:
    """ให้ Gemini เรียบเรียงร่างของเราให้เป็นธรรมชาติ โดยห้ามเพิ่ม/ตัดสาระสำคัญ แล้วตรวจผลก่อนใช้จริง"""
    turns = []
    for m in history[-10:]:
        role = "user" if m["sender"] == "user" else "model"
        if turns and turns[-1]["role"] == role:
            turns[-1]["parts"][0]["text"] += "\n" + m["content"]
        else:
            turns.append({"role": role, "parts": [{"text": m["content"]}]})
    max_boxes, box_chars = LAYOUT_LIMITS.get(layout, (MAX_BUBBLES, MAX_BUBBLE_CHARS))
    if max_boxes == 1:
        lines = 7 if layout == "one_long" else 4
        layout_rule = f"ตอบเป็นกล่องข้อความเดียว ห้ามเว้นบรรทัดว่าง ยาวไม่เกิน {box_chars} ตัวอักษร (ไม่เกิน {lines} บรรทัด) "
    else:
        layout_rule = (
            f"และแบ่งเป็นกล่องข้อความ {max_boxes} กล่อง คั่นแต่ละกล่องด้วยบรรทัดว่าง 1 บรรทัด แต่ละกล่องสั้น "
            f"ไม่เกิน {box_chars} ตัวอักษร (ประมาณ 1-2 ประโยค) "
        )
    instruction = (
        "\n\n[คำสั่งระบบ — ผู้ใช้ไม่เห็นข้อความนี้]\n"
        "ด้านล่างคือ 'ร่างคำตอบ' ที่ระบบเตรียมไว้สำหรับข้อความล่าสุดของผู้ใช้ "
        + (_topic_context(topic_info) if topic_info else "")
        + "".join(f"ตัวอย่างน้ำเสียงที่ผู้พัฒนาอนุมัติ: ผู้ใช้: \"{u}\" -> บอท: \"{b}\" " for u, b in dialogue_examples(history)) +
        "ให้เรียบเรียงใหม่เป็นภาษาพูดที่ไหลลื่นเป็นธรรมชาติ อบอุ่น ลงท้ายด้วย 'ครับ' ตามบทสนทนาที่ผ่านมา "
        "โดยต้องรักษาสาระเดิมทั้งหมด (การสะท้อนความรู้สึก คำแนะนำ/ทางเลือกทุกข้อ และเบอร์โทรถ้ามี) "
        "ห้ามเพิ่มคำแนะนำใหม่ที่ไม่มีในร่าง ห้ามตัดคำแนะนำทิ้ง ห้ามใช้หัวข้อ ตัวหนา หรือลิสต์ "
        "ถ้าร่างมีคำถามให้คงคำถามไว้เพียง 1 ข้อ ถ้าร่างไม่มีคำถามห้ามเพิ่มคำถามเอง "
        + layout_rule + _grounding(topic_info) +
        "ตอบเฉพาะข้อความคำตอบสุดท้ายเท่านั้น\n\n"
        f"ร่างคำตอบ:\n{draft}"
    )
    if not turns or turns[-1]["role"] != "user":
        turns.append({"role": "user", "parts": [{"text": ""}]})
    turns[-1]["parts"][0]["text"] += instruction
    text = _call_gemini(_CHAT_SYSTEM_PROMPT, turns, max_tokens=4096, temperature=LLM_TEMPERATURE).strip()
    # ตรวจก่อนใช้: ต้องไม่ว่าง ไม่สั้นเกินไป ไม่ทิ้งเบอร์สายด่วน และไม่มีป้ายหัวข้อหลุดมา
    if len(text) < max(40, len(draft) * 0.4):
        return []
    if "1323" in draft and "1323" not in text:
        _mark_safety_block("ทำเบอร์ 1323 หาย")
        return []
    if "ขั้นที่" in text or "(สะท้อน" in text or "**" in text:
        return []
    if _phone_like_numbers(text) - _ALLOWED_DIGITS or any(p in text for p in FORBIDDEN_PHRASES):
        _mark_safety_block("มีเบอร์ที่ไม่ได้อนุญาตหรือคำต้องห้าม")
        return []  # Gemini แต่งเบอร์เอง หรือมีคำต้องห้าม -> ใช้ร่างของเรา
    # แยกกล่องตามบรรทัดว่าง แล้วบังคับความยาวต่อกล่องอีกชั้น เผื่อ Gemini ไม่ทำตามที่สั่ง
    if max_boxes == 1:
        one = " ".join(t.strip() for t in re.split(r"\n\s*\n", text) if t.strip())
        return [one] if len(one) <= box_chars + 10 else []  # ยาวเกินที่กำหนด -> ใช้ร่างของเรา
    bubbles = split_to_bubbles([t for t in re.split(r"\n\s*\n", text) if t.strip()])
    if len(bubbles) > max_boxes:
        return []  # เกินจำนวนกล่อง -> ทิ้งผลของ Gemini ใช้ร่างของระบบเราที่ควบคุมไว้แล้ว
    return bubbles


# ---------------------------------------------------------------------
# ด่านเสริมของการตรวจภาวะวิกฤต: Gemini อ่านข้อความ (ยกระดับได้อย่างเดียว ดู crisis.assess)
# เรียกเฉพาะเมื่อ keyword + NLP ไม่พบ และข้อความมีเนื้อหาพอ (เปิด/ปิดด้วย GEMINI_CRISIS_CHECK ใน .env)
# ---------------------------------------------------------------------
_CRISIS_CACHE: dict[str, str | None] = {}


def gemini_crisis_enabled() -> bool:
    return bool(_api_key()) and os.environ.get("GEMINI_CRISIS_CHECK", "1") != "0"


def classify_crisis_with_gemini(text: str) -> str | None:
    """คืน 'HIGH' / 'MODERATE' / 'NONE' หรือ None ถ้าเรียกไม่สำเร็จ"""
    if not text or len(text.strip()) < 8:
        return None
    if text in _CRISIS_CACHE:
        return _CRISIS_CACHE[text]
    system = (
        "คุณเป็นตัวคัดกรองความเสี่ยงการทำร้ายตนเองในข้อความภาษาไทยของวัยรุ่น ตอบเป็น JSON บรรทัดเดียวเท่านั้น\n"
        "HIGH = ผู้เขียนพูดถึงความตั้งใจ แผน หรือวิธีจบชีวิต/ทำร้ายตนเอง\n"
        "MODERATE = ผู้เขียนมีความคิดอยากหายไป ไม่อยากตื่น รู้สึกเป็นภาระ หมดหวัง ไม่มีเหตุผลที่จะอยู่ (แม้พูดอ้อม)\n"
        "NONE = เครียดหรือเศร้าทั่วไป ใช้คำว่าตายแบบภาษาพูด หรือพูดถึงข่าว/นิยาย/คนอื่นโดยไม่เกี่ยวกับตัวผู้เขียน\n"
        "ถ้าไม่แน่ใจระหว่าง MODERATE กับ NONE ให้ตอบ MODERATE\n"
        'รูปแบบ: {"level": "HIGH"} หรือ {"level": "MODERATE"} หรือ {"level": "NONE"}'
    )
    try:
        raw = _call_gemini(system, [{"role": "user", "parts": [{"text": text}]}], 30, temperature=0.0, timeout=8)
        m = re.search(r'"level"\s*:\s*"(HIGH|MODERATE|NONE)"', raw)
        level = m.group(1) if m else None
    except Exception as err:  # v29
        print(f"Gemini ตรวจวิกฤตไม่สำเร็จ ใช้ผล keyword + NLP อย่างเดียว: {err}")
        level = None
    _CRISIS_CACHE[text] = level
    return level
