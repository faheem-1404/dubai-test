"""Vercel serverless FastAPI entrypoint for Plotline."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Vercel's deployment filesystem is read-only outside /tmp.
os.environ.setdefault("PLOTLINE_DATA", "/tmp/plotline_data")
os.environ.setdefault("PLOTLINE_IGNORE_DOTENV", "1")
os.environ.setdefault("PLOTLINE_TEST_FIXTURES", "0")
os.environ.setdefault("PLOTLINE_ENABLE_MODEL_ASSIST", "1")
os.environ.setdefault("PLOTLINE_ALLOWED_PROVIDERS", "deterministic_fallback,deepseek,groq,gemini")

from backend.app import create_app, initialize

initialize(Path(os.environ["PLOTLINE_DATA"]))
app = create_app(data_dir=Path(os.environ["PLOTLINE_DATA"]))
