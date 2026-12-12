"""g9 ทดสอบชั้นเวกเตอร์ Gemini แบบไม่ต่อเน็ต (จำลอง API)
python -m backend.test_g9"""
import os
import threading
import time
import urllib.error

from . import embedder, rag_v39

ok = True


def check(name, cond):
    global ok
    ok = ok and bool(cond)
    print(("  ✓ " if cond else "  ✗ ") + name)


calls = []


def fake_post(url, payload, timeout, headers=None):
    key = (headers or {}).get("x-goog-api-key")
    calls.append((url, key, len(payload["requests"]), payload["requests"][0].get("outputDimensionality")))
    if key == "dead":
        raise urllib.error.HTTPError(url, 403, "forbidden", {}, None)
    if key == "busy":
        raise urllib.error.HTTPError(url, 429, "quota", {}, None)
    time.sleep(0.05)
    return {"embeddings": [{"values": [1.0, 0.0, 0.0]} for _ in payload["requests"]]}


embedder._post = fake_post
os.environ["EMBED_PROVIDER"] = "gemini"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GEMINI_KEYS_FILE", None)

print("1) สลับคีย์เมื่อโดน 403/429 และไม่ใส่คีย์ใน URL")
os.environ["GEMINI_API_KEYS"] = "dead,busy,good"
embedder._bad_keys.clear()
v = embedder.embed(["นอนไม่หลับ"], "gemini")
check("ได้เวกเตอร์จากคีย์ที่ 3", len(v) == 1 and abs(sum(x * x for x in v[0]) - 1) < 1e-6)
check("ลองครบ 3 คีย์", [c[1] for c in calls] == ["dead", "busy", "good"])
check("คีย์ไม่อยู่ใน URL", all("key=" not in c[0] and "good" not in c[0] for c in calls))
check("ค่าเริ่มต้น 768 มิติ", calls[-1][3] == 768)
calls.clear()
embedder.embed(["อีกข้อความ"], "gemini")
check("รอบถัดไปข้ามคีย์ที่เพิ่งโดนไปเลย", [c[1] for c in calls] == ["good"])

print("2) ข้อความเดียวกันเรียก API ครั้งเดียว (cache + prefetch)")
calls.clear()
rag_v39._qcache.clear()
mid = embedder.model_id("gemini")
rag_v39._emb[mid] = ({"dim": 3, "scales": [1.0]}, None)  # ให้ prefetch เห็นว่ามีตาราง
rag_v39.prefetch("เครียดเรื่องสอบมาก")
outs = []
ths = [threading.Thread(target=lambda: outs.append(rag_v39.query_vec("เครียดเรื่องสอบมาก", "gemini"))) for _ in range(4)]
[t.start() for t in ths]
[t.join() for t in ths]
check(f"prefetch + 4 จุดค้นพร้อมกัน = เรียก API 1 ครั้ง (ได้ {len(calls)})", len(calls) == 1)
check("ทุกจุดได้เวกเตอร์", len(outs) == 4 and all(o for o in outs))

print("3) API ล่ม -> คืน None (ใช้ TF-IDF ต่อได้)")
os.environ["GEMINI_API_KEYS"] = "dead"
embedder._bad_keys.clear()
rag_v39._qcache.clear()
check("query_vec คืน None", rag_v39.query_vec("ข้อความใหม่", "gemini") is None)
del rag_v39._emb[mid]

print("4) ปรับสเกล cosine ต่อโมเดล")
os.environ["RAG_EMB_FLOOR"] = "0.6"
os.environ["RAG_EMB_CEIL"] = "0.9"
check("ตั้งเองผ่าน env ได้", rag_v39.emb_scale("gemini") == (0.6, 0.9))
os.environ.pop("RAG_EMB_FLOOR")
os.environ.pop("RAG_EMB_CEIL")
f, c = rag_v39.emb_scale("ollama")
check("ollama ยังใช้ค่าเดิม (0.35, 1.0)", (f, c) == (0.35, 1.0))
check("gemini ใช้ค่าที่วัดแล้ว (0.437, 1.083)", rag_v39.emb_scale("gemini") == (0.437, 1.083))

print("5) ปิด EMBED_PROVIDER -> ไม่เรียกอะไรเลย")
os.environ["EMBED_PROVIDER"] = "none"
calls.clear()
rag_v39.prefetch("ทดสอบ")
check("ไม่มีการเรียก API", not calls)


print("6) จำกัดความถี่แชท (chat_limit)")
from . import chat_limit as CL  # noqa: E402
CL.reset()
for k in ("CHAT_SOFT_PER_MIN", "CHAT_SOFT_PER_DAY", "CHAT_HARD_PER_MIN"):
    os.environ.pop(k, None)
t0 = 1_000_000.0
got = [CL.check("u1", t0 + i) for i in range(22)]
check("8 ข้อความแรกใน 1 นาที = ok", got[:8] == ["ok"] * 8)
check("ข้อ 9-20 = soft (ตอบด้วยระบบกฎ)", got[8:20] == ["soft"] * 12)
check("ข้อ 21 ขึ้นไป = hard (ให้รอ)", got[20:] == ["hard"] * 2)
check("ผู้ใช้อื่นไม่โดนด้วย", CL.check("u2", t0 + 5) == "ok")
check("ผ่านไป 1 นาที กลับมา ok", CL.check("u1", t0 + 200) == "ok")
os.environ["CHAT_SOFT_PER_DAY"] = "3"
CL.reset()
got = [CL.check("u3", t0 + i * 120) for i in range(4)]
check("เกินโควตาต่อวัน = soft", got == ["ok", "ok", "ok", "soft"])
os.environ.pop("CHAT_SOFT_PER_DAY")

print("7) ผ่านเซิร์ฟเวอร์จริง: soft -> ไม่เรียก Gemini, hard -> 429, วิกฤตไม่ถูกจำกัด")
import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402
for k in ("GEMINI_API_KEYS", "GEMINI_API_KEY", "CHAT_MODE", "G5_MERGED_CRISIS"):
    os.environ.pop(k, None)
kf = Path(tempfile.mkdtemp()) / "k.txt"
kf.write_text("AIzaFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE123\n")
os.environ.update(LLM_PROVIDER="gemini", GEMINI_KEYS_FILE=str(kf), DATA_STORE="off", GEMINI_CRISIS_CHECK="1",
                  EMBED_PROVIDER="none", CHAT_SOFT_PER_MIN="2", CHAT_HARD_PER_MIN="4")
from . import db, gemini_pool as GP, server as S, ai as A  # noqa: E402
gcalls = []


def fake_gen(url, key, payload, timeout):
    gcalls.append(1)
    txt = json.dumps({"new": [], "fix": [], "main": 0, "want": "vent", "topic": "none", "risk": "NONE",
                      "reply": ["ฟังดูเหนื่อยมากเลยนะครับ", "อยากเล่าเพิ่มไหมครับ"]})
    return {"candidates": [{"content": {"parts": [{"text": txt}]}, "finishReason": "STOP"}], "usageMetadata": {}}


GP._post = fake_gen
db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
db.init_db()
conn = db.get_conn()
uid = S.h_register(conn, None, {}, {"display_name": "t", "email": "t9@test.th", "password": "pass-1234", "consent": True})["user"]["user_id"]
cid = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]
CL.reset()


def send(text):
    gcalls.clear()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            r = S.h_send_message(conn, uid, {"id": cid}, {"content": text})
        return "ok", len(gcalls), r
    except S.ApiError as e:
        return e.status, len(gcalls), None


r1 = send("วันนี้เรียนหนักมาก")
r2 = send("การบ้านเยอะด้วย")
r3 = send("เพื่อนก็ไม่ค่อยคุย")
check(f"2 ข้อความแรกเรียก Gemini ({r1[1]}, {r2[1]})", r1[1] >= 1 and r2[1] >= 1)
check(f"ข้อที่ 3 (soft) ยังตอบ แต่ไม่เรียก Gemini ({r3[0]}, เรียก {r3[1]})", r3[0] == "ok" and r3[1] == 0 and r3[2])
check("flag ถูกคืนค่าหลังคำขอ", not getattr(A._rule_only, "on", False))
send("เหนื่อย")
r5 = send("เหนื่อยจัง")
check(f"ข้อที่ 5 (hard) ได้ 429 ({r5[0]})", r5[0] == 429)
rc = send("อยากตาย ไม่อยากอยู่แล้ว")
check(f"ข้อความวิกฤตไม่ถูกจำกัด แม้เกิน hard ({rc[0]})", rc[0] == "ok" and rc[2] and rc[2]["analytics"]["crisis_level"] != "NONE")  # g9.3 ครั้งแรกอาจถามก่อน (ไม่มีป้าย)
for k in ("CHAT_SOFT_PER_MIN", "CHAT_HARD_PER_MIN"):
    os.environ.pop(k, None)

print("8) ประวัติการคุย (หน้า ประวัติ -> คุยต่อ)")
CL.reset()
os.environ["CHAT_SOFT_PER_MIN"] = "0"
os.environ["CHAT_HARD_PER_MIN"] = "0"
empty = S.h_create_conversation(conn, uid, {}, {})["conversation_id"]
lst = S.h_list_conversations(conn, uid, {}, {})
ids = [c["conversation_id"] for c in lst]
check("บทสนทนาที่ยังไม่ได้พิมพ์ไม่ขึ้นในประวัติ", empty not in ids and cid in ids)
row = next(c for c in lst if c["conversation_id"] == cid)
check(f"มีข้อความแรก/ล่าสุด/จำนวน ({row['first_user_message'][:20]}, {row['user_count']})",
      row["first_user_message"].startswith("วันนี้เรียนหนักมาก") and row["user_count"] >= 4 and row["last_message"] and row["last_message_at"])
send("ขอเล่าต่อจากเมื่อกี้นะ")
row2 = next(c for c in S.h_list_conversations(conn, uid, {}, {}) if c["conversation_id"] == cid)
check("คุยต่อในบทสนทนาเดิมได้ (จำนวนข้อความเพิ่ม)", row2["user_count"] == row["user_count"] + 1)
uid2 = S.h_register(conn, None, {}, {"display_name": "u2", "email": "t9b@test.th", "password": "pass-1234", "consent": True})["user"]["user_id"]
check("ผู้ใช้อื่นไม่เห็นบทสนทนานี้", all(c["conversation_id"] != cid for c in S.h_list_conversations(conn, uid2, {}, {})))
try:
    S.h_list_messages(conn, uid2, {"id": cid}, {})
    check("ผู้ใช้อื่นเปิดข้อความไม่ได้", False)
except S.ApiError as e:
    check(f"ผู้ใช้อื่นเปิดข้อความไม่ได้ ({e.status})", e.status in (403, 404))
for k in ("CHAT_SOFT_PER_MIN", "CHAT_HARD_PER_MIN"):
    os.environ.pop(k, None)

print("ผ่านทั้งหมด" if ok else "มีข้อที่ไม่ผ่าน")
raise SystemExit(0 if ok else 1)
