@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
rem ==== Option 2: Render website + Ollama on this PC (v116) ====
rem Needs: Ollama app running, cloudflared installed (winget install --id Cloudflare.cloudflared)

rem Secret key: created once and saved in ollama_gate_key.txt (never upload this file)
if not exist ollama_gate_key.txt python -c "import secrets;open('ollama_gate_key.txt','w').write(secrets.token_urlsafe(24))"
set /p JAIDEE_OLLAMA_KEY=<ollama_gate_key.txt
rem First model = loaded into the GPU at start. gemma2 stays allowed so Render can switch back by changing OLLAMA_MODEL only.
set GATE_MODELS=gemma4:e4b,gemma2:latest
rem Speed: 2048 fits gemma4:e4b fully in an 8 GB GPU. Every request uses the same size so Ollama never reloads the model.
set GATE_NUM_CTX=2048
rem Keep the model in the GPU for 6 hours after the last message (first message is not slow)
set GATE_KEEP_ALIVE=6h

echo.
echo ============================================================
echo  Put these in Render - Environment:
echo    LLM_PROVIDER   = ollama
echo    OLLAMA_MODEL   = gemma4:e4b   (run once: ollama pull gemma4:e4b)
echo    OLLAMA_KEY     = %JAIDEE_OLLAMA_KEY%
echo    OLLAMA_URL     = the https://....trycloudflare.com link below
echo    OLLAMA_NUM_CTX = 2048
echo    EMBED_PROVIDER = none
echo  (v116: no CHAT_MODE needed. To go back to gemma2 set OLLAMA_MODEL = gemma2:latest)
echo  Close games / apps that use the GPU for the fastest replies.
echo ============================================================
echo.

start "Jaidee Ollama gate" cmd /k python ollama_gate.py
timeout /t 2 >nul
cloudflared tunnel --url http://localhost:11435
pause
