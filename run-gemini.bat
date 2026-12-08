@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ---- Jaidee + Gemini (g1, separate version) on this PC ----
rem Keys: one per line in ..\gemini_keys.txt (outside this folder, never upload it)
rem Free quota is per Google Cloud PROJECT: keys from the same project share one quota.
set PYTHONUTF8=1
set LLM_PROVIDER=gemini
set GEMINI_KEYS_FILE=%~dp0..\gemini_keys.txt
set GEMINI_MODEL=gemini-3.5-flash-lite
rem When every key is out of quota or Google is busy (HTTP 503): use Ollama on this PC, then the rule-based replies
set LLM_FALLBACK=ollama
set OLLAMA_URL=http://localhost:11434
set OLLAMA_MODEL=gemma4:e4b
set OLLAMA_NUM_CTX=2048
set EMBED_PROVIDER=none
python app.py
pause
