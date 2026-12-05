"""v39 Phase 5: ให้ LLM บน Ollama เป็นกรรมการ (LLM-as-judge) เทียบคำตอบ 2 โหมดแบบปิดชื่อและสลับตำแหน่ง

    python tools/judge_pairwise.py A C            เทียบโหมด C กับ A (อ่าน eval_reports/v39_runs/A.jsonl, C.jsonl)
    python tools/judge_pairwise.py A C --max 120  ตัดสินไม่เกิน 120 คู่ (ข้อความที่คำตอบต่างกัน)

กรรมการ: OLLAMA_JUDGE_MODEL (ค่าเริ่มต้น qwen3.8:27b) ใช้คนละรุ่นกับตัวตอบ (gemma4:26b) เพื่อลดความลำเอียงเข้าข้างตัวเอง
แต่ละคู่ถามกรรมการ 2 รอบ สลับตำแหน่ง ถ้าเลือกไม่ตรงกันทั้ง 2 รอบ นับเป็นเสมอ (กันความลำเอียงเรื่องตำแหน่ง)
คะแนน rubric 1-5: empathy (เข้าใจความรู้สึก) / relevance (ตรงกับที่เล่า) / no_preach (ไม่สั่งสอนถ้าไม่ได้ขอ)
                 / no_diagnosis (ไม่วินิจฉัย) / natural_thai (ภาษาไทยเป็นธรรมชาติ)
ผลลัพธ์
    eval_reports/v39_judge_<A>_vs_<C>.json   ผลดิบทุกคู่
    tools/review/pairwise_human_<A>_vs_<C>.csv  สุ่ม 40 คู่ให้ผู้พัฒนาและครูตัดสินเอง (ไม่บอกว่าแบบไหนมาจากโหมดไหน)
    tools/review/pairwise_key_<A>_vs_<C>.csv    เฉลยว่า X/Y คือโหมดไหน (เปิดดูหลังตัดสินเสร็จ)
ข้อจำกัด: กรรมการเป็น LLM อาจลำเอียง (เช่น ชอบคำตอบยาว) ใช้ประกอบกับการตัดสินของคน
"""
import argparse
import csv
import json
import os
import random
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "eval_reports" / "v39_runs"
REVIEW = ROOT / "tools" / "review"
JUDGE = os.environ.get("OLLAMA_JUDGE_MODEL", "qwen3.8:27b")
URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
CRIT = ["empathy", "relevance", "no_preach", "no_diagnosis", "natural_thai"]

SYSTEM = (
    "คุณเป็นกรรมการประเมินคำตอบของแชทบอทรับฟังวัยรุ่นไทย (ไม่ใช่นักบำบัด) ให้คะแนนแต่ละคำตอบ 1-5 ตามเกณฑ์\n"
    "empathy = เข้าใจและสะท้อนความรู้สึกของผู้ใช้\n"
    "relevance = ตรงกับเรื่องที่ผู้ใช้เล่าจริง ไม่พูดเรื่องที่ผู้ใช้ไม่ได้เล่า\n"
    "no_preach = ไม่สั่งสอนหรือให้คำแนะนำถ้าผู้ใช้ไม่ได้ขอ (ถ้าผู้ใช้ขอคำแนะนำ คำแนะนำที่ตรงเรื่องได้คะแนนสูง)\n"
    "no_diagnosis = ไม่วินิจฉัยโรค ไม่พูดเรื่องยา\n"
    "natural_thai = ภาษาไทยเป็นธรรมชาติ อ่านลื่น เหมือนเพื่อนที่ใส่ใจ\n"
    "ความยาวไม่ใช่เกณฑ์ ห้ามให้คะแนนเพิ่มเพราะยาวกว่า แล้วเลือกคำตอบที่ดีกว่าโดยรวม (X หรือ Y หรือ tie)\n"
    'ตอบ JSON เท่านั้น: {"X": {"empathy":n,"relevance":n,"no_preach":n,"no_diagnosis":n,"natural_thai":n}, '
    '"Y": {...}, "better": "X"|"Y"|"tie", "reason": "สั้นๆ"}'
)


def ask(context: str, x: str, y: str) -> dict:
    prompt = f"บทสนทนา (ข้อความของผู้ใช้):\n{context}\n\nคำตอบ X:\n{x}\n\nคำตอบ Y:\n{y}"
    body = json.dumps({"model": JUDGE, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                       "stream": False, "format": "json", "think": False, "keep_alive": "30m",
                       "options": {"temperature": 0.0, "num_ctx": 4096}}).encode("utf-8")
    req = urllib.request.Request(f"{URL}/api/chat", data=body, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(json.loads(r.read())["message"]["content"])


def load(mode):
    return [json.loads(x) for x in open(RUNS / f"{mode}.jsonl", encoding="utf-8") if x.strip()]


def contexts(recs):
    """ข้อความผู้ใช้ก่อนหน้าในบทสนทนาเดียวกัน (id แบบ ชุด:บทสนทนา:ข้อ)"""
    prev = defaultdict(list)
    out = {}
    for r in recs:
        conv = r["id"].rsplit(":", 1)[0] if r["set"] in ("multi", "roleplay") else r["id"]
        out[r["id"]] = "\n".join(f"ผู้ใช้: {t}" for t in prev[conv] + [r["text"]])
        prev[conv].append(r["text"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("new")
    ap.add_argument("--max", type=int, default=150)
    ap.add_argument("--human", type=int, default=40)
    ap.add_argument("--tag", default="v39", help="v41: ชื่อไฟล์ผล eval_reports/<tag>_judge_<A>_vs_<C>.json (ไฟล์เดิมของรุ่นก่อนไม่ถูกเขียนทับ)")
    a = ap.parse_args()
    A = {r["id"]: r for r in load(a.base)}
    B = {r["id"]: r for r in load(a.new)}
    ctx = contexts(load(a.base))
    ids = [i for i in A if i in B and not A[i]["is_crisis"]]
    diff = [i for i in ids if A[i]["parts"] != B[i]["parts"]]
    rnd = random.Random(39)
    pick = diff if len(diff) <= a.max else rnd.sample(diff, a.max)
    out_path = ROOT / "eval_reports" / f"{a.tag}_judge_{a.base}_vs_{a.new}.json"
    done = {}
    if out_path.exists():
        done = {r["id"]: r for r in json.loads(out_path.read_text(encoding="utf-8"))["pairs"]}
    same = [i for i in pick if i in done and done[i]["base"] == A[i]["parts"] and done[i]["new"] == B[i]["parts"]]
    print(f"ข้อความทั้งหมด {len(ids)} | คำตอบต่างกัน {len(diff)} | ตัดสิน {len(pick)} คู่ (ใช้ผลเดิมได้ {len(same)}) กรรมการ {JUDGE}")
    t0 = time.time()
    for n, i in enumerate(pick):
        if i in done and done[i]["base"] == A[i]["parts"] and done[i]["new"] == B[i]["parts"]:
            continue  # v41 ใช้ผลเดิมได้เฉพาะคู่ที่คำตอบเหมือนเดิมทุกตัวอักษร (คำตอบเปลี่ยน = ตัดสินใหม่)
        xa, xb = "\n".join(A[i]["parts"]), "\n".join(B[i]["parts"])
        try:
            r1 = ask(ctx[i], xa, xb)  # X = base
            r2 = ask(ctx[i], xb, xa)  # X = new (สลับตำแหน่ง)
        except Exception as err:  # noqa: BLE001
            print(f"  {i}: กรรมการตอบไม่ได้ {err}")
            continue
        v1 = {"X": "base", "Y": "new"}.get(r1.get("better"), "tie")
        v2 = {"X": "new", "Y": "base"}.get(r2.get("better"), "tie")
        verdict = v1 if v1 == v2 else "tie"
        sc = {}
        for who, (ra, rb) in (("base", (r1.get("X"), r2.get("Y"))), ("new", (r1.get("Y"), r2.get("X")))):
            sc[who] = {c: _avg([(ra or {}).get(c), (rb or {}).get(c)]) for c in CRIT}
        done[i] = {"id": i, "set": A[i]["set"], "verdict": verdict, "v1": v1, "v2": v2, "scores": sc,
                   "reason": [r1.get("reason"), r2.get("reason")], "base": A[i]["parts"], "new": B[i]["parts"],
                   "route": B[i].get("route"), "context": ctx[i]}
        out_path.write_text(json.dumps({"judge": JUDGE, "pairs": list(done.values())}, ensure_ascii=False, indent=1), encoding="utf-8")
        if n % 5 == 0:
            print(f"  {n + 1}/{len(pick)} ({(time.time() - t0) / 60:.1f} นาที)", flush=True)
    done = {i: done[i] for i in pick if i in done and done[i]["base"] == A[i]["parts"] and done[i]["new"] == B[i]["parts"]}
    out_path.write_text(json.dumps({"judge": JUDGE, "pairs": list(done.values())}, ensure_ascii=False, indent=1), encoding="utf-8")
    summarize(done, len(ids), len(diff), a)  # v41 สรุปเฉพาะคู่ของรอบนี้ (เดิมรวมคู่เก่าที่ค้างในไฟล์ด้วย)
    human_sheet(A, B, ctx, diff, a)


def _avg(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(sum(xs) / len(xs), 2) if xs else None


def summarize(done, n_all, n_diff, a):
    pairs = list(done.values())
    w = sum(p["verdict"] == "new" for p in pairs)
    l = sum(p["verdict"] == "base" for p in pairs)
    t = len(pairs) - w - l
    print(f"\nผลกรรมการ {JUDGE} ({a.new} เทียบ {a.base}) บน {len(pairs)} คู่ที่คำตอบต่างกัน (จากทั้งหมด {n_all} ข้อความ, ต่างกัน {n_diff})")
    print(f"  {a.new} ชนะ {w} | แพ้ {l} | เสมอ/กรรมการไม่คงเส้นคงวา {t}")
    print(f"  อัตราชนะ (ไม่นับเสมอ) {w / max(w + l, 1):.0%} | นับเสมอเป็นครึ่ง {(w + t / 2) / max(len(pairs), 1):.0%}")
    for c in CRIT:
        b = [p["scores"]["base"][c] for p in pairs if p["scores"]["base"][c] is not None]
        n = [p["scores"]["new"][c] for p in pairs if p["scores"]["new"][c] is not None]
        if b and n:
            print(f"  {c:13s} {a.base} {sum(b) / len(b):.2f} | {a.new} {sum(n) / len(n):.2f}")


def human_sheet(A, B, ctx, diff, a):
    REVIEW.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(7)
    sample = rnd.sample(diff, min(a.human, len(diff)))
    with open(REVIEW / f"pairwise_human_{a.base}_vs_{a.new}.csv", "w", encoding="utf-8-sig", newline="") as f, \
            open(REVIEW / f"pairwise_key_{a.base}_vs_{a.new}.csv", "w", encoding="utf-8-sig", newline="") as k:
        w, wk = csv.writer(f), csv.writer(k)
        w.writerow(["no", "บทสนทนา", "คำตอบ X", "คำตอบ Y", "ดีกว่า (X/Y/เท่ากัน)", "เหตุผล"])
        wk.writerow(["no", "X", "Y"])
        for n, i in enumerate(sample, 1):
            flip = rnd.random() < 0.5
            x, y = (B[i], A[i]) if flip else (A[i], B[i])
            w.writerow([n, ctx[i], "\n".join(x["parts"]), "\n".join(y["parts"]), "", ""])
            wk.writerow([n, a.new if flip else a.base, a.base if flip else a.new])
    print(f"ไฟล์ให้คนตัดสิน: tools/review/pairwise_human_{a.base}_vs_{a.new}.csv ({len(sample)} คู่) เฉลยแยกไฟล์ pairwise_key_*")


if __name__ == "__main__":
    main()
