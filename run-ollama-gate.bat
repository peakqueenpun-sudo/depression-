@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
rem ==== Option 2: Render website + Ollama on this PC ====
rem Needs: Ollama app running, cloudflared installed (winget install --id Cloudflare.cloudflared)

rem Secret key: created once and saved in ollama_gate_key.txt (never upload this file)
if not exist ollama_gate_key.txt python -c "import secrets;open('ollama_gate_key.txt','w').write(secrets.token_urlsafe(24))"
set /p JAIDEE_OLLAMA_KEY=<ollama_gate_key.txt
set GATE_MODELS=gemma2:latest

echo.
echo ============================================================
echo  Put these in Render - Environment:
echo    LLM_PROVIDER = ollama
echo    OLLAMA_MODEL = gemma2:latest
echo    OLLAMA_KEY   = %JAIDEE_OLLAMA_KEY%
echo    OLLAMA_URL   = the https://....trycloudflare.com link below
echo ============================================================
echo.

start "Jaidee Ollama gate" cmd /k python ollama_gate.py
timeout /t 2 >nul
cloudflared tunnel --url http://localhost:11435
pause
