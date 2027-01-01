"""Stateless-to-persistent SQLite + PDF snapshot sync via Vercel Blob REST API.

Activates ONLY when BLOB_READ_WRITE_TOKEN is present in the environment.
Allows Plotline's local SQLite + PDF storage to persist cleanly across
multiple Vercel serverless containers with zero extra Python packages.
"""
from __future__ import annotations

import io
import os
import sqlite3
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx

BLOB_API_BASE = "https://blob.vercel-storage.com"
SNAPSHOT_PREFIX = "plotline-state/snap-"
API_VERSION = "7"

_sync_lock = threading.RLock()
_last_remote_marker: str | None = None
_last_check_ts: float = 0.0
_MIN_CHECK_INTERVAL_S = 0.25
_last_pull_status: dict[str, Any] = {"synced": False, "reason": "not_run"}
_last_push_status: dict[str, Any] = {"synced": False, "reason": "not_run"}


def get_sync_status() -> dict[str, Any]:
    return {
        "blob_enabled": is_blob_enabled(),
        "last_pull": _last_pull_status,
        "last_push": _last_push_status,
    }


def is_blob_enabled() -> bool:
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip())


def _token() -> str:
    return os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {
        "Authorization": f"Bearer {_token()}",
        "x-api-version": API_VERSION,
    }
    if extra:
        h.update(extra)
    return h


def _build_snapshot_bytes(data_dir: Path) -> bytes:
    """Create a consistent tar.gz containing plotline.sqlite3 and all uploaded PDFs."""
    buf = io.BytesIO()
    db_path = data_dir / "plotline.sqlite3"
    tmp_db = data_dir / "_snapshot_backup.sqlite3"

    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=5) as tar:
        if db_path.is_file():
            src = sqlite3.connect(db_path)
            dst = sqlite3.connect(tmp_db)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            tar.add(tmp_db, arcname="plotline.sqlite3")
            tmp_db.unlink(missing_ok=True)

        # Include uploaded & generated PDFs (root *.pdf and v2_pdfs/**/*.pdf)
        for pdf in sorted(data_dir.rglob("*.pdf")):
            if pdf.is_file():
                rel = pdf.relative_to(data_dir).as_posix()
                tar.add(pdf, arcname=rel)

    return buf.getvalue()


def _extract_snapshot_bytes(data_dir: Path, raw: bytes) -> None:
    """Atomically extract snapshot tar.gz into data_dir, replacing stale SQLite WAL/SHM."""
    data_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for member in tar.getmembers():
            # Strict path traversal guard
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                continue
            if not member.isfile():
                continue
            dest = (data_dir / rel).resolve()
            if data_dir.resolve() not in dest.parents and dest != data_dir.resolve():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is None:
                continue
            tmp_dest = dest.with_suffix(dest.suffix + ".sync_tmp")
            tmp_dest.write_bytes(extracted.read())
            tmp_dest.replace(dest)

    # Clear any stale SQLite WAL/SHM sidecars from an older snapshot
    for sidecar in ("plotline.sqlite3-wal", "plotline.sqlite3-shm"):
        (data_dir / sidecar).unlink(missing_ok=True)


def pull_if_newer(
    data_dir: Path,
    *,
    force: bool = False,
    force_check: bool = False,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Pull the latest snapshot from Vercel Blob if another container wrote a newer one."""
    global _last_remote_marker, _last_check_ts, _last_pull_status
    if not is_blob_enabled():
        _last_pull_status = {"synced": False, "reason": "disabled"}
        return _last_pull_status

    with _sync_lock:
        now = time.monotonic()
        if not force and not force_check and _last_remote_marker is not None and (now - _last_check_ts) < _MIN_CHECK_INTERVAL_S:
            return {"synced": False, "reason": "fresh_cache"}

        owns_client = client is None
        http = client or httpx.Client(timeout=15.0)
        try:
            resp = http.get(
                BLOB_API_BASE,
                params={"prefix": SNAPSHOT_PREFIX, "limit": "50"},
                headers=_headers({"cache-control": "no-cache"}),
            )
            _last_check_ts = time.monotonic()
            if resp.status_code != 200:
                _last_pull_status = {"synced": False, "reason": f"list_http_{resp.status_code}"}
                return _last_pull_status
            blobs = [b for b in (resp.json().get("blobs") or []) if str(b.get("pathname", "")).startswith(SNAPSHOT_PREFIX)]
            if not blobs:
                _last_pull_status = {"synced": False, "reason": "no_remote_snapshot"}
                return _last_pull_status
            blobs.sort(key=lambda b: str(b.get("pathname", "")), reverse=True)
            target = blobs[0]

            marker = str(target.get("pathname") or "")
            if not force and marker == _last_remote_marker and (data_dir / "plotline.sqlite3").is_file():
                _last_pull_status = {"synced": False, "reason": "up_to_date", "marker": marker}
                return _last_pull_status

            dl_url = target.get("downloadUrl") or target.get("url")
            if not dl_url:
                _last_pull_status = {"synced": False, "reason": "missing_url"}
                return _last_pull_status
            dl = http.get(dl_url, headers={"Authorization": f"Bearer {_token()}", "Cache-Control": "no-cache"})
            if dl.status_code != 200:
                _last_pull_status = {"synced": False, "reason": f"download_http_{dl.status_code}"}
                return _last_pull_status

            _extract_snapshot_bytes(data_dir, dl.content)
            _last_remote_marker = marker
            _last_pull_status = {"synced": True, "direction": "pull", "bytes": len(dl.content), "marker": marker}
            return _last_pull_status
        except Exception as exc:
            _last_pull_status = {"synced": False, "reason": f"error:{type(exc).__name__}"}
            return _last_pull_status
        finally:
            if owns_client:
                http.close()


def push_snapshot(data_dir: Path, *, client: httpx.Client | None = None) -> dict[str, Any]:
    """Push an immutable timestamped SQLite + PDFs snapshot to Vercel Blob (zero CDN staleness)."""
    global _last_remote_marker, _last_check_ts, _last_push_status
    if not is_blob_enabled():
        _last_push_status = {"synced": False, "reason": "disabled"}
        return _last_push_status

    with _sync_lock:
        payload = _build_snapshot_bytes(data_dir)
        snap_name = f"{SNAPSHOT_PREFIX}{int(time.time() * 1000):013d}.tar.gz"
        owns_client = client is None
        http = client or httpx.Client(timeout=25.0)
        try:
            put_headers = _headers({
                "content-type": "application/gzip",
                "x-add-random-suffix": "0",
                "x-allow-overwrite": "1",
                "x-cache-control-max-age": "0",
                "x-vercel-blob-access": "private",
            })
            resp = http.put(
                f"{BLOB_API_BASE}/{snap_name}",
                content=payload,
                headers=put_headers,
            )
            # Automatically support public Blob stores too if the store rejects private access
            if resp.status_code == 400 and "public store" in resp.text.lower():
                put_headers["x-vercel-blob-access"] = "public"
                resp = http.put(
                    f"{BLOB_API_BASE}/{snap_name}",
                    content=payload,
                    headers=put_headers,
                )
            if resp.status_code not in (200, 201):
                _last_push_status = {"synced": False, "reason": f"put_http_{resp.status_code}", "detail": resp.text[:160]}
                return _last_push_status
            _last_remote_marker = snap_name
            _last_check_ts = time.monotonic()
            _last_push_status = {"synced": True, "direction": "push", "bytes": len(payload), "marker": snap_name}

            # Best-effort cleanup: keep only the newest 3 snapshots so Blob storage stays tiny
            try:
                ls = http.get(BLOB_API_BASE, params={"prefix": SNAPSHOT_PREFIX, "limit": "50"}, headers=_headers())
                if ls.status_code == 200:
                    all_snaps = sorted(
                        [b for b in (ls.json().get("blobs") or []) if str(b.get("pathname", "")).startswith(SNAPSHOT_PREFIX)],
                        key=lambda b: str(b.get("pathname", "")),
                        reverse=True,
                    )
                    stale_urls = [b["url"] for b in all_snaps[3:] if b.get("url")]
                    if stale_urls:
                        http.post(
                            f"{BLOB_API_BASE}/delete",
                            json={"urls": stale_urls},
                            headers=_headers({"content-type": "application/json"}),
                        )
            except Exception:
                pass
            return _last_push_status
        except Exception as exc:
            _last_push_status = {"synced": False, "reason": f"error:{type(exc).__name__}"}
            return _last_push_status
        finally:
            if owns_client:
                http.close()


def reset_sync_cache() -> None:
    """Reset in-process sync cache (useful for tests)."""
    global _last_remote_marker, _last_check_ts
    with _sync_lock:
        _last_remote_marker = None
        _last_check_ts = 0.0
