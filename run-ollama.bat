@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ---- Jaidee + Ollama (gemma2) on this PC, v48 ----
rem Open the Ollama app first. Model needed: gemma2 (ollama pull gemma2)
set PYTHONUTF8=1
set LLM_PROVIDER=ollama
set OLLAMA_URL=http://localhost:11434
set OLLAMA_MODEL=gemma2:latest
rem v48: one Ollama call per message (separate the issues + write the reply), remembers issues across messages. CHAT_MODE=v46 = old behaviour
set CHAT_MODE=v48
rem 2048 fits gemma2 fully in an 8 GB GPU (4096 spills to the CPU and is 30-50%% slower)
set OLLAMA_NUM_CTX=2048
set OLLAMA_KEEP_ALIVE=6h
set OLLAMA_TIMEOUT=30
set EMBED_PROVIDER=none
python app.py
pause
