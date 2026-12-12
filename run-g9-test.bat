@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ---- g9 test on this PC: Gemini chat + Gemini embedding RAG + debug line under each reply ----
set PYTHONUTF8=1
set PORT=4090
set LLM_PROVIDER=gemini
if "%GEMINI_KEYS_FILE%"=="" if exist "%~dp0..\gemini_keys.txt" set GEMINI_KEYS_FILE=%~dp0..\gemini_keys.txt
if "%GEMINI_KEYS_FILE%"=="" set "GEMINI_KEYS_FILE=D:\โครงงาน com\gemini_keys.txt"
set GEMINI_MODEL=gemini-3.5-flash-lite
set LLM_FALLBACK=none
set EMBED_PROVIDER=gemini
set GEMINI_EMBED_MODEL=gemini-embedding-2
set G9_DEBUG=1
python app.py
