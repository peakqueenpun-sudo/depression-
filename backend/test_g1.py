"""g1: Gemini หลายคีย์ + พักคีย์ที่โควตาหมด + สำรองด้วย Ollama (ไม่เรียก Gemini จริง ใช้ตัวจำลองทั้งหมด)"""
import io
import json
import os
import sys
import tempfile
import time
import urllib.error
from datetime import datetime, timezone
from unittest import mock

for k in ("GEMINI_API_KEYS", "GEMINI_KEYS_FILE", "GEMINI_API_KEY", "GEMINI_MODELS", "GEMINI_MODEL", "LLM_FALLBACK",
          "OLLAMA_URL", "CHAT_MODE"):
    os.environ.pop(k, None)
os.environ["EMBED_PROVIDER"] = "none"
os.environ["GEMINI_THINKING"] = "off"  # ทดสอบเส้นทางที่ส่ง thinkingBudget=0
os.environ["G6_BACKUP_MODELS"] = ""  # g6 ทดสอบพฤติกรรมคีย์/โควตาของโมเดลเดียว (โมเดลสำรองทดสอบใน test_g6)
from backend import gemini_pool as G  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"  got={got}"))
    if not ok:
        fails += 1


def http_err(code, body):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(json.dumps(body).encode()))


OK = {"candidates": [{"content": {"parts": [{"text": '{"reply": ["สวัสดีครับ"]}'}]}, "finishReason": "STOP"}]}
DAY = {"error": {"code": 429, "message": "You exceeded your current quota", "details": [
    {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
     "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "40s"}]}}
MIN = {"error": {"code": 429, "message": "quota", "details": [
    {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
     "violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}]}}

# ---------------- คีย์
os.environ["GEMINI_API_KEYS"] = "AAA, BBB\nAAA"
with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
    f.write("# คีย์ของเรา\nCCC\n\nBBB  # ซ้ำ\n")
os.environ["GEMINI_KEYS_FILE"] = f.name
os.environ["GEMINI_API_KEY"] = "DDD"
check("รวมคีย์จาก env + ไฟล์ + คีย์เดิม ไม่ซ้ำ ข้ามบรรทัด #", G.keys() == ["AAA", "BBB", "CCC", "DDD"], G.keys())
os.environ["GEMINI_KEYS_FILE"] = f.name + ".missing"
check("ไฟล์คีย์หายไม่พัง", G.keys() == ["AAA", "BBB", "DDD"], G.keys())
os.environ.pop("GEMINI_API_KEY")
os.environ["GEMINI_API_KEYS"] = "K1,K2,K3"
check("โมเดลเริ่มต้น flash-lite (g6: ตามด้วยโมเดลสำรอง)", G.models()[0] == "gemini-3.5-flash-lite", G.models())

# ---------------- เวลาล้างโควตา (เที่ยงคืนแปซิฟิก)
ts = datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc).timestamp()   # 05:00 PST
check("ธ.ค. = PST: ล้างโควตา 08:00 UTC วันรุ่งขึ้น",
      datetime.fromtimestamp(G.next_reset(ts) - 60, tz=timezone.utc) == datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
ts = datetime(2026, 7, 1, 6, 30, tzinfo=timezone.utc).timestamp()    # 23:30 PDT 30 มิ.ย.
check("ก.ค. = PDT: ล้างโควตา 07:00 UTC",
      datetime.fromtimestamp(G.next_reset(ts) - 60, tz=timezone.utc) == datetime(2026, 7, 1, 7, 0, tzinfo=timezone.utc))

# ---------------- หมุนคีย์
seen = []


def fake_post(script):
    it = iter(script)

    def _p(url, key, payload, timeout):
        seen.append((url, key, payload))
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return json.loads(json.dumps(r))
    return _p


G.reset_state()
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(429, DAY), OK])):
    body = G.generate("sys", [{"role": "user", "parts": [{"text": "hi"}]}], 100, 0.3, 10, json_mode=True)
check("คีย์ 1 โควตาวันหมด -> ใช้คีย์ 2", body["_key"] == 2 and [s[1] for s in seen] == ["K1", "K2"], [s[1] for s in seen])
c = G._cool[(0, "gemini-3.5-flash-lite")]
check("คีย์ 1 พักถึงเวลาล้างโควตา (ไม่ใช่ 40 วินาที)", c["why"] == "day" and c["until"] > time.time() + 3600 * 0.9 * 0 + 60 and
      abs(c["until"] - G.next_reset()) < 5, c)
check("ไม่มีคีย์ใน URL", all("K1" not in s[0] and "K2" not in s[0] and "key=" not in s[0] for s in seen))
check("ขอ JSON + ปิด thinking + ตัวกรอง BLOCK_ONLY_HIGH",
      seen[-1][2]["generationConfig"].get("responseMimeType") == "application/json"
      and seen[-1][2]["generationConfig"].get("thinkingConfig") == {"thinkingBudget": 0}
      and all(x["threshold"] == "BLOCK_ONLY_HIGH" for x in seen[-1][2]["safetySettings"]))

seen.clear()
with mock.patch.object(G, "_post", fake_post([OK])):
    body = G.generate("sys", [], 100, 0.3, 10)
check("ข้อความถัดไปข้ามคีย์ 1 ที่พักอยู่ (ไม่เสียโควตาเรียกซ้ำ)", [s[1] for s in seen] == ["K2"], [s[1] for s in seen])

G.reset_state()
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(429, MIN), OK])):
    G.generate("sys", [], 100, 0.3, 10)
c = G._cool[(0, "gemini-3.5-flash-lite")]
check("429 ต่อนาที -> พักตาม retryDelay (~18 วิ)", c["why"] == "minute" and 10 < c["until"] - time.time() < 25, c)

G.reset_state()
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(429, DAY)] * 3)):
    try:
        G.generate("sys", [], 100, 0.3, 10)
        check("ทุกคีย์หมด -> GeminiExhausted", False)
    except G.GeminiExhausted:
        check("ทุกคีย์หมด -> GeminiExhausted", len(seen) == 3, len(seen))
seen.clear()
t0 = time.perf_counter()
with mock.patch.object(G, "_post", fake_post([])):
    try:
        G.generate("sys", [], 100, 0.3, 10)
    except G.GeminiExhausted:
        pass
check("หมดแล้วข้อความต่อไปไม่เรียก Gemini เลย (ตอบทันที)", not seen and time.perf_counter() - t0 < 0.1)
check("available() = False", not G.available())
st = json.dumps(G.status(), ensure_ascii=False)
check("สถานะไม่มีคีย์", "K1" not in st and "K2" not in st and "คีย์ 1" in st, st[:200])

G.reset_state()
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(400, {"error": {"message": "Thinking budget is not supported"}}), OK])):
    G.generate("sys", [], 100, 0.3, 10)
check("โมเดลไม่รับ thinking -> ส่งใหม่โดยไม่ใส่ คีย์เดิม", len(seen) == 2 and seen[1][1] == "K1"
      and "thinkingConfig" not in seen[1][2]["generationConfig"])

G.reset_state()
seen.clear()
BUSY = {"error": {"code": 503, "message": "The model is overloaded. Please try again later.", "status": "UNAVAILABLE"}}
with mock.patch.object(G, "_post", fake_post([http_err(503, BUSY), OK])), mock.patch.object(G.time, "sleep") as sl:
    body = G.generate("sys", [], 100, 0.3, 10)
check("503 Google ไม่ว่าง -> รอแล้วลองคีย์เดิมอีกครั้ง", body["_key"] == 1 and len(seen) == 2 and sl.called and not G._cool)
G.reset_state()
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(503, BUSY), http_err(503, BUSY), OK])), mock.patch.object(G.time, "sleep"):
    body = G.generate("sys", [], 100, 0.3, 10)
check("503 ซ้ำ -> พักคีย์นั้นสั้นๆ แล้วใช้คีย์ถัดไป", body["_key"] == 2 and G._cool[(0, "gemini-3.5-flash-lite")]["why"] == "server")

G.reset_state()
seen.clear()
GEN400 = {"error": {"code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT"}}
with mock.patch.object(G, "_post", fake_post([http_err(400, GEN400), http_err(400, GEN400), OK])):
    G.generate("sys", [], 100, 0.3, 10, json_mode=True)
check("400 ทั่วไป (วัดจริงกับ flash-lite) -> ถอด thinking แล้ว mime ทีละอย่าง คีย์เดิม ไม่พักคีย์",
      len(seen) == 3 and "thinkingConfig" not in seen[1][2]["generationConfig"]
      and "responseMimeType" not in seen[2][2]["generationConfig"] and {s[1] for s in seen} == {"K1"} and not G._cool)

G.reset_state()
with mock.patch.object(G, "_post", fake_post([http_err(400, {"error": {"message": "API key not valid. Please pass a valid API key."}}), OK])):
    body = G.generate("sys", [], 100, 0.3, 10)
check("คีย์ผิด -> พัก 6 ชม. แล้วใช้คีย์ถัดไป", body["_key"] == 2 and G._cool[(0, "gemini-3.5-flash-lite")]["why"] == "key")

G.reset_state()
with mock.patch.object(G, "_post", fake_post([{"promptFeedback": {"blockReason": "SAFETY"}}])):
    try:
        G.generate("sys", [], 100, 0.3, 10)
        check("ถูกตัวกรองบล็อก -> GeminiBlocked", False)
    except G.GeminiBlocked:
        check("ถูกตัวกรองบล็อก -> GeminiBlocked (ไม่พักคีย์)", not G._cool)

G.reset_state()
os.environ["GEMINI_MODELS"] = "gemini-3.5-flash-lite,gemini-x"
os.environ["GEMINI_API_KEYS"] = "K1"
seen.clear()
with mock.patch.object(G, "_post", fake_post([http_err(429, DAY), OK])):
    body = G.generate("sys", [], 100, 0.3, 10)
check("โมเดลแรกหมด -> ใช้โมเดลสำรอง", body["_model"] == "gemini-x" and "gemini-x" in seen[1][0])
os.environ.pop("GEMINI_MODELS")
os.environ["GEMINI_API_KEYS"] = "K1,K2"

# ---------------- ai.py / select_adapt / understand
from backend import ai, select_adapt as SA, understand as U  # noqa: E402

os.environ["LLM_PROVIDER"] = "gemini"
check("llm_provider = gemini (คีย์จาก GEMINI_API_KEYS)", ai.llm_provider() == "gemini")
check("Gemini ใช้เส้นทาง v47 โดยไม่ต้องตั้ง CHAT_MODE", U.enabled("gemini"))
G.reset_state()
with mock.patch.object(G, "_post", fake_post([OK])):
    out = SA.call_llm_json("gemini", "sys", "prompt")
check("call_llm_json(gemini) คืน JSON", out == {"reply": ["สวัสดีครับ"]}, out)

G.reset_state()
os.environ["LLM_FALLBACK"] = "ollama"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:11434"
SA._ollama.update(down_until=0.0)
with mock.patch.object(G, "_post", fake_post([http_err(429, DAY)] * 2)), \
        mock.patch.object(SA, "call_ollama_json", return_value={"reply": ["จาก Ollama"]}) as co:
    out = SA.call_llm_json("gemini", "sys", "prompt")
check("Gemini หมดทุกคีย์ -> ใช้ Ollama", out == {"reply": ["จาก Ollama"]} and co.called, out)
with mock.patch.object(SA, "call_ollama_json", side_effect=OSError("down")):
    try:
        SA.call_llm_json("gemini", "sys", "prompt")
        check("Ollama ก็ล่ม -> โยนข้อผิดพลาด (ให้ระบบกฎตอบ)", False)
    except OSError:
        check("Ollama ก็ล่ม -> โยนข้อผิดพลาด (ให้ระบบกฎตอบ) + พัก Ollama", SA._ollama["down_until"] > time.time())
with mock.patch.object(SA, "call_ollama_json") as co:
    try:
        SA.call_llm_json("gemini", "sys", "prompt")
    except OSError:
        pass
check("Ollama พักอยู่ -> ไม่เรียก Ollama ซ้ำ", not co.called)
# g3 แบ่งเวลา: มีตัวสำรอง -> Gemini ได้ไม่เกิน 15 วิ, Ollama ได้เวลาที่เหลือ (อย่างน้อย 10 วิ)
SA._ollama.update(down_until=0.0, fails=0, last_error="")
seen = {}
import backend.ai as AI  # noqa: E402
def fake_gem(system, contents, max_tokens, temperature, timeout=None, json_mode=False):
    seen["g"] = timeout
    raise TimeoutError("ช้า")
def fake_oll(system, prompt, temperature=None, timeout=None, num_predict=None):
    seen["o"] = timeout
    return {"reply": ["สำรอง"]}
with mock.patch.object(AI, "_call_gemini", fake_gem), mock.patch.object(SA, "call_ollama_json", fake_oll):
    out = SA._gemini_then_ollama("s", "p", 0.5, None, 25)
check("มีตัวสำรอง: Gemini ได้ 15 วิ Ollama ได้เวลาที่เหลือ", out == {"reply": ["สำรอง"]} and seen["g"] == 15 and 10 <= seen["o"] <= 25, seen)
with mock.patch.object(AI, "_call_gemini", return_value="ไม่ใช่ JSON"), mock.patch.object(SA, "call_ollama_json", fake_oll):
    out = SA._gemini_then_ollama("s", "p", 0.5, None, 25)
check("Gemini ตอบ JSON เสีย -> ใช้ Ollama", out == {"reply": ["สำรอง"]}, out)
os.environ.pop("LLM_FALLBACK")
with mock.patch.object(AI, "_call_gemini", fake_gem):
    try:
        SA._gemini_then_ollama("s", "p", 0.5, None, 25)
    except TimeoutError:
        pass
check("ไม่มีตัวสำรอง: Gemini ได้เวลาเต็ม", seen["g"] == 25, seen)
SA._ollama.update(down_until=0.0, fails=0, last_error="")
h = SA.ollama_status()
check("health มีสถานะ Gemini ไม่มีคีย์", h["provider"] == "gemini" and "gemini" in h and "K1" not in json.dumps(h), h)

# ---------------- g1_polish (เจอจริงตอนทดสอบกับ Gemini)
P = U.g1_polish
r = P(["โดนเทียบคงแย่นะครับ", 'ลองบอกแม่ตรงๆ ว่า ขอโฟกัสตรงนี้ก่อนนะ" หรือเดินไปห้องครับ'])
check("เครื่องหมายคำพูดข้างเดียว -> ลบ", '"' not in r[1], r)
check("คำพูดครบคู่ไม่แตะ", P(['เขาบอกว่า "ไม่เป็นไร" ครับ']) == ['เขาบอกว่า "ไม่เป็นไร" ครับ'])
r = P(["ขอโทษครับที่ถามซ้ำ ไม่ต้องเล่าใหม่ก็ได้นะครับ", "ขอโทษครับ ผมเข้าใจผิดเอง วิธีที่ลองไปแล้วไม่ได้ผลเลยสินะครับ"])
check("ขอโทษ 2 กล่อง -> เหลือกล่องเดียว", sum(x.startswith("ขอโทษ") for x in r) == 1 and r[1].startswith("วิธีที่ลอง"), r)
r = P(["นอนไม่หลับ ซื้อยานอนหลับกินเองไม่ได้นะครับ เพราะต้องให้แพทย์จ่ายยา", U.SLEEP_PILL_LINE])
check("กล่อง LLM ซ้ำกับประโยคความรู้ -> ตัดกล่อง LLM เก็บประโยคความรู้", r == [U.SLEEP_PILL_LINE], r)
r = P(["โทร 1323 ได้ตลอด", "โทรสายด่วน 1323 ได้ตลอด 24 ชั่วโมงครับ"])
check("กล่องที่มีเบอร์สายด่วนไม่ถูกตัด", len(r) == 2, r)

# ---------------- g2: กล่องแรกพูดลอยๆ / ถามว่าอยู่ที่ไหน (เจอจริงกับ Gemini)
A = U.g2_anchor
check("กล่องแรกลอยๆ -> เติมเหตุการณ์", A(["คงใจหายและช็อกน่าดูเลยนะครับ", "q"], "พ่อกับแม่จะหย่ากันแล้ว", "vent")[0]
      == "พ่อกับแม่จะหย่ากัน คงใจหายและช็อกน่าดูเลยนะครับ")
check("g3 มี 'เรา' กลางประโยค -> ไม่เติม (กันบอทพูดเหมือนยืนยัน)", A(["คงเจ็บมากเลยนะครับ"], "โดนเพื่อนนินทาว่าเราเฟค", "vent")[0] == "คงเจ็บมากเลยนะครับ")
check("g3 'เราโดน...' -> ตัด 'เรา' แล้วเติมได้", A(["คงเจ็บมากเลยนะครับ"], "เราโดนเพื่อนล้อทุกวัน", "vent")[0] == "โดนเพื่อนล้อทุกวัน คงเจ็บมากเลยนะครับ")
check("g3 ด่าตัวเอง -> ไม่เติม", A(["คงเหนื่อยนะครับ"], "โง่จริงๆ ทำอะไรก็พัง", "vent")[0] == "คงเหนื่อยนะครับ")
check("g3 'เยอะมาก' ไม่ถูกตัดเหลือ 'เย'", A(["คงหนักใจนะครับ"], "เป็นหนี้บัตรเครดิตเยอะมาก", "vent")[0] == "เป็นหนี้บัตรเครดิตเยอะมาก คงหนักใจนะครับ")
check("g3 'เมื่อเดือนที่แล้ว' ต้องอยู่ครบ", A(["คงใจหายนะครับ"], "ยายเสียเมื่อเดือนที่แล้ว", "vent")[0].startswith("ยายเสียเมื่อเดือนที่แล้ว"))
check("g3 แก้ความเข้าใจ/ประโยคต่อเนื่อง -> ไม่เติม", A(["คงเหนื่อยนะครับ"], "ไม่ใช่พี่สาว น้องสาวต่างหาก", "vent")[0] == "คงเหนื่อยนะครับ"
      and A(["คงเหนื่อยนะครับ"], "เพราะแม่กลัวไม่ปลอดภัย", "vent")[0] == "คงเหนื่อยนะครับ")
check("เอ่ยถึงเรื่องแล้วไม่เติม", A(["แม่บ่นทุกวันคงเหนื่อยใจนะครับ"], "แม่บ่นทุกวันเรื่องติดเกม", "vent")[0] == "แม่บ่นทุกวันคงเหนื่อยใจนะครับ")
check("คำถาม/ขอวิธีไม่เติม", A(["คงกังวลนะครับ"], "ไปหาจิตแพทย์แพงไหม", "vent")[0] == "คงกังวลนะครับ"
      and A(["คงกังวลนะครับ"], "พ่อกับแม่จะหย่ากันแล้ว", "advice")[0] == "คงกังวลนะครับ")
H = [{"sender": "user", "content": "พ่อกับแม่จะหย่ากันแล้ว"}]
check("ถาม 'ตอนนี้คุณอยู่ที่ไหน' นอกเรื่อง -> เปลี่ยนเป็นคำถามเรื่องที่เล่า", U.g2_no_where_q(["x", "ตอนนี้คุณอยู่ที่ไหนครับ"], H)[1] == U.OPEN_Q)
check("ผู้ใช้พูดถึงหนีออกจากบ้าน -> ถามที่อยู่ได้",
      U.g2_no_where_q(["ตอนนี้คุณอยู่ที่ไหนครับ"], [{"sender": "user", "content": "หนีออกจากบ้านมาแล้ว"}]) == ["ตอนนี้คุณอยู่ที่ไหนครับ"])
check("'ร้านอยู่ที่ไหนก็ได้' ไม่ใช่คำถามถึงผู้ใช้", U.g2_no_where_q(["ร้านอยู่ที่ไหนก็ได้"], H) == ["ร้านอยู่ที่ไหนก็ได้"])

# ---- g3
check("คำว่า 'รู้สึก' ซ้ำกันไม่นับว่าพูดถึงเรื่องแล้ว -> เติมเหตุการณ์",
      A(["คงรู้สึกหดหู่ใจมากเลยนะครับ", "q"], "ดูไอจีเพื่อนแล้วรู้สึกว่าตัวเองแย่กว่าทุกคน", "vent")[0].startswith("ดูไอจีเพื่อน"))
os.environ["G3_COST_DEDUP"] = "0"
check("G3_COST_DEDUP=0 (แบบ g3-g5): ไม่ตัดคำอธิบายรัฐ/เอกชนของ LLM", len(U.g1_polish(["ถ้าเป็นโรงพยาบาลรัฐจะถูก แต่เอกชนแพงกว่าครับ", U.COST_LINE])) == 2)
os.environ.pop("G3_COST_DEDUP")
check("g6 ค่าเริ่มต้น -> ตัดคำอธิบายรัฐ/เอกชนของ LLM ที่ซ้ำ + ประโยคนำ",
      U.g1_polish(["ถ้าเป็นโรงพยาบาลรัฐจะถูก แต่เอกชนแพงกว่าครับ", U.COST_LINE]) == [U.G6_COST_LEAD, U.COST_LINE])
os.environ["G3_COST_DEDUP"] = "1"
os.environ.pop("G3_COST_DEDUP")
K = U.g3_keep_question
HU = [{"sender": "user", "content": "ทำงานมา 3 ปี หมดไฟมาก"}]
check("ระบายแล้วไม่เหลือคำถาม -> ต่อคำถามเปิด", K(["คงเหนื่อยสะสมมานานนะครับ"], HU, "vent") == ["คงเหนื่อยสะสมมานานนะครับ", U.OPEN_Q])
check("มีคำถามแบบ 'หรือ...ครับ' แล้ว -> ไม่ต่อ", K(["x", "เพิ่งเกิดครั้งแรกหรือเจอบ่อยแล้วครับ"], HU, "vent") == ["x", "เพิ่งเกิดครั้งแรกหรือเจอบ่อยแล้วครับ"])
check("ผู้ใช้ขอแค่ระบาย -> ไม่ถาม", K(["x"], [{"sender": "user", "content": "ไม่ต้องแนะนำ แค่อยากระบาย"}], "vent") == ["x"])
check("ไม่ใช่ตอนระบาย -> ไม่ถาม", K(["x"], HU, "advice") == ["x"])
check("บอทเพิ่งถามประโยคนี้ -> ไม่ถามซ้ำ", K(["x"], HU + [{"sender": "ai", "content": U.OPEN_Q}], "vent") == ["x"])
check("มีคำถาม 'เมื่อไหร่/ใคร' แล้ว -> ไม่ต่อ", K(["x", "เป็นแบบนี้มาตั้งแต่เมื่อไหร่ครับ"], HU, "vent") == ["x", "เป็นแบบนี้มาตั้งแต่เมื่อไหร่ครับ"]
      and K(["x", "คนที่ล้อคุณเป็นใครครับ"], HU, "vent") == ["x", "คนที่ล้อคุณเป็นใครครับ"])
check("มีคำถาม 'มาจากใครเป็นหลัก/กว่ากัน' แล้ว -> ไม่ต่อ", K(["x", "ความคาดหวังนี้มาจากใครเป็นหลักครับ"], HU, "vent")[-1] != U.OPEN_Q
      and K(["x", "เรื่องไหนหนักใจกว่ากันครับ"], HU, "vent")[-1] != U.OPEN_Q)
_long = HU + [{"sender": "ai", "content": U.OPEN_Q}] + [{"sender": "ai", "content": f"x{i}"} for i in range(10)]
check("คำถามเปิดเคยใช้แล้วในบทสนทนา (แม้นานแล้ว) -> ไม่ใช้ซ้ำ", K(["x"], _long, "vent") == ["x"])
_h = [{"sender": "user", "content": "เขาบอกว่าเราเรื่องมาก"}, {"sender": "ai", "content": "เขาบอกว่าคุณเรื่องมาก ทำให้คุณเสียใจนะครับ"},
      {"sender": "user", "content": "จำได้ไหมว่าเขาบอกว่าอะไร"}]
_o, _w = U.validate({"reply": ["จำได้ครับ คุณเล่าว่าเขาบอกว่าคุณเรื่องมาก", "ตอนนี้ยังคิดถึงคำนั้นอยู่ไหมครับ"], "want": "ask", "new": [],
                     "fix": [], "main": 0, "topic": "relationship"}, _h, {})
check("ผู้ใช้ขอให้ทวน -> พูดซ้ำสิ่งที่เคยพูดได้", bool(_o) and "เรื่องมาก" in _o["parts"][0], (_o, _w))
check("เบอร์ที่บอทเคยให้ในบทสนทนา (1441) ถามต่อได้", U._bubble_problem("ตอนนี้ได้แจ้งธนาคารหรือ 1441 แล้วหรือยังครับ", "โดนหลอก", "",
                                                                    "โดนหลอก โทรสายด่วน 1441 ครับ") == "")
check("เบอร์ที่ไม่เคยมีใครพูด ยังถูกตัด", U._bubble_problem("ลองโทรไปปรึกษาที่เบอร์ 1234 ได้เลยนะครับ จะได้มีคนช่วยดูแลเรื่องนี้",
                                                       "เครียดเรื่องเงินมาก", "", "เครียดเรื่องเงินมาก").startswith("มีเบอร์ที่ไม่ได้อนุญาต"))
_hr = [{"sender": "user", "content": "ครูอีกคนเอาผลงานเราไปอ้าง"}, {"sender": "ai", "content": "ครูอีกคนเอาผลงานคุณไปอ้าง แถมหัวหน้าหมวดยังเชื่อเขา"}]
_dr = U._drop_repeats(["ครูอีกคนเอาผลงานคุณไปอ้าง ทำให้คุณรู้สึกเหนื่อยใจและหมดแรงไปทั้งวันจนไม่อยากไปทำงานเลยนะครับ", "เคยเล่าให้ใครฟังไหมครับ"],
                      _hr + [{"sender": "user", "content": "เหนื่อยใจมาก"}])
check("ตัดส่วนซ้ำแล้วเหลือ 'ทำให้คุณรู้สึก...' -> ซ่อมเป็นประโยค ไม่ทิ้ง", _dr[0].startswith("เรื่องนี้คงทำให้คุณรู้สึกเหนื่อยใจ") and len(_dr) == 2, _dr)
_dr = U._drop_repeats(["ครูอีกคนเอาผลงานคุณไปอ้าง แถมหัวหน้าหมวดยังเชื่อเขา ทำให้คุณรู้สึกเหนื่อยใจมากๆ เลยนะครับ", "ลองคุยกับหัวหน้าตรงๆ ดูไหมครับ"],
                      _hr + [{"sender": "user", "content": "มีวิธีไหม"}])
check("ผู้ใช้ถาม/ขอวิธี -> ไม่ซ่อม (ทิ้งเหมือนเดิม)", len(_dr) == 1, _dr)
check("มีเบอร์สายด่วน (คำตอบวิกฤต) -> ไม่ต่อคำถามทั่วไป",
      K(["x", "ถ้า 1323 สายไม่ว่าง ลองโทรซ้ำ หรือโทร 1669 ทันที ผมอยู่ตรงนี้นะครับ"], HU, "vent")[-1] != U.OPEN_Q)

_o, _w = U.validate({"reply": [{"text": "ฟังแล้วคงเหนื่อยมากเลยนะครับ"}, "เล่าให้ผมฟังได้นะครับ"], "want": "vent", "new": [], "fix": [],
                     "main": 0, "topic": "other"}, [{"sender": "user", "content": "เหนื่อยมาก"}], {})
check("กล่องแบบ {'text': ...} -> ใช้ข้อความข้างใน", bool(_o) and _o["parts"][0] == "ฟังแล้วคงเหนื่อยมากเลยนะครับ", (_o, _w))

# g3 สรุปผล 9Q ด้วย Gemini ลงท้าย "ครับ" (เดิมได้ "นะคะ")
import backend.ai as AI2  # noqa: E402
_fake9q = ('{"risk_label": "at_risk", "risk_probability": 0.4, "summary_text": "คะแนนของคุณอยู่ระดับปานกลางนะคะ", '
           '"recommendation_text": ["พักผ่อนให้พอค่ะ"]}')
with mock.patch.object(AI2, "_api_key", return_value="x"), mock.patch.object(AI2, "_call_gemini", return_value=_fake9q):
    _r = AI2.analyze_assessment([{"question_no": 1, "question_text_th": "q", "option_value": 1}], 9, "moderate", False)
check("9Q: นะคะ/ค่ะ -> ครับ แต่ 'คะแนน' ไม่เปลี่ยน", _r["summary_text"] == "คะแนนของคุณอยู่ระดับปานกลางนะครับ"
      and "ครับ" in _r["recommendation_text"] and "ค่ะ" not in _r["recommendation_text"], _r)

print(f"\nไม่ผ่าน {fails} ข้อ")
sys.exit(1 if fails else 0)
