param([ValidateRange(1024,65535)][int]$Port = 8001, [switch]$SkipBuild, [switch]$NoBrowser, [switch]$LocalOllama)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Virtual environment missing. Run python -m venv .venv and install requirements.txt.' }
Push-Location -LiteralPath $root
try {
    & $python -c "import fastapi, uvicorn, shapely, networkx, fitz, httpx"
    if ($LASTEXITCODE -ne 0) { throw 'Backend dependencies missing. Install requirements.txt.' }
    if (-not $SkipBuild -or -not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    }
    $env:PLOTLINE_IGNORE_DOTENV = '1'
    $env:PLOTLINE_AI_PROVIDER = 'deterministic_fallback'
    $env:PLOTLINE_ENABLE_MODEL_ASSIST = '0'
    $env:PLOTLINE_TEST_FIXTURES = '0'
    $env:PLOTLINE_ALLOWED_PROVIDERS = 'deterministic_fallback'
    if ($LocalOllama) {
        $env:PLOTLINE_ENABLE_MODEL_ASSIST = '1'
        $env:PLOTLINE_ALLOWED_PROVIDERS = 'deterministic_fallback,ollama'
        $env:PLOTLINE_ALLOW_PROVIDER_FALLBACK = '0'
        $env:PLOTLINE_BASE_URL = 'http://127.0.0.1:11434'
    }
    $launchArgs = @('-u', 'scripts/serve_plotline.py', '--port', "$Port")
    if (-not $NoBrowser) { $launchArgs += '--open-browser' }
    & $python @launchArgs
    if ($LASTEXITCODE -ne 0) { throw "Plotline stopped with exit code $LASTEXITCODE. See the output above." }
} finally { Pop-Location }