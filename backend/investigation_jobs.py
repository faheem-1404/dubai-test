"""Local offline investigation jobs with genuine tool progress.

Job state is persisted alongside the local project database. The single-worker
prototype rolls back cancelled jobs before commit; external provider paths
continue using their existing, independently controlled synchronous API.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_lock = threading.RLock()
_active: dict[tuple[Path, str], str] = {}
_terminal = {"completed", "failed", "cancelled", "interrupted"}


class JobCancelled(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _path(data_dir: Path, job_id: str) -> Path:
    if uuid.UUID(job_id).hex != job_id:
        raise ValueError("Invalid job ID")
    return data_dir / "investigation_jobs" / f"{job_id}.json"


def _write(data_dir: Path, job: dict[str, Any]) -> None:
    target = _path(data_dir, job["id"])
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)


def _read(data_dir: Path, job_id: str) -> dict[str, Any]:
    return json.loads(_path(data_dir, job_id).read_text(encoding="utf-8"))


def read_job(data_dir: Path, project_id: str, job_id: str) -> dict[str, Any]:
    with _lock:
        job = _read(data_dir, job_id)
        if job["project_id"] != project_id:
            raise FileNotFoundError("Unknown job")
        if job["status"] not in _terminal and _active.get((data_dir, project_id)) != job_id:
            job.update(status="interrupted", message="Server restarted before the investigation finished. Inspect saved runs before retrying.", finished_at=_now())
            _write(data_dir, job)
        return job


def cancel_job(data_dir: Path, project_id: str, job_id: str) -> dict[str, Any]:
    with _lock:
        job = read_job(data_dir, project_id, job_id)
        if job["status"] not in _terminal:
            job["cancel_requested"] = True
            _write(data_dir, job)
        return job


def start_job(data_dir: Path, project_id: str, revision_id: str | None, goal: str,
              worker: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]]) -> dict[str, Any]:
    key = (data_dir, project_id)
    with _lock:
        if key in _active:
            raise RuntimeError("An investigation is already running for this project.")
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "project_id": project_id, "revision_id": revision_id,
               "goal": goal, "status": "queued", "events": [], "cancel_requested": False,
               "created_at": _now(), "result": None, "message": None}
        _write(data_dir, job)
        _active[key] = job_id

    def emit(event: dict[str, Any]) -> None:
        with _lock:
            state = _read(data_dir, job_id)
            if state["cancel_requested"]:
                raise JobCancelled()
            state["status"] = "running"
            state["events"].append({**event, "event_id": len(state["events"]) + 1, "timestamp": _now()})
            _write(data_dir, state)

    def execute() -> None:
        error_type = None
        try:
            emit({"type": "investigation_started"})
            result = worker(emit)
            status, message = "completed", None
        except JobCancelled:
            result, status, message = None, "cancelled", "Cancelled at an engineering tool boundary."
        except Exception as exc:
            error_type = type(exc).__name__
            result, status, message = None, "failed", "Investigation failed or the active revision changed. Refresh the project before retrying."
        finally:
            with _lock:
                state = _read(data_dir, job_id)
                state.update(status=status, result=result, message=message, error_type=error_type, finished_at=_now())
                try:
                    _write(data_dir, state)
                finally:
                    _active.pop(key, None)

    if os.environ.get("VERCEL"):
        execute()
        return _read(data_dir, job_id)
    threading.Thread(target=execute, name=f"plotline-investigation-{job_id[:8]}", daemon=True).start()
    return job
