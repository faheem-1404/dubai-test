@echo off
setlocal
cd /d "%~dp0" || exit /b 1
echo Testing Ask Plotline with generated drawings and up to four Groq requests.
".venv\Scripts\python.exe" scripts\check_groq_review.py --authorize-live
pause
