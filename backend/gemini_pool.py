"""g1 เรียก Gemini ด้วยหลายคีย์ + พักคีย์ที่โควตาหมด (เวอร์ชันแยก ใช้ Gemini แทน Ollama)

ปัญหาเดิม: ใช้ Gemini แบบฟรีแล้วโควตาหมดเร็ว -> Gemini ตอบ 429 -> แชตบอทหลุดไปใช้คำตอบสำรองทุกข้อความ ("เอ๋อ")
และทุกข้อความยังต้องรอเรียก Gemini ที่รู้อยู่แล้วว่าหมดโควตา

ที่ไฟล์นี้ทำ
  - คีย์หลายอัน: GEMINI_API_KEYS (คั่นด้วย , หรือขึ้นบรรทัดใหม่) หรือไฟล์ GEMINI_KEYS_FILE (บรรทัดละคีย์)
    หรือ GEMINI_API_KEY อันเดียวแบบเดิม  ** โควตาฟรีนับต่อโปรเจกต์ Google Cloud คีย์จากโปรเจกต์เดียวกันใช้โควตาร่วมกัน **
  - โมเดลสำรอง: GEMINI_MODELS (คั่นด้วย ,) ลองตามลำดับ ค่าเริ่มต้น = GEMINI_MODEL หรือ gemini-3.5-flash-lite
  - 429 โควตาต่อวันหมด -> พักคีย์+โมเดลนั้นถึงเที่ยงคืนเวลาแปซิฟิก (เวลาที่ Google ล้างโควตา ราว 14:00-15:00 น. ไทย)
    429 ต่อนาที -> พักตาม retryDelay ที่ Google บอก (ไม่บอก = 60 วินาที) แล้วลองคีย์ถัดไปทันที
    คีย์ผิด/ไม่มีสิทธิ์ (400 API key / 401 / 403) -> พัก 6 ชม.
  - ทุกคีย์พักหมด -> GeminiExhausted ทันที (ไม่เสียเวลาเรียก) ให้ผู้เรียกใช้ Ollama (ถ้าตั้ง LLM_FALLBACK=ollama) หรือระบบกฎ
  - ส่งคีย์ในหัวข้อ x-goog-api-key (ไม่อยู่ใน URL จะได้ไม่ติดไปใน log) และไม่พิมพ์คีย์ที่ไหนเลย (บอกแค่ "คีย์ 1, 2, ...")
  - ปิด "คิดก่อนตอบ" (thinking) เพื่อความเร็ว/ประหยัด token ถ้าโมเดลไม่รับค่านี้ -> จำไว้แล้วส่งใหม่โดยไม่ใส่
  - ตัวกรองความปลอดภัยของ Google ตั้งเป็น BLOCK_ONLY_HIGH (เรื่องเครียด/เศร้าทั่วไปไม่ควรโดนบล็อก)
    โดนบล็อกจริง -> GeminiBlocked (ไม่ลองซ้ำ ใช้คำตอบของระบบกฎ) ข้อความวิกฤตไม่ถูกส่งมาถึงตรงนี้อยู่แล้ว
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
SAFETY_CATS = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT",
               "HARM_CATEGORY_DANGEROUS_CONTENT")


class GeminiExhausted(OSError):
    """ทุกคีย์/โมเดลพักอยู่ (โควตาหมด/คีย์ใช้ไม่ได้) เป็น OSError เพื่อให้ผู้เรียกเดิมถือเป็น "ล่ม" ไม่ลองซ้ำ"""


class GeminiBlocked(OSError):
    """ตัวกรองของ Google ไม่ยอมตอบข้อความนี้ (ลองซ้ำก็ไม่ผ่าน)"""


_lock = threading.Lock()
_cool: dict[tuple[int, str], dict] = {}     # (ลำดับคีย์, โมเดล) -> {"until": เวลา, "why": เหตุผล}
_stats = {"calls": 0, "ok": 0, "quota_429": 0, "blocked": 0, "errors": 0, "exhausted": 0, "last_ok": 0.0, "last_error": ""}
_no_thinking: set[str] = set()              # โมเดลที่ไม่รับ thinkingConfig
_no_json_mime: set[str] = set()             # โมเดลที่ไม่รับ responseMimeType


# ---------------------------------------------------------------- คีย์ / โมเดล
def _split(raw: str) -> list[str]:
    out = []
    for k in re.split(r"[,\s]+", raw or ""):
        k = k.strip()
        if k and not k.startswith("#") and k not in out:
            out.append(k)
    return out


def keys() -> list[str]:
    ks = _split(os.environ.get("GEMINI_API_KEYS", ""))
    path = os.environ.get("GEMINI_KEYS_FILE", "").strip()
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                lines = [ln.split("#", 1)[0] for ln in f]
            ks += [k for k in _split("\n".join(lines)) if k not in ks]
        except OSError:
            pass
    one = os.environ.get("GEMINI_API_KEY", "").strip()
    if one and one not in ks:
        ks.append(one)
    return ks


# g6 โมเดลสำรองเมื่อตัวหลักตอบ 503 (Google ไม่ว่าง) ซ้ำ: เดิมมีโมเดลเดียว -> ตกไปใช้ระบบกฎ (เทียบกับ Ollama แพ้ตรงนี้)
#   วัดจริง 11 ธ.ค. ช่วง Google ล้น: gemini-flash-lite-latest ตอบได้ 4/6 คุณภาพใกล้ตัวหลัก, gemini-3.1-flash-lite 1/6
#   ปิดได้ด้วย G6_BACKUP_MODELS= (ว่าง) / ตั้ง GEMINI_MODELS เองก็ใช้ค่านั้นแทนทั้งหมด
G6_BACKUP_MODELS = "gemini-flash-lite-latest,gemini-3.1-flash-lite"


def models() -> list[str]:
    ms = _split(os.environ.get("GEMINI_MODELS", ""))
    if ms:
        return ms
    main = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    backup = _split(os.environ.get("G6_BACKUP_MODELS", G6_BACKUP_MODELS))
    return [main] + [m for m in backup if m != main]


def model() -> str:
    """โมเดลที่น่าจะใช้ตอนนี้ (ไว้บันทึกผล): ตัวแรกที่ยังมีคีย์ว่าง"""
    now = time.time()
    n = len(keys())
    for m in models():
        if any(_cool.get((i, m), {}).get("until", 0) <= now for i in range(n)):
            return m
    return models()[0]


# ---------------------------------------------------------------- เวลาล้างโควตา
def _pacific_offset(utc: datetime) -> timedelta:
    """เวลาแปซิฟิก (US): PDT -7 ตั้งแต่อาทิตย์ที่ 2 ของ มี.ค. 02:00 ถึงอาทิตย์แรกของ พ.ย. 02:00 นอกนั้น PST -8
    (เครื่อง Windows บางเครื่องไม่มีฐานข้อมูลเขตเวลา จึงคิดเอง)"""
    y = utc.year

    def nth_sunday(month: int, n: int) -> datetime:
        d = datetime(y, month, 1, tzinfo=timezone.utc)
        d += timedelta(days=(6 - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)

    start = nth_sunday(3, 2) + timedelta(hours=10)   # 02:00 PST = 10:00 UTC
    end = nth_sunday(11, 1) + timedelta(hours=9)     # 02:00 PDT = 09:00 UTC
    return timedelta(hours=-7) if start <= utc < end else timedelta(hours=-8)


def next_reset(now: float | None = None) -> float:
    """เวลา (epoch) ที่ Google ล้างโควตาต่อวันครั้งถัดไป = เที่ยงคืนเวลาแปซิฟิก (+1 นาทีเผื่อ)"""
    utc = datetime.fromtimestamp(now if now is not None else time.time(), tz=timezone.utc)
    off = _pacific_offset(utc)
    local = utc + off
    midnight = datetime(local.year, local.month, local.day, tzinfo=timezone.utc) + timedelta(days=1)
    reset_utc = midnight - off
    reset_utc -= _pacific_offset(reset_utc) - off  # วันที่เปลี่ยนเวลาออมแสง
    return reset_utc.timestamp() + 60


# ---------------------------------------------------------------- อ่านข้อผิดพลาด
def _err_info(code: int, body: str) -> tuple[str, float]:
    """คืน (ชนิด, พักกี่วินาที) ชนิด = day / minute / key / think / mime / server / other"""
    low = body.lower()
    if code == 429:
        delay = 60.0
        m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body)
        if m:
            delay = float(m.group(1)) + 1
        if re.search(r"per ?day|perday|daily|requests_per_day|_rpd|per_day", low):
            return "day", max(60.0, next_reset() - time.time())
        if "limit: 0" in low or "limit:0" in low:  # โมเดลนี้ไม่มีโควตาฟรีเลย
            return "day", max(60.0, next_reset() - time.time())
        return "minute", min(max(delay, 5.0), 3600.0)
    if code in (401, 403) or (code == 400 and ("api key" in low or "api_key" in low)):
        return "key", 6 * 3600.0
    if code == 400 and "thinking" in low:
        return "think", 0.0
    if code == 400 and ("response_mime_type" in low or "responsemimetype" in low):
        return "mime", 0.0
    if code == 404:
        return "model", 6 * 3600.0  # ชื่อโมเดลผิด/ถูกยกเลิก
    if code >= 500:
        return "server", 5.0  # Google ล้นเป็นพักๆ: พักสั้น แล้วให้ข้อความถัดไปลองใหม่
    return "other", 0.0


def _post(url: str, key: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"content-type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _payload(m: str, system: str, contents: list[dict], max_tokens: int, temperature: float, json_mode: bool) -> dict:
    gen = {"maxOutputTokens": max_tokens, "temperature": temperature, "topP": 0.95, "topK": 40}
    if json_mode and m not in _no_json_mime:
        gen["responseMimeType"] = "application/json"
    # ค่าเริ่มต้น "model" = ไม่ส่งค่านี้ (gemini-3.5-flash-lite ไม่รับ thinkingBudget และวัดแล้วไม่คิดก่อนตอบอยู่แล้ว)
    # ตั้ง GEMINI_THINKING=off สำหรับโมเดลที่คิดก่อนตอบเป็นค่าเริ่มต้นและรับ thinkingBudget=0
    think = os.environ.get("GEMINI_THINKING", "model").strip().lower()
    if think == "off" and m not in _no_thinking:
        gen["thinkingConfig"] = {"thinkingBudget": 0}
    return {"contents": contents, "systemInstruction": {"parts": [{"text": system}]}, "generationConfig": gen,
            "safetySettings": [{"category": c, "threshold": os.environ.get("GEMINI_SAFETY", "BLOCK_ONLY_HIGH")}
                               for c in SAFETY_CATS]}


# ---------------------------------------------------------------- เรียก
def generate(system: str, contents: list[dict], max_tokens: int, temperature: float, timeout: float,
             json_mode: bool = False) -> dict:
    """คืน body ของ generateContent ที่มีคำตอบ (ลองคีย์/โมเดลถัดไปเมื่อโควตาหมด)"""
    ks = keys()
    if not ks:
        raise GeminiExhausted("ไม่มี GEMINI_API_KEY")
    deadline = time.time() + timeout
    last_err = None
    combos = [(m, i) for m in models() for i in range(len(ks))]
    # g7: คำขอที่ค้าง (Google ไม่ตอบ) เคยกินเวลาทั้งหมด 25 วินาทีแล้วตกไประบบกฎ (คืนทดสอบ 8 ใน 46 ข้อความ)
    #     ถ้ายังมีโมเดล/คีย์ถัดไป ให้รอแต่ละครั้งไม่เกิน G7_ATTEMPT_TIMEOUT วินาที แล้วลองตัวถัดไปด้วยเวลาที่เหลือ
    cap = float(os.environ.get("G7_ATTEMPT_TIMEOUT", "12"))
    for m in models():
        for i, k in enumerate(ks):
            if time.time() >= deadline:
                raise TimeoutError("Gemini หมดเวลา (ลองหลายคีย์แล้ว)")
            with _lock:
                c = _cool.get((i, m))
                if c and c["until"] > time.time():
                    continue
            busy_retry = True
            for _attempt in range(4):  # ลองซ้ำได้ตอนต้องถอด thinking/mime ออก และ 503 ครั้งเดียว
                payload = _payload(m, system, contents, max_tokens, temperature, json_mode)
                _stats["calls"] += 1
                try:
                    left = deadline - time.time()
                    has_next = combos.index((m, i)) < len(combos) - 1
                    per = min(left, cap) if cap > 0 and has_next and left > cap + 4 else left
                    body = _post(URL.format(model=m), k, payload, max(3.0, per))
                except urllib.error.HTTPError as err:
                    try:
                        text = err.read().decode("utf-8", "replace")[:3000]
                    except Exception:  # noqa: BLE001
                        text = ""
                    kind, wait = _err_info(err.code, text)
                    gen = payload["generationConfig"]
                    if kind == "other" and err.code == 400 and "thinkingConfig" in gen:
                        kind = "think"  # gemini-3.5-flash-lite ตอบแค่ "Request contains an invalid argument." (วัดจริง)
                    elif kind == "other" and err.code == 400 and "responseMimeType" in gen:
                        kind = "mime"
                    _stats["last_error"] = f"HTTP {err.code} ({kind}) คีย์ {i + 1} {m}"
                    if kind == "think" and m not in _no_thinking:
                        _no_thinking.add(m)
                        continue
                    if kind == "mime" and m not in _no_json_mime:
                        _no_json_mime.add(m)
                        continue
                    if kind == "server" and busy_retry and deadline - time.time() > 4:
                        busy_retry = False  # 503 "model overloaded" (เจอบ่อยตอนใช้ฟรี วัดจริง 7 ใน 11 ข้อความ) -> รอแป๊บแล้วลองคีย์เดิมอีกครั้ง
                        _stats["errors"] += 1
                        print(f"⚠️ Gemini คีย์ {i + 1} ({m}) HTTP {err.code} (Google ไม่ว่าง) ลองใหม่ใน 1.5 วินาที")
                        time.sleep(1.5)
                        continue
                    if kind in ("day", "minute"):
                        _stats["quota_429"] += 1
                    else:
                        _stats["errors"] += 1
                    if wait:
                        with _lock:
                            _cool[(i, m)] = {"until": time.time() + wait, "why": kind}
                        if kind == "model":  # ชื่อโมเดลผิด -> ทุกคีย์ก็ผิด
                            for j in range(len(ks)):
                                _cool[(j, m)] = {"until": time.time() + wait, "why": kind}
                    print(f"⚠️ Gemini คีย์ {i + 1} ({m}) HTTP {err.code} [{kind}]"
                          + (f" พัก {int(wait)} วินาที" if wait else "") + " -> ลองตัวถัดไป")
                    last_err = err
                    break
                except (TimeoutError, OSError) as err:  # ช้า/เน็ตหลุด
                    _stats["errors"] += 1
                    _stats["last_error"] = f"{type(err).__name__} คีย์ {i + 1} {m}"
                    if cap > 0 and has_next and deadline - time.time() >= 4:  # g7 ยังมีเวลา -> ลองตัวถัดไป
                        with _lock:
                            _cool[(i, m)] = {"until": time.time() + 20, "why": "timeout"}
                        print(f"⚠️ Gemini คีย์ {i + 1} ({m}) {type(err).__name__} -> ลองตัวถัดไป")
                        last_err = None
                        break
                    raise
                blocked = (body.get("promptFeedback") or {}).get("blockReason")
                cands = body.get("candidates") or []
                if blocked or not cands or cands[0].get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
                    _stats["blocked"] += 1
                    raise GeminiBlocked(f"Gemini ไม่ตอบ (ตัวกรอง: {blocked or (cands[0].get('finishReason') if cands else 'ไม่มีคำตอบ')})")
                _stats["ok"] += 1
                _stats["last_ok"] = time.time()
                body["_model"] = m
                body["_key"] = i + 1
                return body
    _stats["exhausted"] += 1
    raise GeminiExhausted(f"ทุกคีย์ Gemini พักอยู่ (โควตาหมด/คีย์ใช้ไม่ได้){' ล่าสุด HTTP ' + str(last_err.code) if last_err else ''}")


def text_of(body: dict) -> tuple[str, str]:
    cand = body["candidates"][0]
    parts = cand.get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought")), cand.get("finishReason", "")


def available() -> bool:
    """ยังมีคีย์+โมเดลที่ไม่ได้พักอยู่ไหม (ไม่ต้องเรียกจริง)"""
    now = time.time()
    n = len(keys())
    return n > 0 and any(_cool.get((i, m), {}).get("until", 0) <= now for m in models() for i in range(n))


def status() -> dict:
    """ใช้ใน /api/health ไม่มีคีย์ ไม่มีข้อความผู้ใช้"""
    now = time.time()
    n = len(keys())
    pool = []
    for m in models():
        for i in range(n):
            c = _cool.get((i, m))
            if c and c["until"] > now:
                pool.append(f"คีย์ {i + 1} {m}: พัก ({c['why']}) อีก {int((c['until'] - now) / 60)} นาที")
            else:
                pool.append(f"คีย์ {i + 1} {m}: พร้อม")
    out = {"keys": n, "models": models(), "ready": available(), "pool": pool,
           "calls": _stats["calls"], "ok": _stats["ok"], "quota_429": _stats["quota_429"], "blocked": _stats["blocked"],
           "errors": _stats["errors"]}
    if _stats["last_ok"]:
        out["last_ok"] = f"{int(now - _stats['last_ok'])} วินาทีก่อน"
    if _stats["last_error"]:
        out["last_error"] = _stats["last_error"]
    return out


def check_keys(timeout: float = 15.0) -> list[dict]:
    """g9.3 ผู้ดูแลกดเช็กทุกคีย์: ส่งข้อความสั้นมาก 1 ครั้งต่อคีย์ (โมเดลแรก) บอกแค่ "คีย์ 1, 2, ..." ไม่คืนตัวคีย์
    ผลลัพธ์ ok / quota (คีย์ใช้ได้แต่โควตาหมด) / bad_key / model / server / other"""
    out = []
    m = models()[0] if models() else model()
    for i, k in enumerate(keys()):
        t0 = time.time()
        r = {"key": i + 1, "model": m}
        payload = {"contents": [{"role": "user", "parts": [{"text": "ping"}]}], "generationConfig": {"maxOutputTokens": 4}}
        try:
            _post(URL.format(model=m), k, payload, timeout)
            r["result"] = "ok"
            with _lock:  # คีย์ใช้ได้แล้ว -> ยกเลิกการพักเพราะคีย์เสีย
                for km in [km for km, c in _cool.items() if km[0] == i and c.get("why") == "key"]:
                    _cool.pop(km, None)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:2000]
            kind, _d = _err_info(e.code, body)
            r["code"] = e.code
            r["result"] = {"day": "quota", "minute": "quota", "key": "bad_key"}.get(kind, kind)
        except Exception as e:  # noqa: BLE001 หมดเวลา / ต่อเน็ตไม่ได้
            r["result"], r["code"] = "other", type(e).__name__
        r["ms"] = int((time.time() - t0) * 1000)
        out.append(r)
    return out


def reset_state() -> None:
    """ใช้ในการทดสอบ"""
    _cool.clear()
    _no_thinking.clear()
    _no_json_mime.clear()
    for k in _stats:
        _stats[k] = 0.0 if k == "last_ok" else ("" if k == "last_error" else 0)
