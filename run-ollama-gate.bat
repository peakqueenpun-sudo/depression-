@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
rem ==== Option 2: Render website + Ollama on this PC (v48) ====
rem Needs: Ollama app running, cloudflared installed (winget install --id Cloudflare.cloudflared)

rem Secret key: created once and saved in ollama_gate_key.txt (never upload this file)
if not exist ollama_gate_key.txt python -c "import secrets;open('ollama_gate_key.txt','w').write(secrets.token_urlsafe(24))"
set /p JAIDEE_OLLAMA_KEY=<ollama_gate_key.txt
set GATE_MODELS=gemma2:latest
rem Speed: 2048 fits gemma2 fully in an 8 GB GPU. Every request uses the same size so Ollama never reloads the model.
set GATE_NUM_CTX=2048
rem Keep the model in the GPU for 6 hours after the last message (first message is not slow)
set GATE_KEEP_ALIVE=6h

echo.
echo ============================================================
echo  Put these in Render - Environment:
echo    LLM_PROVIDER   = ollama
echo    OLLAMA_MODEL   = gemma2:latest
echo    OLLAMA_KEY     = %JAIDEE_OLLAMA_KEY%
echo    OLLAMA_URL     = the https://....trycloudflare.com link below
echo    OLLAMA_NUM_CTX = 2048
echo    EMBED_PROVIDER = none
echo  (v48: CHAT_MODE=v48 is the default with Ollama. CHAT_MODE=v46 = old behaviour)
echo  Close games / apps that use the GPU for the fastest replies.
echo ============================================================
echo.

start "Jaidee Ollama gate" cmd /k python ollama_gate.py
timeout /t 2 >nul
cloudflared tunnel --url http://localhost:11435
pause
