@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ---- Jaidee + Ollama (gemma2) ----
rem Open the Ollama app first. Model needed: gemma2 (ollama pull gemma2)
set PYTHONUTF8=1
set LLM_PROVIDER=ollama
set OLLAMA_URL=http://localhost:11434
set OLLAMA_MODEL=gemma2:latest
set OLLAMA_TIMEOUT=30
set EMBED_PROVIDER=none
python app.py
pause
