@echo off
setlocal
if /i "%PLOTLINE_NVIDIA_MODEL%"=="meta/llama-3.3-70b-instruct" set "PLOTLINE_NVIDIA_MODEL=nvidia/nemotron-3-ultra-550b-a55b"
cd /d "%~dp0" || exit /b 1
set "PLOTLINE_IGNORE_DOTENV=0"
set "PLOTLINE_ENABLE_MODEL_ASSIST=1"
set "PLOTLINE_AI_PROVIDER=nvidia"
set "PLOTLINE_ALLOWED_PROVIDERS=nvidia,deterministic_fallback"
echo Checking the NVIDIA catalog and up to two synthetic prompts. No project files will be sent.
".venv\Scripts\python.exe" scripts\check_nvidia.py
pause
