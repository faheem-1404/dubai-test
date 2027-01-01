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
    is_write_or_post = request.method in ("POST", "PUT", "PATCH", "DELETE")
    if is_blob_enabled() and request.url.path.startswith("/api/"):
        # Always check remote Blob marker before any POST/PUT/PATCH/DELETE to prevent stale-container 404s or lost writes
        pull_if_newer(DATA_DIR, force_check=is_write_or_post)
    response = await call_next(request)
    # If a warm container missed a brand-new project on GET due to cache interval, force-pull and retry once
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
        and is_write_or_post
        and 200 <= response.status_code < 400
    ):
        push_snapshot(DATA_DIR)
    return response
