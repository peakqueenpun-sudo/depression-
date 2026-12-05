#!/usr/bin/env python3
"""ด่านรหัสลับหน้า Ollama — ใช้กับแบบที่ 2 (เว็บอยู่บน Render แต่ให้ Ollama บนคอมเราช่วยตอบ)

Ollama ไม่มีระบบรหัสผ่าน ถ้าเปิดออกอินเทอร์เน็ตตรงๆ ใครรู้ลิงก์ก็ใช้การ์ดจอเราได้
สคริปต์นี้จึงรับคำขอที่พอร์ต 11435 ตรวจรหัสลับในหัวข้อ X-Jaidee-Key ก่อน
ถ้าถูกต้องค่อยส่งต่อให้ Ollama ที่ localhost:11434 (เปิดให้แค่ /api/chat /api/embed /api/tags)

วิธีใช้: ดับเบิลคลิก run-ollama-gate.bat (ตั้ง JAIDEE_OLLAMA_KEY ในไฟล์นั้นให้ตรงกับ OLLAMA_KEY บน Render)
ใช้แต่ Python standard library ไม่ต้อง pip install
"""
import hmac
import os
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("JAIDEE_OLLAMA_KEY", "").strip()
OLLAMA = os.environ.get("OLLAMA_LOCAL_URL", "http://127.0.0.1:11434").rstrip("/")
PORT = int(os.environ.get("GATE_PORT", "11435"))
MODELS = {m.strip() for m in os.environ.get("GATE_MODELS", "").split(",") if m.strip()}  # ว่าง = ทุกโมเดล
ALLOWED = {("POST", "/api/chat"), ("POST", "/api/embed"), ("GET", "/api/tags")}
MAX_BODY = 512 * 1024          # คำขอใหญ่เกินนี้ปฏิเสธ
RATE = int(os.environ.get("GATE_RATE_PER_MIN", "60"))  # จำกัดจำนวนคำขอต่อนาที กันโดนยิงรัว
_recent: deque = deque()


class Gate(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _reply(self, code: int, body: bytes = b"", ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, method: str):
        path = self.path.split("?", 1)[0]
        got = self.headers.get("x-jaidee-key", "")
        if not hmac.compare_digest(got.encode(), KEY.encode()):
            print(f"[{time.strftime('%H:%M:%S')}] ❌ ปฏิเสธ (รหัสผิด) {method} {path}")
            return self._reply(401, b'{"error":"unauthorized"}')
        if (method, path) not in ALLOWED:
            return self._reply(404, b'{"error":"not allowed"}')
        now = time.time()
        while _recent and now - _recent[0] > 60:
            _recent.popleft()
        if len(_recent) >= RATE:
            return self._reply(429, b'{"error":"too many requests"}')
        _recent.append(now)

        data = None
        if method == "POST":
            n = int(self.headers.get("content-length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self._reply(413, b'{"error":"bad size"}')
            data = self.rfile.read(n)
            if MODELS:
                import json
                try:
                    model = json.loads(data).get("model", "")
                except ValueError:
                    return self._reply(400, b'{"error":"bad json"}')
                if model not in MODELS:
                    return self._reply(403, b'{"error":"model not allowed"}')
        req = urllib.request.Request(OLLAMA + path, data=data, method=method,
                                     headers={"content-type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                body = r.read()
                code = r.status
        except urllib.error.HTTPError as err:
            body, code = err.read(), err.code
        except Exception as err:
            print(f"[{time.strftime('%H:%M:%S')}] ⚠️ ติดต่อ Ollama ไม่ได้: {err}")
            return self._reply(502, b'{"error":"ollama unreachable"}')
        print(f"[{time.strftime('%H:%M:%S')}] ✅ {method} {path} -> {code} ({time.time() - t0:.1f}s)")
        self._reply(code, body)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


if __name__ == "__main__":
    if len(KEY) < 16:
        sys.exit("ตั้ง JAIDEE_OLLAMA_KEY ให้ยาวอย่างน้อย 16 ตัวอักษรก่อน (ใน run-ollama-gate.bat)")
    print(f"🔐 ด่านรหัสลับรันที่ http://localhost:{PORT} -> ส่งต่อให้ Ollama ที่ {OLLAMA}")
    print(f"   โมเดลที่อนุญาต: {', '.join(sorted(MODELS)) or 'ทุกโมเดล'} | จำกัด {RATE} ครั้ง/นาที")
    ThreadingHTTPServer(("127.0.0.1", PORT), Gate).serve_forever()
