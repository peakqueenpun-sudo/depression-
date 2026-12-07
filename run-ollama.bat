@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ---- Jaidee + Ollama (gemma4:e4b) on this PC, v101 ----
rem Open the Ollama app first. Model needed: ollama pull gemma4:e4b  (old model: set OLLAMA_MODEL=gemma2:latest)
set PYTHONUTF8=1
set LLM_PROVIDER=ollama
set OLLAMA_URL=http://localhost:11434
set OLLAMA_MODEL=gemma4:e4b
rem v49: one Ollama call per message. The model sends only NEW issues and fixes; the server keeps the list. CHAT_MODE=v46 = old behaviour
set CHAT_MODE=v49
rem 2048 fits gemma4:e4b (and gemma2) fully in an 8 GB GPU
set OLLAMA_NUM_CTX=2048
set OLLAMA_KEEP_ALIVE=6h
set OLLAMA_TIMEOUT=30
set EMBED_PROVIDER=none
python app.py
pause
