@echo off
setlocal
if /i "%PLOTLINE_NVIDIA_MODEL%"=="meta/llama-3.3-70b-instruct" set "PLOTLINE_NVIDIA_MODEL=nvidia/nemotron-3-ultra-550b-a55b"
title Plotline - keep this window open
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Plotline needs its Python environment. See README.md.
 goto failed
)
set "PLOTLINE_IGNORE_DOTENV=1"
set "PLOTLINE_TEST_FIXTURES=0"
set "PLOTLINE_ENABLE_MODEL_ASSIST=0"
set "PLOTLINE_AI_PROVIDER=deterministic_fallback"
set "PLOTLINE_ALLOWED_PROVIDERS=deterministic_fallback"
if /i "%~1"=="--ai" (
 set "PLOTLINE_IGNORE_DOTENV=0"
 set "PLOTLINE_ENABLE_MODEL_ASSIST=1"
 set "PLOTLINE_ALLOWED_PROVIDERS=deterministic_fallback,groq,gemini"
 set "PLOTLINE_ALLOW_PROVIDER_FALLBACK=0"
)
if /i "%~1"=="--nvidia" (
 set "PLOTLINE_IGNORE_DOTENV=0"
 if exist "backend\data\nvidia-verified.txt" set /p "PLOTLINE_NVIDIA_MODEL="<"backend\data\nvidia-verified.txt"
 set "PLOTLINE_ENABLE_MODEL_ASSIST=1"
 set "PLOTLINE_ALLOWED_PROVIDERS=deterministic_fallback,nvidia"
 set "PLOTLINE_ALLOW_PROVIDER_FALLBACK=0"
)
set "open=--open-browser"
if /i "%~1"=="--no-browser" set "open="
echo Starting Plotline. Keep this window open while using the website.
".venv\Scripts\python.exe" -u scripts\serve_plotline.py --ensure-build --port 8010 %open%
if errorlevel 1 goto failed
exit /b 0
:failed
echo Plotline stopped. Please copy the error above.
pause
exit /b 1
