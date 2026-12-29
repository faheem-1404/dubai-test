@echo off
setlocal
cd /d "%~dp0" || exit /b 1
".venv\Scripts\python.exe" scripts\check_ai.py groq
if errorlevel 1 (
 echo No verified Groq response. Check the error above.
) else (
 echo Verified Groq. Use Open Plotline AI.cmd and select Groq under Ask Plotline.
)
pause
