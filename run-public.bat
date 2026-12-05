@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ==== Option 1: run everything on this PC, share with a public https link ====
rem Needs: Ollama app running, cloudflared installed (winget install --id Cloudflare.cloudflared)

start "Jaidee server" cmd /k run-ollama.bat
timeout /t 5 >nul
echo.
echo  Wait for a line like  https://xxxx-xxxx.trycloudflare.com  below - that is the public link.
echo  Keep this window and the "Jaidee server" window open. Close them to stop sharing.
echo.
cloudflared tunnel --url http://localhost:4000
pause
