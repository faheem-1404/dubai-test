"""Vercel serverless FastAPI entrypoint for Plotline with Vercel Blob persistence."""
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

from fastapi import Request
from backend.app import create_app, initialize
from backend.blob_sync import get_sync_status, is_blob_enabled, pull_if_newer, push_snapshot

DATA_DIR = Path(os.environ["PLOTLINE_DATA"])

# Hydrate latest snapshot from Vercel Blob on cold start (when BLOB_READ_WRITE_TOKEN is configured)
if is_blob_enabled():
    pull_if_newer(DATA_DIR, force=True)

initialize(DATA_DIR)
app = create_app(data_dir=DATA_DIR)


@app.get("/api/v2/system/storage")
def storage_status():
    return get_sync_status()


@app.middleware("http")
async def vercel_blob_persistence(request: Request, call_next):
    if is_blob_enabled() and request.url.path.startswith("/api/"):
        pull_if_newer(DATA_DIR)
    response = await call_next(request)
    # If a warm container missed a brand-new project due to cache interval, force-pull and retry once
    if (
        is_blob_enabled()
        and request.method == "GET"
        and response.status_code == 404
        and request.url.path.startswith("/api/v2/projects/")
    ):
        res = pull_if_newer(DATA_DIR, force=True)
        if res.get("synced"):
            response = await call_next(request)
    if (
        is_blob_enabled()
        and request.url.path.startswith("/api/")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and 200 <= response.status_code < 400
    ):
        push_snapshot(DATA_DIR)
    return response
