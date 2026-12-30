"""FastAPI V2 Router for Plotline — Best Societal AI Agent endpoints."""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .agent import run_investigation
from .ai_provider import (
    clear_runtime_provider_key,
    draft_clarification_message,
    get_provider_info,
    interpret_authority_response_text,
    set_runtime_provider_key,
)
from .approval_dna import evaluate_conditions_for_revision
from .change_detector import compare_site_geometries, render_pdf_change_overlay
from .community_impact import evaluate_community_impact
from .memory_graph import EngineeringMemoryGraph
from .regulatory import list_regulatory_references
from .resolution_eligibility import (
    compute_condition_definition_fingerprint,
    evaluate_resolution_eligibility,
    get_condition_state_and_fingerprint,
    validate_finding_transition,
)
from .reverse_design import DEFAULT_WEIGHTS, evaluate_candidate, generate_alternatives, parse_nl_request
from .synthetic_project import (
    FICTIONAL_BANNER,
    PROJECT_ID,
    make_driveway_geometry,
    reset_demo_project,
    seed_al_safa_project,
)

_CURRENT_DATA_DIR: contextvars.ContextVar[Path | None] = contextvars.ContextVar("_CURRENT_DATA_DIR", default=None)


async def _bind_request_data_dir(request: Request) -> None:
    st = request.app.state
    explicit = getattr(st, "explicit_data_dir", None)
    runtime = getattr(st, "runtime_data_dir", None)
    if explicit is not None:
        _CURRENT_DATA_DIR.set(Path(explicit).resolve())
    elif runtime is not None:
        _CURRENT_DATA_DIR.set(Path(runtime).resolve())
    else:
        from . import app as app_module
        _CURRENT_DATA_DIR.set(Path(app_module.DATA).resolve())


router = APIRouter(prefix="/api/v2", tags=["plotline-v2"], dependencies=[Depends(_bind_request_data_dir)])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data_dir() -> Path:
    bound = _CURRENT_DATA_DIR.get()
    if bound is not None:
        return bound
    from . import app as app_module
    return Path(app_module.DATA).resolve()


@contextmanager
def _db(data_dir: Path | None = None):
    d_dir = Path(data_dir).resolve() if data_dir is not None else _data_dir()
    d_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(d_dir / "plotline.sqlite3", timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@contextmanager
def _db_write(data_dir: Path | None = None):
    """Acquire an explicit SQLite BEGIN IMMEDIATE write transaction before any mutable state is read."""
    d_dir = Path(data_dir).resolve() if data_dir is not None else _data_dir()
    d_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(d_dir / "plotline.sqlite3", timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except sqlite3.OperationalError as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            raise HTTPException(409, f"Concurrent write conflict — retry after refreshing state: {exc}")
        raise
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _require_project(db: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    from .app import fixtures_enabled
    row = db.execute("SELECT * FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    if row and not fixtures_enabled(Path(db.execute("PRAGMA database_list").fetchone()[2]).parent) and (row["is_demo"] or row["is_synthetic"] or db.execute("SELECT 1 FROM project_visibility WHERE project_id=? AND state='deleted'",(project_id,)).fetchone()):
        row = None
    if not row:
        raise HTTPException(404, f"V2 project '{project_id}' not found.")
    return row


def _get_revision(db: sqlite3.Connection, project_id: str, rev_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
    if not row:
        raise HTTPException(404, f"Revision '{rev_id}' not found.")
    return row


def _get_baseline_id(db: sqlite3.Connection, project_id: str) -> str | None:
    row = db.execute(
        """SELECT id FROM v2_revisions
           WHERE project_id=? AND is_baseline=1
             AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived')
           ORDER BY created_at ASC LIMIT 1""",
        (project_id,),
    ).fetchone()
    return row[0] if row else None


def _validate_site_geometry_payload(site_geom: dict[str, Any]) -> dict[str, Any]:
    from .evidence_geometry import (
        ENGINEERING_LAYER_SCHEMA,
        extract_permitted_frontages,
        validate_blocked_zones,
        validate_calibration,
        validate_layer_geometry,
        validate_pedestrian_network,
    )

    if not isinstance(site_geom, dict) or not site_geom:
        return {
            "valid": False,
            "calibration_valid": False,
            "plot_boundary_status": "missing",
            "invalid_layers": [],
            "missing_layers": ["plot_boundary"],
            "layer_checks": {},
            "frontage_status": "missing",
            "frontages": [],
            "errors": ["Site geometry must be a non-empty JSON object."],
        }

    cal = validate_calibration(site_geom)
    errors: list[str] = []
    if not cal["valid"]:
        errors.append(cal["reason"])

    geom_layer_keys = (
        "plot_boundary", "building_footprint", "public_road_frontage", "public_pavement",
        "pedestrian_route_main", "accessible_route_branch", "pedestrian_entrance",
        "pedestrian_crossing", "water_corridor", "electrical_corridor",
        "emergency_corridor", "driveway", "parking_ramp",
    )
    vp = validate_layer_geometry("plot_boundary", site_geom.get("plot_boundary"))
    if not vp["valid"]:
        errors.append(f"plot_boundary is {vp['status']} ({vp['error']}). {vp['remediation']}")

    invalid_layers: list[str] = []
    missing_layers: list[str] = []
    layer_checks: dict[str, dict[str, Any]] = {}
    keys_to_check = list(geom_layer_keys)
    for extra_k in site_geom.keys():
        if extra_k in ENGINEERING_LAYER_SCHEMA and extra_k not in keys_to_check and extra_k not in ("internal_exclusions", "blocked_zones", "permitted_frontages"):
            keys_to_check.append(extra_k)

    for k in keys_to_check:
        if k not in site_geom or site_geom.get(k) is None:
            missing_layers.append(k)
            continue
        vk = validate_layer_geometry(k, site_geom.get(k))
        layer_checks[k] = {
            "valid": vk["valid"],
            "status": vk["status"],
            "expected_geometry_types": vk["expected_geometry_types"],
            "received_geometry_type": vk["received_geometry_type"],
            "error": vk["error"],
            "remediation": vk["remediation"],
        }
        if not vk["valid"]:
            invalid_layers.append(f"{k}:{vk['status']}")
            if k != "plot_boundary":
                errors.append(f"Layer '{k}' is invalid ({vk['status']}: {vk['error']}). {vk['remediation']}")

    if "pedestrian_network" in site_geom and site_geom.get("pedestrian_network") is not None:
        vn = validate_pedestrian_network(site_geom.get("pedestrian_network"))
        layer_checks["pedestrian_network"] = {"valid": vn["valid"], "status": vn["status"], "errors": vn["errors"]}
        if not vn["valid"]:
            invalid_layers.append(f"pedestrian_network:{vn['status']}")
            errors.extend(vn["errors"])

    if "blocked_zones" in site_geom and site_geom.get("blocked_zones") is not None:
        vbz = validate_blocked_zones(site_geom.get("blocked_zones"))
        layer_checks["blocked_zones"] = {"valid": vbz["valid"], "status": vbz["status"], "errors": vbz["errors"]}
        if not vbz["valid"]:
            invalid_layers.append(f"blocked_zones:{vbz['status']}")
            errors.extend(vbz["errors"])

    try:
        frt_res = extract_permitted_frontages(site_geom) if vp["valid"] else {"status": vp["status"], "frontages": []}
    except Exception as exc:
        frt_res = {"status": "invalid_geometry", "frontages": [], "reason": str(exc)}
    return {
        "valid": len(errors) == 0,
        "calibration_valid": cal["valid"],
        "units": cal.get("units"),
        "coordinate_reference": cal.get("coordinate_reference"),
        "plot_boundary_status": vp["status"],
        "invalid_layers": invalid_layers,
        "missing_layers": missing_layers,
        "layer_checks": layer_checks,
        "frontage_status": frt_res["status"],
        "frontages": frt_res.get("frontages", []),
        "errors": errors,
    }


# --- Demo Lifecycle ---

@router.post("/demo/ensure")
def demo_ensure():
    with _db() as db:
        pid = seed_al_safa_project(db, _data_dir())
        return {"project_id": pid, "status": "ready"}


@router.post("/demo/reset")
def demo_reset():
    with _db() as db:
        pid = reset_demo_project(db, _data_dir())
        return {"project_id": pid, "status": "reset_complete"}


# --- Projects & Revisions ---

@router.get("/projects")
def list_v2_projects(archived: bool = False):
    from .app import fixtures_enabled
    with _db() as db:
        rows = db.execute("SELECT id, name, location, description, active_revision_id, is_demo, is_synthetic, plot_width_m, plot_depth_m, updated_at, (SELECT d.id FROM v2_documents d WHERE d.project_id=p.id AND d.revision_id=p.active_revision_id AND d.file_path IS NOT NULL AND d.role!='supporting' LIMIT 1) AS preview_id FROM v2_projects p WHERE (is_demo=0 AND is_synthetic=0 OR ?) AND COALESCE((SELECT state FROM project_visibility WHERE project_id=p.id),'active')=? ORDER BY updated_at DESC", (fixtures_enabled(_data_dir()), 'archived' if archived else 'active')).fetchall()
        return [dict(r) for r in rows]


@router.get("/projects/{project_id}")
def get_v2_project(project_id: str):
    with _db() as db:
        proj = dict(_require_project(db, project_id))
        proj["metadata"] = json.loads(proj["metadata"] or "{}")
        all_revs = []
        for r in db.execute("SELECT * FROM v2_revisions WHERE project_id=? ORDER BY created_at, id", (project_id,)).fetchall():
            rd = dict(r)
            rd["site_geometry"] = json.loads(rd["site_geometry"] or "{}")
            if "validation_summary" in rd and isinstance(rd["validation_summary"], str):
                rd["validation_summary"] = json.loads(rd["validation_summary"] or "{}")
            rd.setdefault("lifecycle_state", "active" if rd.get("is_active") else "superseded")
            all_revs.append(rd)
        committed_revs = [r for r in all_revs if r["lifecycle_state"] not in ("draft", "validation_failed", "validated", "archived")]
        from .revision_service import check_draft_staleness

        draft_revs = []
        for r in all_revs:
            if r["lifecycle_state"] in ("draft", "validation_failed", "validated"):
                st = check_draft_staleness(db, project_id, r)
                r["is_stale"] = st["is_stale"]
                r["stale_reason"] = st["stale_reason"]
                r["draft_base_revision_id"] = st["draft_base_revision_id"]
                draft_revs.append(r)
        docs = [
            {**{k: d[k] for k in d.keys() if k != "extracted_text"}, "selected_page": json.loads(d["metadata"] or "{}").get("selected_page",1)}
            for d in db.execute("SELECT * FROM v2_documents WHERE project_id=? ORDER BY revision_id, drawing_id, id", (project_id,)).fetchall()
        ]
        findings = [
            {**json.loads(r["payload"]), "id": r["id"], "verification_status": r["verification_status"], "linked_response_id": r["linked_response_id"], "engineer_note": r["engineer_note"], "updated_at": r["updated_at"]}
            for r in db.execute("SELECT * FROM v2_findings WHERE project_id=? ORDER BY updated_at DESC", (project_id,)).fetchall()
        ]
        tasks = [
            {**dict(r), "linked_document_ids": json.loads(r["linked_document_ids"] or "[]")}
            for r in db.execute("SELECT * FROM v2_tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        ]
        events = [
            {**dict(r), "metadata": json.loads(r["metadata"] or "{}")}
            for r in db.execute("SELECT * FROM v2_audit_events WHERE project_id=? ORDER BY created_at DESC LIMIT 80", (project_id,)).fetchall()
        ]
        active_rev = next((r for r in committed_revs if r["id"] == proj["active_revision_id"]), None)
        return {
            "project": proj,
            "active_revision": active_rev,
            "revisions": committed_revs,
            "draft_revisions": draft_revs,
            "all_revisions": all_revs,
            "documents": docs,
            "findings": findings,
            "tasks": tasks,
            "events": events,
            "ai_provider": get_provider_info(),
        }


@router.get("/projects/{project_id}/revisions")
def get_revisions(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, created_at FROM v2_revisions WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
        return [dict(r) for r in rows]


class ActivateRevisionBody(BaseModel):
    revision_id: str
    run_agent: bool = True


@router.post("/projects/{project_id}/revisions/activate")
def activate_revision(project_id: str, body: ActivateRevisionBody):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, body.revision_id)
        lstate = rev["lifecycle_state"] if "lifecycle_state" in rev.keys() else "active"
        if lstate in ("draft", "validation_failed", "validated", "archived"):
            raise HTTPException(
                422,
                f"Revision '{body.revision_id}' has lifecycle_state='{lstate}' and cannot be activated directly. Validate and promote the draft first.",
            )
        site_geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(site_geom)
        if not val["calibration_valid"] or val["plot_boundary_status"] != "valid" or val["invalid_layers"]:
            raise HTTPException(422, f"Revision '{body.revision_id}' contains invalid geometry: {'; '.join(val['errors'])}")
        from .revision_service import activate_committed_revision

        activate_committed_revision(db, project_id, body.revision_id)
        ts = _now()
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'revision_activated', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"Activated {body.revision_id}: {rev['label']}", json.dumps({"revision_id": body.revision_id}), ts),
        )
        dna = evaluate_conditions_for_revision(db, project_id, body.revision_id, site_geom, persist=True)
        agent_run = run_investigation(db, project_id, body.revision_id) if body.run_agent else None
        return {"active_revision_id": body.revision_id, "approval_dna": dna, "agent_run": agent_run}


# --- Change Detection ---

@router.get("/projects/{project_id}/changes")
def get_changes(project_id: str, from_rev: str | None = None, to_rev: str | None = None):
    with _db() as db:
        proj = _require_project(db, project_id)
        src_id = from_rev or _get_baseline_id(db, project_id)
        dst_id = to_rev or (proj["active_revision_id"] or None)
        if not src_id or not dst_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "comparison_status": "setup_required",
                "reason": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
                "from_revision": src_id,
                "to_revision": dst_id,
                "stated_revision_note": "",
                "total_changes": 0,
                "undeclared_count": 0,
                "has_undeclared_changes": False,
                "changes": [],
                "message": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
            }
        src_row = _get_revision(db, project_id, src_id)
        dst_row = _get_revision(db, project_id, dst_id)
        return compare_site_geometries(
            project_id,
            src_id,
            dst_id,
            json.loads(src_row["site_geometry"] or "{}"),
            json.loads(dst_row["site_geometry"] or "{}"),
            dst_row["stated_description"],
        )


@router.get("/projects/{project_id}/changes/overlay")
def get_change_overlay(project_id: str, from_rev: str | None = None, to_rev: str | None = None, page: int = 1, revised_page: int | None = None, hide_text: bool = False):
    with _db() as db:
        proj = _require_project(db, project_id)
        src_id = from_rev or _get_baseline_id(db, project_id)
        dst_id = to_rev or proj["active_revision_id"]
        src_doc = db.execute("SELECT file_path FROM v2_documents WHERE project_id=? AND revision_id=? AND file_path IS NOT NULL AND role!='supporting' ORDER BY created_at DESC LIMIT 1", (project_id, src_id)).fetchone()
        dst_doc = db.execute("SELECT file_path FROM v2_documents WHERE project_id=? AND revision_id=? AND file_path IS NOT NULL AND role!='supporting' ORDER BY created_at DESC LIMIT 1", (project_id, dst_id)).fetchone()
    if not src_doc or not dst_doc or not Path(src_doc[0]).exists() or not Path(dst_doc[0]).exists():
        raise HTTPException(404, "Site plan PDFs for the selected revisions are unavailable.")
    try:
        png_bytes, meta = render_pdf_change_overlay(Path(src_doc[0]), Path(dst_doc[0]), page, revised_page, hide_text)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return Response(
        png_bytes,
        media_type="image/png",
        headers={
            "X-Plotline-Alignment": meta["alignment_status"],
            "X-Plotline-Regions": str(meta["changed_regions_boxed"]),
            "X-Plotline-Warning": meta["warning"] or "",
        },
    )


# --- Approval DNA ---

@router.get("/projects/{project_id}/approval-dna")
def get_approval_dna(project_id: str, revision_id: str | None = None):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = revision_id or (proj["active_revision_id"] or None)
        hist_doc_cnt = db.execute(
            "SELECT COUNT(*) FROM v2_documents WHERE project_id=? AND (role IN ('authority', 'correspondence', 'noc', 'approval', 'letter') OR is_fictional_demo=1)",
            (project_id,),
        ).fetchone()[0]
        resp_cnt = db.execute("SELECT COUNT(*) FROM v2_responses WHERE project_id=?", (project_id,)).fetchone()[0]
        has_hist = bool(hist_doc_cnt > 0 or resp_cnt > 0)
        if not rev_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "revision_id": None,
                "conditions": [],
                "dependency_paths": [],
                "has_historical_correspondence": has_hist,
                "reassessment_required_count": 0,
                "insufficient_evidence_count": 0,
                "supported_count": 0,
                "stale_supporting_documents": [],
                "message": "Project has no active revision yet. Upload valid baseline geometry first.",
            }
        rev = _get_revision(db, project_id, rev_id)
        geom = json.loads(rev["site_geometry"] or "{}")
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, geom, persist=False)

        # Dynamically assemble evidence-linked dependency paths from actual project records.
        findings_rows = db.execute(
            "SELECT id, payload, verification_status FROM v2_findings WHERE project_id=?",
            (project_id,),
        ).fetchall()
        findings_by_cond: dict[str, dict[str, Any]] = {}
        for fid, fraw, fstatus in findings_rows:
            fp = json.loads(fraw or "{}")
            fp["id"] = fid
            fp["verification_status"] = fstatus
            cid = fp.get("condition_id")
            if cid:
                findings_by_cond[str(cid)] = fp

        imp = evaluate_community_impact(geom)
        dom_by_name = {d["domain"]: d for d in imp.get("domains", [])}

        dep_paths: list[dict[str, Any]] = []
        if has_hist:
            for c in dna.get("conditions", []):
                cid = str(c.get("id") or "")
                f = findings_by_cond.get(cid)
                prop_key = str(c.get("property_key") or "")
                # Map condition/property to matching societal domain summary
                if "utility" in prop_key or "water" in prop_key or "elec" in prop_key or "dn300" in str(c.get("supporting_text", "")).lower():
                    dom = dom_by_name.get("public_utilities")
                elif "access" in prop_key or "wheelchair" in str(c.get("supporting_text", "")).lower():
                    dom = dom_by_name.get("accessibility")
                elif "crossing" in prop_key or "pedestrian" in prop_key:
                    dom = dom_by_name.get("pedestrian_connectivity")
                elif "emergency" in prop_key or "fire" in prop_key:
                    dom = dom_by_name.get("emergency_access")
                else:
                    dom = None

                rel_type = (
                    "documented_dependency"
                    if (c.get("source_document_id") and c.get("supporting_text"))
                    else "observed_geometric_relationship"
                )
                dep_paths.append({
                    "id": f"DEP-{cid}",
                    "decision_id": c.get("source_decision_id") or cid,
                    "condition_id": cid,
                    "source_document_id": c.get("source_document_id"),
                    "source_document_name": c.get("source_document_name") or c.get("referenced_drawing") or "Historical record",
                    "source_page": c.get("source_page") or 1,
                    "referenced_revision": c.get("referenced_revision") or rev_id,
                    "documented_condition": c.get("supporting_text") or c.get("assessment_summary") or "",
                    "original_property": prop_key or (f.get("element_affected") if f else "unspecified_property"),
                    "expected_value": c.get("expected_value"),
                    "expected_unit": c.get("expected_unit"),
                    "observed_value": c.get("observed_value"),
                    "observed_change": (f.get("reason_for_reassessment") if f else c.get("assessment_summary")),
                    "affected_element": (f.get("element_id") if f else None) or (dom["domain"] if dom else None),
                    "community_consequence": dom["summary"] if dom else c.get("assessment_summary"),
                    "community_domain": dom["domain"] if dom else None,
                    "community_status": dom["status"] if dom else None,
                    "reassessment_status": (f.get("verification_status") if f else c.get("evidence_status")),
                    "outstanding_evidence": (f.get("recommended_action") if f else "Verify updated revision against documented condition."),
                    "relationship_type": rel_type,
                })

        dna["has_historical_correspondence"] = has_hist
        dna["dependency_paths"] = dep_paths
        return dna


# --- Community Impact ---

@router.get("/projects/{project_id}/community-impact")
def get_community_impact(project_id: str, revision_id: str | None = None, min_accessible_width_m: float = 2.0):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = revision_id or (proj["active_revision_id"] or None)
        base_id = _get_baseline_id(db, project_id)
        if not rev_id or not base_id:
            return {
                "project_id": project_id,
                "setup_status": "setup_required",
                "revision_id": rev_id,
                "domains": [],
                "missing_evidence": ["No baseline site geometry uploaded yet."],
                "transparent_comparison_index": {"value": None, "assumptions": [], "weights": {}, "component_penalties": {}},
                "message": "Project has no baseline revision yet. Upload valid site geometry to evaluate community impact.",
            }
        rev = _get_revision(db, project_id, rev_id)
        base_rev = _get_revision(db, project_id, base_id)
        open_count = db.execute(
            "SELECT COUNT(*) FROM v2_findings WHERE project_id=? AND verification_status NOT IN ('resolved_by_engineer', 'superseded')",
            (project_id,),
        ).fetchone()[0]
        return {
            "project_id": project_id,
            "revision_id": rev_id,
            **evaluate_community_impact(
                json.loads(rev["site_geometry"] or "{}"),
                json.loads(base_rev["site_geometry"] or "{}"),
                affected_review_count=open_count,
                min_accessible_width_m=min_accessible_width_m,
            ),
        }


# --- Reverse Design & Isolated Scenarios ---

class SimulateBody(BaseModel):
    requested_center_x_m: float | None = None
    requested_width_m: float = Field(default=6.0, ge=4.0, le=10.0)
    weights: dict[str, float] | None = None
    max_candidates: int = Field(default=3, ge=1, le=6)
    name: str = "Preliminary access scenario"
    save: bool = True


@router.post("/projects/{project_id}/scenarios/simulate")
def simulate_scenario(project_id: str, body: SimulateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        rev = _get_revision(db, project_id, proj["active_revision_id"])
        base_rev = _get_revision(db, project_id, _get_baseline_id(db, project_id))
        curr_geom = json.loads(rev["site_geometry"] or "{}")
        base_geom = json.loads(base_rev["site_geometry"] or "{}")
        req_x = body.requested_center_x_m if body.requested_center_x_m is not None else float(curr_geom.get("driveway", {}).get("center_x_m", 17.0))
        res = generate_alternatives(
            curr_geom,
            requested_center_x=req_x,
            width_m=body.requested_width_m,
            baseline_geom=base_geom,
            weights=body.weights or DEFAULT_WEIGHTS,
            max_candidates=body.max_candidates,
        )
        from .evidence_geometry import compute_evidence_fingerprint
        ev_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        sid = f"SCN-{uuid.uuid4().hex[:8]}"
        payload = {
            "id": sid,
            "project_id": project_id,
            "base_revision_id": proj["active_revision_id"],
            "evidence_fingerprint": ev_fp,
            "name": body.name,
            "natural_language_request": None,
            "applied": False,
            "inference_mode": "deterministic_fallback",
            "created_at": _now(),
            **res,
        }
        if body.save:
            db.execute(
                "INSERT INTO v2_scenarios (id, project_id, base_revision_id, name, payload, applied, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (sid, project_id, proj["active_revision_id"], body.name, json.dumps(payload), payload["created_at"]),
            )
        return payload


class NLSimulateBody(BaseModel):
    request_text: str = Field(min_length=3, max_length=500)


@router.post("/projects/{project_id}/scenarios/nl")
def simulate_nl_scenario(project_id: str, body: NLSimulateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        if not proj["active_revision_id"]:
            raise HTTPException(422, "Project has no active baseline revision yet. Upload valid geometry first.")
        rev = _get_revision(db, project_id, proj["active_revision_id"])
        base_id = _get_baseline_id(db, project_id) or proj["active_revision_id"]
        base_rev = _get_revision(db, project_id, base_id)
        curr_geom = json.loads(rev["site_geometry"] or "{}")
        base_geom = json.loads(base_rev["site_geometry"] or "{}")
        dv = curr_geom.get("driveway") or {}
        parsed = parse_nl_request(
            body.request_text,
            float(dv.get("center_x_m", 9.0)) if isinstance(dv, dict) else 9.0,
            float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0,
        )
        if parsed.get("validation_status") != "valid":
            raise HTTPException(422, f"Invalid natural language parameters: {'; '.join(parsed.get('validation_errors') or [])}")
        res = generate_alternatives(
            curr_geom,
            requested_center_x=parsed["requested_center_x_m"],
            width_m=parsed["requested_width_m"],
            baseline_geom=base_geom,
            max_candidates=parsed["num_candidates"],
        )
        from .evidence_geometry import compute_evidence_fingerprint
        ev_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        sid = f"SCN-{uuid.uuid4().hex[:8]}"
        payload = {
            "id": sid,
            "project_id": project_id,
            "base_revision_id": proj["active_revision_id"],
            "evidence_fingerprint": ev_fp,
            "name": f"NL: {body.request_text[:48]}",
            "natural_language_request": body.request_text,
            "parsed_parameters": parsed,
            "applied": False,
            "inference_mode": "deterministic_fallback",
            "created_at": _now(),
            **res,
        }
        db.execute(
            "INSERT INTO v2_scenarios (id, project_id, base_revision_id, name, payload, applied, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (sid, project_id, proj["active_revision_id"], payload["name"], json.dumps(payload), payload["created_at"]),
        )
        return payload


@router.get("/projects/{project_id}/scenarios")
def list_scenarios(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT payload, applied FROM v2_scenarios WHERE project_id=? ORDER BY created_at DESC LIMIT 20", (project_id,)).fetchall()
        return [{**json.loads(r[0]), "applied": bool(r[1])} for r in rows]


class ApplyScenarioBody(BaseModel):
    save_as_draft: bool = False
    alternative_id: str


@router.post("/projects/{project_id}/scenarios/{scenario_id}/apply")
def apply_scenario(project_id: str, scenario_id: str, body: ApplyScenarioBody):
    """Explicitly apply a selected candidate to a new revision without overwriting baseline."""
    with _db_write() as db:
        proj = _require_project(db, project_id)
        srow = db.execute("SELECT payload FROM v2_scenarios WHERE project_id=? AND id=?", (project_id, scenario_id)).fetchone()
        if not srow:
            raise HTTPException(404, "Scenario not found.")
        scenario = json.loads(srow[0])
        alt = next((a for a in scenario.get("alternatives", []) if a["id"] == body.alternative_id), None)
        if not alt:
            raise HTTPException(404, "Alternative candidate not found in scenario.")
        if not alt.get("feasible"):
            raise HTTPException(422, "Cannot apply an infeasible candidate that violates hard constraints.")

        base_rev = _get_revision(db, project_id, proj["active_revision_id"])
        curr_geom = json.loads(base_rev["site_geometry"] or "{}")
        from .evidence_geometry import compute_evidence_fingerprint, extract_plot_bounds, make_frontage_driveway
        curr_fp = compute_evidence_fingerprint({"rev": proj["active_revision_id"], "geom": curr_geom})
        # CRITICAL 7: Reject stale scenarios with HTTP 409!
        if scenario.get("base_revision_id") != proj["active_revision_id"]:
            raise HTTPException(
                409,
                f"Stale scenario: generated for revision '{scenario.get('base_revision_id')}', but active revision is '{proj['active_revision_id']}'. Regenerate alternatives.",
            )
        if scenario.get("evidence_fingerprint") and scenario["evidence_fingerprint"] != curr_fp:
            raise HTTPException(409, "Stale scenario: underlying project evidence changed since simulation. Regenerate alternatives.")

        # Re-evaluate candidate independently against CURRENT constraints before applying
        from .independent_verifier import verify_candidate_geometry_independently
        ind_check = verify_candidate_geometry_independently(curr_geom, alt)
        if not ind_check["verified_feasible"]:
            raise HTTPException(409, f"Candidate is no longer feasible under current constraints: {'; '.join(ind_check['violations'])}")

        new_geom = json.loads(base_rev["site_geometry"] or "{}")
        if isinstance(alt.get("geometry"), dict) and alt["geometry"].get("coordinates"):
            new_geom["driveway"] = alt["geometry"]
        else:
            bounds = extract_plot_bounds(curr_geom)
            min_y = bounds[1] if bounds else 0.0
            new_geom["driveway"] = make_frontage_driveway(alt["driveway_center_x_m"], alt["driveway_width_m"], min_y=min_y)
        if body.save_as_draft:
            from .revision_service import get_active_revision_fingerprint
            parent, fingerprint = get_active_revision_fingerprint(db, project_id)
            draft = "ALT-" + uuid.uuid4().hex[:10].upper()
            validation = _validate_site_geometry_payload(new_geom)
            if not validation["valid"]:
                raise HTTPException(422,"The proposed geometry requires correction before staging.")
            now = _now()
            db.execute("""INSERT INTO v2_revisions
                (id,project_id,revision_code,label,stated_description,parent_revision_id,is_baseline,is_active,lifecycle_state,
                 validation_summary,base_active_revision_id,base_evidence_fingerprint,site_geometry,created_at)
                 VALUES (?,?,?,?,?,?,0,0,'draft',?,?,?,?,?)""",
                (draft,project_id,draft,"Driveway alternative",f"Proposed driveway relocation from {scenario_id}",parent,
                 json.dumps(validation),parent,fingerprint,json.dumps(new_geom),now))
            db.execute("""INSERT INTO v2_audit_events (id,project_id,event_type,actor,detail,metadata,created_at)
                VALUES (?,?,'draft_saved','engineer',?,?,?)""",(uuid.uuid4().hex,project_id,"Saved alternative "+draft,
                json.dumps({"scenario_id":scenario_id,"alternative_id":body.alternative_id,"revision_id":draft}),now))
            return {"draft_id":draft,"active_revision_id":parent}
        new_rev_id = f"REV-SCN-{uuid.uuid4().hex[:4].upper()}"
        ts = _now()
        from .revision_service import activate_committed_revision, demote_current_active_revisions

        demote_current_active_revisions(db, project_id)
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, 1, 'active', ?, ?)""",
            (
                new_rev_id, project_id, new_rev_id,
                f"Applied Scenario — Driveway x={alt['driveway_center_x_m']:.1f}m",
                f"Engineer-selected preliminary alternative from scenario {scenario_id}. Subject to professional review.",
                proj["active_revision_id"], json.dumps(new_geom), ts,
            ),
        )
        activate_committed_revision(db, project_id, new_rev_id)
        db.execute("UPDATE v2_scenarios SET applied=1 WHERE project_id=? AND id=?", (project_id, scenario_id))
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'scenario_applied', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"Applied candidate {alt['label']} as revision {new_rev_id}.", json.dumps({"scenario_id": scenario_id, "alternative_id": body.alternative_id, "new_revision_id": new_rev_id}), ts),
        )
        dna = evaluate_conditions_for_revision(db, project_id, new_rev_id, new_geom, persist=True)
        return {"new_revision_id": new_rev_id, "applied_alternative": alt, "approval_dna": dna}


# --- Autonomous Agent ---

class InvestigateBody(BaseModel):
    authorize_nvidia: bool = False
    share_with: Literal["deepseek","groq","gemini","nvidia"] | None = None
    goal: str = "Investigate design changes, reassess Approval DNA conditions, evaluate societal impacts, and prepare coordination tasks."
    execution_mode: Literal["offline_deterministic", "model_assisted_multiturn", "legacy_single_plan"] | None = None
    use_multiturn_loop: bool | None = None
    provider: str | None = None
    max_model_calls: int | None = None


class ResumeInvestigationBody(BaseModel):
    execution_mode: Literal["offline_deterministic", "model_assisted_multiturn", "legacy_single_plan"] | None = None
    provider: str | None = None
    max_model_calls: int | None = None


def _validate_requested_provider(provider: str | None) -> str | None:
    """Validate requested provider against implemented set (422) and server allowlist (403)."""
    from .ai_provider import SUPPORTED_PROVIDERS, get_authorized_providers

    if provider is None:
        return None
    prov_norm = provider.strip().lower()
    if prov_norm not in SUPPORTED_PROVIDERS:
        raise HTTPException(422, f"Unsupported provider '{provider}'. Must be one of {SUPPORTED_PROVIDERS}.")
    authorized = get_authorized_providers()
    if prov_norm not in authorized:
        raise HTTPException(403, f"Provider '{prov_norm}' is not authorised by server policy. Allowed: {authorized}.")
    return prov_norm


@router.post("/projects/{project_id}/agent/investigate")
def agent_investigate(project_id: str, body: InvestigateBody):
    prov_norm = _validate_requested_provider(body.provider)

    with _db() as db:
        proj = _require_project(db, project_id)
        return run_investigation(
            db,
            project_id,
            proj["active_revision_id"],
            body.goal,
            use_multiturn_loop=bool(body.use_multiturn_loop),
            execution_mode=body.execution_mode,
            provider_override=prov_norm,
            max_model_calls=body.max_model_calls,
        )

@router.post("/projects/{project_id}/agent/jobs", status_code=202)
def agent_start_offline_job(project_id: str, body: InvestigateBody):
    from .investigation_jobs import start_job
    from .ai_provider import _get_config, DEFAULT_PROVIDER_BASE_URLS
    assisted = body.execution_mode == "model_assisted_multiturn"
    if assisted:
        if body.provider not in ("ollama","deepseek","nvidia","groq","gemini"):
            raise HTTPException(422,"Choose a supported model.")
        if body.provider!="ollama" and body.share_with!=body.provider and not (
            body.provider=="nvidia" and body.authorize_nvidia and not body.share_with
        ):
            raise HTTPException(422,"Confirm sharing with the selected provider for this review.")
        _validate_requested_provider(body.provider)
        cfg = _get_config(body.provider)
        if not cfg["model_assist_enabled"] or cfg["allow_provider_fallback"]:
            raise HTTPException(403,"Enable model assistance without fallback.")
        if body.provider!="ollama":
            if not cfg["has_key"]:
                raise HTTPException(403,f"Configure {body.provider.upper()}_API_KEY in .env and restart.")
            if cfg["base_url"].rstrip("/") not in ("",DEFAULT_PROVIDER_BASE_URLS[body.provider]):
                raise HTTPException(403,"Use the official provider endpoint for project reviews.")
        elif cfg["base_url"].rstrip("/") not in ("","http://127.0.0.1:11434"):
            raise HTTPException(403,"Local endpoint required.")
    elif body.execution_mode not in (None,"offline_deterministic") or body.provider not in (None,"deterministic_fallback") or body.use_multiturn_loop:
        raise HTTPException(422,"Select a supported investigation mode.")
    context=contextvars.copy_context()
    data_dir = _data_dir()
    with _db(data_dir) as db:
        project = _require_project(db, project_id)
        revision_id = project["active_revision_id"]

    def worker(emit):
        with _db_write(data_dir) as db:
            current = _require_project(db, project_id)
            if current["active_revision_id"] != revision_id:
                raise RuntimeError("Active revision changed before job execution.")
            def investigate(*args, **kwargs):
                if body.provider in ("deepseek","groq","gemini","nvidia"):
                    from .ai_provider import live_inference_scope, investigation_budget_scope
                    with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=kwargs["max_model_calls"]):
                        return run_investigation(*args, **kwargs)
                return run_investigation(*args, **kwargs)
            result = context.run(investigate, db, project_id, revision_id, body.goal,
                                 execution_mode="model_assisted_multiturn" if assisted else "offline_deterministic",
                                 use_multiturn_loop=assisted,
                                 provider_override=body.provider if assisted else "deterministic_fallback",
                                 max_model_calls=max(0,min(6,body.max_model_calls if body.max_model_calls is not None else 6)) if assisted else 0,
                                 progress_callback=emit)
            emit({"type": "verification_finished"})
            return result
    try:
        return start_job(data_dir, project_id, revision_id, body.goal, worker)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/projects/{project_id}/agent/jobs/{job_id}")
def agent_job_status(project_id: str, job_id: str):
    from .investigation_jobs import read_job
    try:
        return read_job(_data_dir(), project_id, job_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Investigation job not found.")


@router.post("/projects/{project_id}/agent/jobs/{job_id}/cancel")
def agent_cancel_job(project_id: str, job_id: str):
    from .investigation_jobs import cancel_job
    try:
        return cancel_job(_data_dir(), project_id, job_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Investigation job not found.")


class NvidiaSyntheticInvestigationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: Literal["REV-06", "REV-07", "REV-08", "REV-08B"]
    goal: Literal["full", "accessibility", "utility", "emergency", "comparison"] = "full"
    authorize_live: Literal[True]


@router.post("/demo/nvidia-investigate")
def nvidia_synthetic_investigation(body: NvidiaSyntheticInvestigationBody):
    """Never reads the user's working database or uploads for external inference.
    The explicit demo opt-in permits only fresh synthetic documents and fixed goals.
    Results are ephemeral; no task, approval, or evidence in the user's project is edited.
    """
    from tempfile import TemporaryDirectory
    from contextlib import closing
    from .ai_provider import nvidia_synthetic_demo_enabled, live_inference_scope, investigation_budget_scope
    from .migrations import migrate

    if not nvidia_synthetic_demo_enabled():
        raise HTTPException(403, "NVIDIA isolated synthetic demo is disabled by server policy.")
    goals = {
        "full": "Investigate design changes, reassess approval conditions, evaluate accessibility and public utility effects, and find less disruptive alternatives.",
        "accessibility": "Check wheelchair accessibility and pedestrian connectivity.",
        "utility": "Check water and electrical utility conflicts.",
        "emergency": "Check emergency access.",
        "comparison": "Compare revisions and identify undeclared geometric changes.",
    }
    with TemporaryDirectory(prefix="plotline-nvidia-demo-") as tmp:
        data = Path(tmp)
        with closing(sqlite3.connect(data / "demo.sqlite3")) as db:
            migrate(db)
            seed_al_safa_project(db, data, active_revision=body.revision_id)
            with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=4):
                run = run_investigation(db, PROJECT_ID, body.revision_id, goals[body.goal],
                    execution_mode="model_assisted_multiturn", provider_override="nvidia", max_model_calls=4)
            return {**run, "synthetic_isolated_demo": True, "persisted_in_workspace": False}


@router.get("/agent/tools")
def list_agent_tools():
    from .agent import TOOL_REGISTRY

    return {"tools": TOOL_REGISTRY, "count": len(TOOL_REGISTRY)}


@router.post("/projects/{project_id}/agent/runs/{run_id}/resume")
def agent_resume_run(project_id: str, run_id: str, body: ResumeInvestigationBody | None = None):
    from .agent import resume_investigation

    prov_norm = _validate_requested_provider(body.provider if body else None)

    with _db_write() as db:
        _require_project(db, project_id)
        try:
            return resume_investigation(
                db,
                project_id,
                run_id,
                execution_mode=body.execution_mode if body else None,
                provider_override=prov_norm,
                max_model_calls=body.max_model_calls if body else None,
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc))


@router.get("/projects/{project_id}/agent/runs")
def list_agent_runs(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT payload FROM v2_agent_runs WHERE project_id=? ORDER BY started_at DESC LIMIT 20", (project_id,)).fetchall()
        return [json.loads(r[0]) for r in rows]


# --- Coordination Centre: Tasks, Responses (Scenarios A–D), Engineer Confirmation ---

@router.get("/projects/{project_id}/tasks")
def list_tasks(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT * FROM v2_tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        return [{**dict(r), "linked_document_ids": json.loads(r["linked_document_ids"] or "[]")} for r in rows]


class AuthorityResponseBody(BaseModel):
    title: str
    issuing_discipline: str
    response_text: str
    target_finding_id: str | None = None
    scenario_preset: Literal["custom", "A", "B", "C", "D"] = "custom"


@router.post("/projects/{project_id}/responses")
def submit_authority_response(project_id: str, body: AuthorityResponseBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        active_rev = proj["active_revision_id"]

        title = body.title
        discipline = body.issuing_discipline
        text = body.response_text

        target_discipline = None
        expected_drawings: list[str] = []
        if body.target_finding_id:
            frow = db.execute("SELECT payload FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow:
                fp_target = json.loads(frow[0])
                target_discipline = fp_target.get("discipline")
                for k in ("referenced_drawing", "drawing_id", "source_drawing_id"):
                    if fp_target.get(k):
                        expected_drawings.append(str(fp_target[k]).upper())
                import re as _re
                for m_d in _re.findall(r"\b([A-Z]+-\d{2,4})\b", str(fp_target.get("source_document_name") or "").upper()):
                    if m_d not in expected_drawings:
                        expected_drawings.append(m_d)
                cond_id_val = fp_target.get("condition_id")
                if cond_id_val:
                    crow = db.execute("SELECT referenced_drawing FROM v2_conditions WHERE project_id=? AND id=?", (project_id, cond_id_val)).fetchone()
                    if crow and crow[0] and str(crow[0]).upper() not in expected_drawings:
                        expected_drawings.append(str(crow[0]).upper())

        if body.scenario_preset == "A":
            title = "Simulated Complete Response (Scenario A)"
            disc_label = target_discipline or discipline
            drw_lbl = expected_drawings[0] if expected_drawings else "A-101"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing {drw_lbl} revision {active_rev}. The {disc_label.replace('_', ' ')} item has been reviewed and confirmed coordinated. Recommended for engineer confirmation."
        elif body.scenario_preset == "B":
            title = "Simulated Conditional Response (Scenario B)"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing A-101 revision {active_rev}. The revised access arrangement is acceptable subject to submission of the updated utility crossing drawing."
        elif body.scenario_preset == "C":
            title = "Simulated Irrelevant Roads Reply (Scenario C)"
            discipline = "roads"
            text = f"{FICTIONAL_BANNER}\nKerb paint and lane arrow spacing reviewed only. Utility review is not addressed in this correspondence."
        elif body.scenario_preset == "D":
            title = "Simulated Superseded Response (Scenario D)"
            text = f"{FICTIONAL_BANNER}\nReferences Drawing A-101 revision REV-06 only. Western driveway accepted under earlier baseline REV-06."

        enable_llm = os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1"
        rev_rows = db.execute("SELECT id, revision_code FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall()
        known_revs = {str(r[0]).upper() for r in rev_rows if r[0]} | {str(r[1]).upper() for r in rev_rows if r[1]}
        parsed = interpret_authority_response_text(
            text, discipline, active_rev, target_discipline,
            expected_drawings=expected_drawings or None,
            known_revisions=known_revs,
            use_llm=enable_llm,
        )
        resp_id = f"RESP-{uuid.uuid4().hex[:8]}"
        ts = _now()
        target_cond_fp: str | None = None
        target_f_status: str | None = None
        if body.target_finding_id:
            frow_meta = db.execute("SELECT payload, verification_status FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow_meta:
                fp_meta = json.loads(frow_meta[0] or "{}")
                target_f_status = frow_meta[1]
                _, target_cond_fp, _ = get_condition_state_and_fingerprint(db, project_id, fp_meta.get("condition_id"))

        resp_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_responses)").fetchall()}
        if "condition_fingerprint_at_submission" in resp_cols:
            db.execute(
                """INSERT INTO v2_responses
                   (id, project_id, document_id, title, issuing_discipline, referenced_drawing, referenced_revision,
                    response_text, classification, extracted_conditions, target_finding_id, recommended_state,
                    explanation, is_fictional_demo, inference_mode, created_at, condition_fingerprint_at_submission)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
                (
                    resp_id, project_id, title, discipline, parsed["referenced_drawing"], parsed["referenced_revision"],
                    text, parsed["classification"], json.dumps(parsed["extracted_conditions"]), body.target_finding_id,
                    parsed["recommended_state"], parsed["explanation"], parsed["inference_mode"], ts, target_cond_fp,
                ),
            )
        else:
            db.execute(
                """INSERT INTO v2_responses
                   (id, project_id, document_id, title, issuing_discipline, referenced_drawing, referenced_revision,
                    response_text, classification, extracted_conditions, target_finding_id, recommended_state,
                    explanation, is_fictional_demo, inference_mode, created_at)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    resp_id, project_id, title, discipline, parsed["referenced_drawing"], parsed["referenced_revision"],
                    text, parsed["classification"], json.dumps(parsed["extracted_conditions"]), body.target_finding_id,
                    parsed["recommended_state"], parsed["explanation"], parsed["inference_mode"], ts,
                ),
            )

        # Update finding state (NEVER auto-close to resolved_by_engineer and NEVER resurrect terminal superseded/archived findings!)
        created_task = None
        if body.target_finding_id and target_f_status not in ("superseded", "archived"):
            frow = db.execute("SELECT payload, verification_status FROM v2_findings WHERE project_id=? AND id=?", (project_id, body.target_finding_id)).fetchone()
            if frow:
                fp = json.loads(frow[0])
                fp["verification_status"] = parsed["recommended_state"]
                fp["linked_response_id"] = resp_id
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status=?, linked_response_id=?, updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(fp), parsed["recommended_state"], resp_id, ts, project_id, body.target_finding_id),
                )
                if parsed["classification"] == "conditional_response":
                    req_ev = "; ".join(parsed["extracted_conditions"]) or "Updated supporting drawing required"
                    draft_res = draft_clarification_message(fp, req_ev)
                    tid = f"TSK-{uuid.uuid4().hex[:8]}"
                    db.execute(
                        """INSERT INTO v2_tasks
                           (id, project_id, finding_id, title, discipline, description, status,
                            required_evidence, draft_request, assigned_role, linked_document_ids, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, 'awaiting_corrected_document', ?, ?, ?, '[]', ?, ?)""",
                        (tid, project_id, body.target_finding_id, f"Outstanding condition: {req_ev[:60]}", fp.get("discipline", discipline), parsed["explanation"], req_ev, draft_res["draft"], f"{fp.get('discipline', discipline)} lead", ts, ts),
                    )
                    created_task = tid

        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'response_interpreted', 'plotline_agent', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, f"{title} classified as {parsed['classification']} → {parsed['recommended_state']}.", json.dumps({"response_id": resp_id, "finding_id": body.target_finding_id}), ts),
        )
        return {
            "id": resp_id,
            "title": title,
            "classification": parsed["classification"],
            "recommended_state": parsed["recommended_state"],
            "extracted_conditions": parsed["extracted_conditions"],
            "explanation": parsed["explanation"],
            "prompt_injection_flagged": parsed["prompt_injection_flagged"],
            "created_task_id": created_task,
            "inference_mode": parsed["inference_mode"],
        }


@router.get("/projects/{project_id}/responses")
def list_responses(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        rows = db.execute("SELECT * FROM v2_responses WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        return [{**dict(r), "extracted_conditions": json.loads(r["extracted_conditions"] or "[]")} for r in rows]


class ConfirmFindingBody(BaseModel):
    status: Literal["resolved_by_engineer", "reopened"]
    resolution_type: Literal["evidence_backed", "engineer_override"] = "evidence_backed"
    engineer_note: str = Field(min_length=1, max_length=2000)
    override_reason: str | None = Field(default=None, max_length=1000)
    confirmed: bool = False
    linked_response_id: str | None = None


@router.patch("/projects/{project_id}/findings/{finding_id}/confirm")
def confirm_finding(project_id: str, finding_id: str, body: ConfirmFindingBody):
    note = (body.engineer_note or "").strip()
    if len(note) < 8:
        raise HTTPException(422, "Provide a non-whitespace review note (at least 8 characters).")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        proj = _require_project(db, project_id)
        row = db.execute("SELECT payload, verification_status, linked_response_id FROM v2_findings WHERE project_id=? AND id=?", (project_id, finding_id)).fetchone()
        if not row:
            raise HTTPException(404, "Finding not found.")
        current_status = row[1]
        payload = json.loads(row[0])
        existing_resp_id = row[2] or payload.get("linked_response_id")
        target_resp_id = body.linked_response_id or existing_resp_id

        # Enforce strict state-transition policy (blocks terminal superseded/archived & repeated confirms!)
        trans_ok, trans_err = validate_finding_transition(current_status, body.status)
        if not trans_ok:
            raise HTTPException(409, trans_err)

        # Enforce underlying condition lifecycle for BOTH evidence_backed AND engineer_override
        cond_id = payload.get("condition_id")
        if cond_id and body.status == "resolved_by_engineer":
            c_vstate, _, _ = get_condition_state_and_fingerprint(db, project_id, cond_id)
            if c_vstate in ("rejected", "superseded", "invalidated", "missing"):
                raise HTTPException(
                    409,
                    f"Underlying condition '{cond_id}' is '{c_vstate}'. Findings tied to inactive conditions cannot be resolved or overridden; reinstate the condition first.",
                )
            if c_vstate != "verified":
                raise HTTPException(
                    422,
                    f"Underlying condition '{cond_id}' has state '{c_vstate}'. Verify the condition before resolving its finding.",
                )

        if body.status == "resolved_by_engineer":
            if not body.confirmed:
                raise HTTPException(422, "Explicit engineer confirmation is required to resolve a finding.")
            if body.resolution_type == "engineer_override":
                ov_reason = (body.override_reason or "").strip()
                if len(ov_reason) < 12:
                    raise HTTPException(422, "Engineer override requires an explicit override_reason (at least 12 characters).")
                payload["resolution_type"] = "engineer_override"
                payload["override_reason"] = ov_reason
            else:
                elig = evaluate_resolution_eligibility(
                    db, project_id, finding_id, response_id=target_resp_id, note=note, require_note=True
                )
                if not elig["eligible_for_evidence_backed_resolution"]:
                    raise HTTPException(
                        422,
                        f"Evidence-backed resolution ineligible: {'; '.join(elig['blocking_reasons'])}. Use engineer_override with explicit reason if overriding.",
                    )
                payload["resolution_type"] = "evidence_backed"
                payload["resolved_fingerprint"] = payload.get("evidence_fingerprint")

        ts = _now()
        prior_res = list(payload.get("prior_resolutions", []))
        if body.status == "reopened" and row[1] == "resolved_by_engineer":
            prior_res.append({"reopened_at": ts, "previous_note": payload.get("engineer_note"), "reason": note})
        payload["prior_resolutions"] = prior_res
        payload["verification_status"] = body.status
        payload["engineer_note"] = note
        if target_resp_id:
            payload["linked_response_id"] = target_resp_id
        payload["updated_at"] = ts
        db.execute(
            "UPDATE v2_findings SET payload=?, verification_status=?, engineer_note=?, linked_response_id=?, updated_at=? WHERE project_id=? AND id=?",
            (json.dumps(payload), body.status, note, target_resp_id, ts, project_id, finding_id),
        )
        if body.status == "resolved_by_engineer":
            db.execute("UPDATE v2_tasks SET status='resolved_by_engineer', updated_at=? WHERE project_id=? AND finding_id=?", (ts, project_id, finding_id))
        event_detail = (
            f"{finding_id} ({body.resolution_type}): {note}"
            if body.status == "resolved_by_engineer"
            else f"{finding_id} reopened: {note}"
        )
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, ?, 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, project_id, "finding_confirmed" if body.status == "resolved_by_engineer" else "finding_reopened", event_detail, json.dumps({"finding_id": finding_id, "status": body.status, "resolution_type": body.resolution_type}), ts),
        )
        return {"ok": True, "finding_id": finding_id, "status": body.status, "resolution_type": body.resolution_type}


# --- AI Provider Health ---

@router.get("/ai/health")
def ai_provider_health():
    from .ai_provider import check_provider_health
    return check_provider_health()


# --- Custom V2 Project & Upload Workflow (Phase 10) ---

class CustomProjectBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    location: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=500)
    plot_width_m: float = Field(default=60.0, gt=5.0, le=500.0)
    plot_depth_m: float = Field(default=45.0, gt=5.0, le=500.0)


@router.post("/projects/custom", status_code=201)
def create_custom_project(body: CustomProjectBody):
    pid = f"CUSTOM-{uuid.uuid4().hex[:8].upper()}"
    ts = _now()
    with _db() as db:
        db.execute(
            """INSERT INTO v2_projects
               (id, name, location, description, active_revision_id, is_demo, is_synthetic,
                coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at)
               VALUES (?, ?, ?, ?, '', 0, 0, 'LOCAL_PLOT_METRES', 'metres', ?, ?, ?, 'setup_required', ?, ?)""",
            (pid, body.name.strip(), body.location.strip(), body.description.strip(), body.plot_width_m, body.plot_depth_m, json.dumps({"input_mode": "unsupported_manual_review"}), ts, ts),
        )
        db.execute(
            """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
               VALUES (?, ?, 'custom_project_created', 'engineer', ?, ?, ?)""",
            (uuid.uuid4().hex, pid, f"Created project '{body.name.strip()}'.", json.dumps({"project_id": pid}), ts),
        )
    return {"id": pid, "name": body.name.strip(), "setup_status": "setup_required", "input_mode": "unsupported_manual_review"}


class ValidateGeometryBody(BaseModel):
    site_geometry: dict[str, Any]


@router.post("/projects/{project_id}/validate-geometry")
def validate_project_geometry(project_id: str, body: ValidateGeometryBody):
    with _db() as db:
        _require_project(db, project_id)
    return _validate_site_geometry_payload(body.site_geometry)


class UploadGeometryBody(BaseModel):
    revision_code: str = Field(min_length=1, max_length=24)
    stated_description: str = Field(default="", max_length=500)
    input_mode: Literal["imported_structured_geometry", "extracted_vector_geometry", "engineer_confirmed_geometry", "unsupported_manual_review"] = "imported_structured_geometry"
    save_as_draft: bool = False
    site_geometry: dict[str, Any]


@router.post("/projects/{project_id}/upload-revision", status_code=201)
def upload_custom_revision(project_id: str, body: UploadGeometryBody):
    validation = _validate_site_geometry_payload(body.site_geometry)
    if not body.save_as_draft and (not validation["calibration_valid"] or validation["plot_boundary_status"] != "valid" or validation["invalid_layers"]):
        raise HTTPException(
            422,
            f"Invalid site geometry — cannot establish engineering revision: {'; '.join(validation['errors'])}",
        )
    with _db_write() as db:
        proj = _require_project(db, project_id)
        parent_id = proj["active_revision_id"] or None
        ts = _now()
        rev_id = body.revision_code.strip().upper()
        existing = db.execute("SELECT id, is_baseline FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
        if existing:
            raise HTTPException(409, f"Revision '{rev_id}' already exists and is immutable. Use a unique revision identifier.")
        if parent_id and parent_id == rev_id:
            raise HTTPException(422, "A revision cannot be its own parent.")

        # DRAFT ISOLATION: never replace active_revision_id, baseline, or persist production findings!
        from .revision_service import (
            assert_project_revision_invariants,
            demote_current_active_revisions,
            get_active_revision_fingerprint,
        )

        if body.save_as_draft:
            base_act_id, base_fp = get_active_revision_fingerprint(db, project_id)
            d_state = "draft" if validation["valid"] else "validation_failed"
            db.execute(
                """INSERT INTO v2_revisions
                   (id, project_id, revision_code, label, stated_description, parent_revision_id,
                    is_baseline, is_active, lifecycle_state, validation_summary, base_active_revision_id, base_evidence_fingerprint, site_geometry, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?)""",
                (rev_id, project_id, rev_id, f"Draft {rev_id} ({d_state})", body.stated_description, parent_id, d_state, json.dumps(validation), base_act_id, base_fp, json.dumps(body.site_geometry), ts),
            )
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'draft_saved', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Saved isolated draft '{rev_id}' ({d_state}); active revision unchanged.", json.dumps({"revision_id": rev_id, "lifecycle_state": d_state, "base_active_revision_id": base_act_id}), ts),
            )
            imp = evaluate_community_impact(body.site_geometry)
            dna = evaluate_conditions_for_revision(db, project_id, rev_id, body.site_geometry, persist=False)
            return {
                "revision_id": rev_id,
                "is_baseline": False,
                "is_draft": True,
                "lifecycle_state": d_state,
                "active_revision_id": proj["active_revision_id"] or None,
                "base_active_revision_id": base_act_id or None,
                "provisional_preview": True,
                "validation": validation,
                "input_mode": body.input_mode,
                "community_impact": imp,
                "approval_dna": dna,
            }

        has_baseline = db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND is_baseline=1 AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived') LIMIT 1", (project_id,)).fetchone() is not None
        is_first_baseline = 0 if (has_baseline or not validation["valid"]) else 1
        demote_current_active_revisions(db, project_id)
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, validation_summary, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'active', ?, ?, ?)""",
            (rev_id, project_id, rev_id, f"Revision {rev_id} ({body.input_mode})", body.stated_description, parent_id, is_first_baseline, json.dumps(validation), json.dumps(body.site_geometry), ts),
        )
        if is_first_baseline:
            db.execute("UPDATE v2_projects SET active_revision_id=?, setup_status='ready', updated_at=? WHERE id=?", (rev_id, ts, project_id))
        else:
            db.execute("UPDATE v2_projects SET active_revision_id=?, updated_at=? WHERE id=?", (rev_id, ts, project_id))
        assert_project_revision_invariants(db, project_id)
        imp = evaluate_community_impact(body.site_geometry)
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, body.site_geometry, persist=True)
        return {"revision_id": rev_id, "is_baseline": bool(is_first_baseline), "is_draft": False, "lifecycle_state": "active", "validation": validation, "input_mode": body.input_mode, "community_impact": imp, "approval_dna": dna}


# --- Supported Vector PDF Ingestion (Plotline M14) ---

@router.post("/projects/{project_id}/pdf/extract")
async def extract_pdf_revision(
    project_id: str,
    file: UploadFile = File(...),
    page_number: int = Form(1),
    calibration_override_json: str = Form(""),
    role_overrides_json: str = Form(""),
    coordinate_reference: str = Form("LOCAL_PLOT_METRES"),
):
    """Upload a supported vector engineering PDF and extract calibrated geometry preview without mutating active state."""
    from .pdf_vector_extractor import extract_vector_pdf_geometry

    with _db() as db:
        _require_project(db, project_id)

    raw_bytes = await file.read()
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(413, "PDF exceeds 25 MB limit.")

    try:
        cal_ovr = json.loads(calibration_override_json) if calibration_override_json.strip() else None
    except Exception:
        raise HTTPException(422, "Invalid calibration_override_json.")
    try:
        role_ovr = json.loads(role_overrides_json) if role_overrides_json.strip() else None
    except Exception:
        raise HTTPException(422, "Invalid role_overrides_json.")

    upload_id = f"UPL-{uuid.uuid4().hex[:10].upper()}"
    up_dir = _data_dir() / "uploads" / project_id
    up_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "drawing.pdf").name
    stored_path = up_dir / f"{upload_id}.pdf"
    stored_path.write_bytes(raw_bytes)
    (up_dir / f"{upload_id}.meta.json").write_text(
        json.dumps({"upload_id": upload_id, "filename": safe_name, "size_bytes": len(raw_bytes)}),
        encoding="utf-8",
    )

    extraction = extract_vector_pdf_geometry(
        raw_bytes,
        page_number=page_number,
        calibration_override=cal_ovr,
        role_overrides=role_ovr,
        coordinate_reference=coordinate_reference.strip() or "LOCAL_PLOT_METRES",
    )
    return {
        "upload_id": upload_id,
        "filename": safe_name,
        **extraction,
    }


class CommitPdfRevisionBody(BaseModel):
    upload_id: str = Field(min_length=4, max_length=40)
    revision_code: str = Field(min_length=1, max_length=24)
    stated_description: str = Field(default="", max_length=500)
    drawing_id: str = Field(default="A-101", max_length=32)
    page_number: int = Field(default=1, ge=1, le=50)
    save_as_draft: bool = False
    confirmed_by_engineer: bool = False
    calibration_override: dict[str, Any] | None = None
    role_overrides: dict[str, str] | None = None
    coordinate_reference: str = Field(default="LOCAL_PLOT_METRES", max_length=64)


@router.post("/projects/{project_id}/pdf/commit-revision", status_code=201)
def commit_pdf_revision(project_id: str, body: CommitPdfRevisionBody):
    """Commit a previously extracted vector PDF as a baseline, revision, or isolated draft."""
    from .pdf_vector_extractor import SINGLETON_ROLES, extract_vector_pdf_geometry
    from .revision_service import (
        assert_project_revision_invariants,
        demote_current_active_revisions,
        get_active_revision_fingerprint,
    )

    # Reject duplicate singleton role assignments in explicit engineer overrides.
    if body.role_overrides:
        seen_singletons: dict[str, str] = {}
        for oid, r_name in body.role_overrides.items():
            if r_name in SINGLETON_ROLES:
                if r_name in seen_singletons:
                    raise HTTPException(
                        422,
                        f"Conflicting duplicate role assignment: '{r_name}' assigned to both '{seen_singletons[r_name]}' and '{oid}'.",
                    )
                seen_singletons[r_name] = oid

    if not re.fullmatch(r"UPL-[A-F0-9]{6,16}", body.upload_id.strip().upper()):
        raise HTTPException(422, "Invalid upload_id format.")
    up_id = body.upload_id.strip().upper()
    up_dir = _data_dir() / "uploads" / project_id
    pdf_path = up_dir / f"{up_id}.pdf"
    if not pdf_path.is_file():
        raise HTTPException(404, f"Uploaded PDF '{up_id}' not found for project '{project_id}'.")
    meta_path = up_dir / f"{up_id}.meta.json"
    orig_name = json.loads(meta_path.read_text(encoding="utf-8")).get("filename", f"{up_id}.pdf") if meta_path.is_file() else f"{up_id}.pdf"
    raw_bytes = pdf_path.read_bytes()

    extraction = extract_vector_pdf_geometry(
        raw_bytes,
        page_number=body.page_number,
        calibration_override=body.calibration_override,
        role_overrides=body.role_overrides,
        coordinate_reference=body.coordinate_reference.strip() or "LOCAL_PLOT_METRES",
    )
    if not body.save_as_draft:
        if not extraction.get("calibration_confirmed") or not extraction.get("site_geometry"):
            raise HTTPException(
                422,
                f"PDF extraction requires calibration or manual review before committing: {'; '.join(extraction.get('warnings') or extraction.get('errors') or ['uncalibrated'])}",
            )
        crit_amb = extraction.get("critical_ambiguities") or []
        if crit_amb:
            raise HTTPException(
                422,
                f"Unresolved critical element ambiguity ({', '.join(crit_amb)}). Explicitly assign or confirm these roles before activating revision.",
            )

    site_geom = extraction.get("site_geometry") or {
        "coordinate_reference": body.coordinate_reference.strip() or "LOCAL_PLOT_METRES",
        "units": "metres",
        "input_mode": "unsupported_manual_review",
    }
    input_mode = "engineer_confirmed_geometry" if (body.confirmed_by_engineer or body.role_overrides or body.calibration_override) else extraction["input_mode"]
    site_geom["input_mode"] = input_mode
    validation = _validate_site_geometry_payload(site_geom)
    if not body.save_as_draft and (not validation["calibration_valid"] or validation["plot_boundary_status"] != "valid" or validation.get("invalid_layers")):
        raise HTTPException(422, f"Extracted geometry failed validation: {'; '.join(validation['errors'])}")

    actual_page_count = int(extraction.get("page_count") or 1)
    actual_has_text = 1 if extraction.get("has_text") else 0
    actual_pages_text = extraction.get("extracted_pages_text") or []
    src_obj_ids = {
        r: (site_geom[r].get("source_object_id") if isinstance(site_geom.get(r), dict) else None)
        for r in (extraction.get("extracted_roles") or [])
    }

    with _db_write() as db:
        proj = _require_project(db, project_id)
        parent_id = proj["active_revision_id"] or None
        ts = _now()
        rev_id = body.revision_code.strip().upper()
        if db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone():
            raise HTTPException(409, f"Revision '{rev_id}' already exists and is immutable.")

        doc_id = f"DOC-PDF-{uuid.uuid4().hex[:8].upper()}"
        db.execute(
            """INSERT OR REPLACE INTO v2_documents
               (id, project_id, revision_id, drawing_id, title, filename, discipline, role, revision_label,
                page_count, extraction_method, has_text, is_fictional_demo, referenced_drawing, referenced_revision,
                file_path, extracted_text, metadata, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'architecture', 'uploaded_vector_pdf', ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)""",
            (
                doc_id,
                project_id,
                rev_id,
                body.drawing_id.strip().upper() or "A-101",
                f"Uploaded Vector PDF — {orig_name}",
                orig_name,
                rev_id,
                actual_page_count,
                input_mode,
                actual_has_text,
                body.drawing_id.strip().upper() or "A-101",
                rev_id,
                str(pdf_path),
                json.dumps(actual_pages_text),
                json.dumps({
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "upload_id": up_id,
                    "selected_page": body.page_number,
                    "calibration": extraction.get("calibration"),
                    "extracted_roles": extraction.get("extracted_roles") or [],
                    "source_object_ids": src_obj_ids,
                    "plot_boundary_confidence": extraction.get("plot_boundary_confidence"),
                    "text_blocks": (extraction.get("text_blocks") or [])[:80],
                    "input_mode": input_mode,
                }),
                ts,
            ),
        )

        if body.save_as_draft:
            base_act_id, base_fp = get_active_revision_fingerprint(db, project_id)
            d_state = "draft" if validation["valid"] else "validation_failed"
            db.execute(
                """INSERT INTO v2_revisions
                   (id, project_id, revision_code, label, stated_description, parent_revision_id,
                    is_baseline, is_active, lifecycle_state, validation_summary, base_active_revision_id, base_evidence_fingerprint, site_geometry, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?)""",
                (rev_id, project_id, rev_id, f"Draft {rev_id} ({input_mode})", body.stated_description, parent_id, d_state, json.dumps(validation), base_act_id, base_fp, json.dumps(site_geom), ts),
            )
            return {
                "revision_id": rev_id,
                "document_id": doc_id,
                "is_baseline": False,
                "is_draft": True,
                "input_mode": input_mode,
                "calibration": extraction.get("calibration"),
                "validation": validation,
                "extraction_warnings": extraction.get("warnings") or [],
            }

        has_baseline = db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND is_baseline=1 AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived') LIMIT 1", (project_id,)).fetchone() is not None
        is_first_baseline = 0 if has_baseline else 1
        demote_current_active_revisions(db, project_id)
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, validation_summary, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'active', ?, ?, ?)""",
            (rev_id, project_id, rev_id, f"Revision {rev_id} ({input_mode})", body.stated_description, parent_id, is_first_baseline, json.dumps(validation), json.dumps(site_geom), ts),
        )
        db.execute(
            "UPDATE v2_projects SET active_revision_id=?, setup_status='ready', updated_at=? WHERE id=?",
            (rev_id, ts, project_id),
        )
        assert_project_revision_invariants(db, project_id)
        imp = evaluate_community_impact(site_geom)
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, site_geom, persist=True)
        return {
            "revision_id": rev_id,
            "document_id": doc_id,
            "is_baseline": bool(is_first_baseline),
            "is_draft": False,
            "input_mode": input_mode,
            "calibration": extraction.get("calibration"),
            "extracted_roles": extraction.get("extracted_roles") or [],
            "validation": validation,
            "extraction_warnings": extraction.get("warnings") or [],
            "community_impact": imp,
            "approval_dna": dna,
        }


# --- Draft Preview, Edit, Promote & Discard ---

@router.get("/projects/{project_id}/revisions/{rev_id}/preview")
def preview_revision(project_id: str, rev_id: str):
    """Non-mutating provisional preview of any draft or committed revision."""
    with _db() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(geom)
        return {
            "revision_id": rev_id,
            "lifecycle_state": rev["lifecycle_state"],
            "provisional_preview": True,
            "validation": val,
            "community_impact": evaluate_community_impact(geom),
            "approval_dna": evaluate_conditions_for_revision(db, project_id, rev_id, geom, persist=False),
        }


class PatchDraftBody(BaseModel):
    stated_description: str | None = None
    site_geometry: dict[str, Any] | None = None


@router.patch("/projects/{project_id}/revisions/{rev_id}")
def patch_draft_revision(project_id: str, rev_id: str, body: PatchDraftBody):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        lstate = rev["lifecycle_state"]
        if lstate not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Cannot modify committed revision '{rev_id}' (lifecycle_state='{lstate}').")
        geom = body.site_geometry if body.site_geometry is not None else json.loads(rev["site_geometry"] or "{}")
        desc = body.stated_description if body.stated_description is not None else rev["stated_description"]
        val = _validate_site_geometry_payload(geom)
        new_lstate = "draft" if val["valid"] else "validation_failed"
        cur = db.execute(
            """UPDATE v2_revisions
               SET stated_description=?, site_geometry=?, lifecycle_state=?, validation_summary=?, label=?
               WHERE project_id=? AND id=? AND lifecycle_state IN ('draft', 'validation_failed', 'validated')""",
            (desc, json.dumps(geom), new_lstate, json.dumps(val), f"Draft {rev_id} ({new_lstate})", project_id, rev_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, f"Draft revision '{rev_id}' changed concurrently and is no longer editable.")
        return {"revision_id": rev_id, "lifecycle_state": new_lstate, "validation": val}


class PromoteDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: bool = False
    force_reconcile: bool = False
    expected_active_revision_id: str | None = None
    expected_active_fingerprint: str | None = None
    expected_draft_revision_id: str | None = None
    expected_draft_fingerprint: str | None = None
    expected_reconciliation_fingerprint: str | None = None
    conflict_resolutions: dict[str, str] | None = None
    replace_all_from_draft: bool = False


class ReconcilePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflict_resolutions: dict[str, str] | None = None
    replace_all_from_draft: bool = False


def _run_reconcile_preview(
    project_id: str,
    rev_id: str,
    conflict_resolutions: dict[str, str] | None = None,
    replace_all_from_draft: bool = False,
):
    from .revision_service import build_reconciliation_preview

    with _db() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        if rev["lifecycle_state"] not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Revision '{rev_id}' is not a draft (lifecycle_state='{rev['lifecycle_state']}').")
        prev = build_reconciliation_preview(
            db,
            project_id,
            rev,
            conflict_resolutions=conflict_resolutions,
            replace_all_from_draft=replace_all_from_draft,
        )
        merged = prev.get("merged_geometry")
        val = _validate_site_geometry_payload(merged) if isinstance(merged, dict) else {"valid": False, "errors": [prev.get("reason") or "Merge unavailable"]}
        imp = evaluate_community_impact(merged) if isinstance(merged, dict) and val.get("valid") else None
        return {**prev, "validation": val, "community_impact": imp}


@router.get("/projects/{project_id}/revisions/{rev_id}/reconcile-preview")
def reconcile_draft_preview(project_id: str, rev_id: str):
    """Return a non-mutating 3-way reconciliation preview for a draft revision."""
    return _run_reconcile_preview(project_id, rev_id)


@router.post("/projects/{project_id}/revisions/{rev_id}/reconcile-preview")
def reconcile_draft_preview_with_choices(project_id: str, rev_id: str, body: ReconcilePreviewBody):
    """Return a non-mutating reconciliation preview bound to exact conflict choices and mode."""
    return _run_reconcile_preview(
        project_id,
        rev_id,
        conflict_resolutions=body.conflict_resolutions,
        replace_all_from_draft=body.replace_all_from_draft,
    )


@router.post("/projects/{project_id}/revisions/{rev_id}/promote")
def promote_draft_revision(project_id: str, rev_id: str, body: PromoteDraftBody):
    from .revision_service import RevisionLifecycleError, StaleDraftConflictError, promote_draft_revision_tx

    if not body.confirmed:
        raise HTTPException(422, "Explicit confirmation is required to promote a draft revision.")
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        lstate = rev["lifecycle_state"]
        if lstate not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Revision '{rev_id}' is not a promotable draft (lifecycle_state='{lstate}').")
        geom = json.loads(rev["site_geometry"] or "{}")
        val = _validate_site_geometry_payload(geom)
        if not val["calibration_valid"] or val["plot_boundary_status"] != "valid" or val["invalid_layers"]:
            raise HTTPException(422, f"Cannot promote invalid draft '{rev_id}': {'; '.join(val['errors'])}")
        has_baseline = db.execute("SELECT 1 FROM v2_revisions WHERE project_id=? AND is_baseline=1 AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived') LIMIT 1", (project_id,)).fetchone() is not None
        is_first_baseline = not has_baseline
        try:
            prom_res = promote_draft_revision_tx(
                db,
                project_id,
                rev,
                val,
                is_first_baseline=is_first_baseline,
                force_reconcile=body.force_reconcile,
                expected_active_revision_id=body.expected_active_revision_id,
                expected_active_fingerprint=body.expected_active_fingerprint,
                expected_draft_revision_id=body.expected_draft_revision_id,
                expected_draft_fingerprint=body.expected_draft_fingerprint,
                expected_reconciliation_fingerprint=body.expected_reconciliation_fingerprint,
                conflict_resolutions=body.conflict_resolutions,
                replace_all_from_draft=body.replace_all_from_draft,
                validate_fn=_validate_site_geometry_payload,
            )
        except StaleDraftConflictError as exc:
            raise HTTPException(409, str(exc))
        except RevisionLifecycleError as exc:
            raise HTTPException(422, str(exc))
        ts = _now()
        merged_geom = prom_res.get("merged_geometry", geom)
        db.execute("UPDATE v2_revisions SET label=? WHERE project_id=? AND id=?", (f"Revision {rev_id} (promoted)", project_id, rev_id))
        if prom_res["reconciled"]:
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'draft_reconciled_and_promoted', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Reconciled and promoted stale draft '{rev_id}' onto '{prom_res['staleness']['current_active_revision_id']}'.", json.dumps(prom_res["reconciliation_summary"]), ts),
            )
        dna = evaluate_conditions_for_revision(db, project_id, rev_id, merged_geom, persist=True)
        imp = evaluate_community_impact(merged_geom)
        return {
            "revision_id": rev_id,
            "lifecycle_state": "active",
            "is_baseline": bool(is_first_baseline),
            "reconciled": prom_res["reconciled"],
            "reconciliation_summary": prom_res.get("reconciliation_summary", {}),
            "validation": prom_res.get("validation", val),
            "community_impact": imp,
            "approval_dna": dna,
        }


@router.delete("/projects/{project_id}/revisions/{rev_id}")
def discard_draft_revision(project_id: str, rev_id: str):
    with _db_write() as db:
        _require_project(db, project_id)
        rev = _get_revision(db, project_id, rev_id)
        if rev["lifecycle_state"] not in ("draft", "validation_failed", "validated"):
            raise HTTPException(409, f"Cannot discard committed revision '{rev_id}' (lifecycle_state='{rev['lifecycle_state']}').")
        cur = db.execute(
            """UPDATE v2_revisions SET lifecycle_state='archived', is_active=0
               WHERE project_id=? AND id=? AND lifecycle_state IN ('draft', 'validation_failed', 'validated')""",
            (project_id, rev_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, f"Draft revision '{rev_id}' changed concurrently and could not be discarded.")
        return {"revision_id": rev_id, "lifecycle_state": "archived"}


# --- Project Memory Graph ---

@router.get("/projects/{project_id}/memory")
def get_memory_graph(project_id: str):
    with _db() as db:
        _require_project(db, project_id)
        mg = EngineeringMemoryGraph(db, project_id)
        decisions = [
            {**dict(r), "related_element_ids": json.loads(r["related_element_ids"] or "[]"), "supporting_evidence": json.loads(r["supporting_evidence"] or "[]")}
            for r in db.execute("SELECT * FROM v2_decisions WHERE project_id=? ORDER BY id", (project_id,)).fetchall()
        ]
        return {**mg.export_graph(), "decisions": decisions}


@router.get("/projects/{project_id}/memory/query")
def query_memory(
    project_id: str,
    query_type: Literal["documents_referencing", "decisions_depending_on", "affected_infrastructure", "decision_rationale", "superseded_documents", "previously_resolved_tasks"],
    target_id: str = Query(default="EL-DRIVEWAY"),
):
    with _db() as db:
        _require_project(db, project_id)
        mg = EngineeringMemoryGraph(db, project_id)
        if query_type == "documents_referencing":
            return {"query_type": query_type, "target_id": target_id, "results": mg.documents_referencing(target_id)}
        if query_type == "decisions_depending_on":
            return {"query_type": query_type, "target_id": target_id, "results": mg.decisions_depending_on(target_id)}
        if query_type == "affected_infrastructure":
            return {"query_type": query_type, "target_id": target_id, "results": mg.affected_infrastructure(target_id)}
        if query_type == "decision_rationale":
            return {"query_type": query_type, "target_id": target_id, "results": mg.decision_rationale(target_id)}
        if query_type == "superseded_documents":
            return {"query_type": query_type, "results": mg.superseded_documents()}
        return {"query_type": query_type, "results": mg.previously_resolved_tasks()}


# --- Regulatory References ---

@router.get("/regulatory")
def get_regulatory():
    return list_regulatory_references()


# --- V2 Document File & Page Rendering ---

@router.get("/documents/{doc_id}/file")
def v2_document_file(doc_id: str):
    with _db() as db:
        row = db.execute("SELECT file_path, filename, project_id FROM v2_documents WHERE id=?", (doc_id,)).fetchone()
        if row:
            _require_project(db,row[2])
    if not row or not row[0] or not Path(row[0]).exists():
        raise HTTPException(404, "Document file not found.")
    return FileResponse(row[0], media_type="application/pdf", filename=row[1], content_disposition_type="inline")


@router.get("/documents/{doc_id}/pages/{page}")
def v2_render_page(doc_id: str, page: int):
    with _db() as db:
        row = db.execute("SELECT file_path, page_count, project_id FROM v2_documents WHERE id=?", (doc_id,)).fetchone()
        if row:
            _require_project(db,row[2])
    if not row or not row[0] or not Path(row[0]).exists():
        raise HTTPException(404, "Document not found.")
    if page < 1 or page > row[1]:
        raise HTTPException(404, "Page not found.")
    with pymupdf.open(row[0]) as pdf:
        src = pdf[page - 1]
        scale = min(2.0, 1400 / max(src.rect.width, src.rect.height, 1))
        pix = src.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return Response(pix.tobytes("png"), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# --- PlotBench Endpoints ---

@router.post("/benchmark/run")
def run_benchmark():
    from .plotbench import run_plotbench
    result = run_plotbench(write_files=True)
    with _db() as db:
        db.execute(
            "INSERT INTO v2_benchmark_runs (id, payload, created_at) VALUES (?, ?, ?)",
            (result["run_id"], json.dumps(result), _now()),
        )
    return result


@router.get("/benchmark/latest")
def get_latest_benchmark():
    with _db() as db:
        row = db.execute("SELECT payload FROM v2_benchmark_runs ORDER BY created_at DESC LIMIT 1").fetchone()
    if row:
        return json.loads(row[0])
    # Check file output fallback
    rpath = Path(__file__).resolve().parents[1] / "docs" / "plotbench_results" / "results.json"
    if rpath.exists():
        return json.loads(rpath.read_text(encoding="utf-8"))
    return {"status": "not_run_yet", "message": "Run PlotBench to generate measured evaluation metrics."}


# --- V4: Resolution Eligibility, Editable Conditions & Custom Project Template ---

@router.get("/projects/{project_id}/findings/{finding_id}/eligibility")
def get_finding_eligibility(project_id: str, finding_id: str, response_id: str | None = Query(default=None)):
    with _db() as db:
        _require_project(db, project_id)
        if response_id is None:
            frow = db.execute("SELECT linked_response_id FROM v2_findings WHERE project_id=? AND id=?", (project_id, finding_id)).fetchone()
            response_id = frow[0] if frow else None
        return evaluate_resolution_eligibility(db, project_id, finding_id, response_id=response_id, require_note=False)


class ConditionCreateBody(BaseModel):
    source_document_id: str = "MANUAL"
    source_document_name: str = "Manual Engineering Condition"
    source_page: int = 1
    supporting_text: str = Field(min_length=4, max_length=2000)
    referenced_drawing: str | None = None
    referenced_revision: str | None = None
    condition_type: str = "numeric_min"
    operator: str = ">="
    expected_value: Any = None
    expected_unit: str | None = "metres"
    subject_element_type: str | None = None
    property_key: str | None = None
    verification_state: Literal["unverified_extracted", "verified"] = "unverified_extracted"


@router.post("/projects/{project_id}/conditions", status_code=201)
def create_condition(project_id: str, body: ConditionCreateBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        cid = f"COND-{uuid.uuid4().hex[:8].upper()}"
        ts = _now()
        db.execute(
            """INSERT INTO v2_conditions
               (id, project_id, source_document_id, source_document_name, source_page,
                supporting_text, referenced_drawing, referenced_revision, related_element_ids,
                condition_type, operator, expected_value, observed_value, evidence_status,
                recorded_revision, recorded_at, dependencies, reassessment_history, info_category,
                subject_element_type, property_key, expected_unit, verification_state)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, NULL, 'insufficient_evidence', ?, ?, '[]', '[]', ?, ?, ?, ?, ?)""",
            (
                cid, project_id, body.source_document_id, body.source_document_name, body.source_page,
                body.supporting_text, body.referenced_drawing, body.referenced_revision or proj["active_revision_id"],
                body.condition_type, body.operator, json.dumps(body.expected_value),
                proj["active_revision_id"], ts,
                "explicit_condition" if body.verification_state == "verified" else "ai_inferred",
                body.subject_element_type, body.property_key, body.expected_unit, body.verification_state,
            ),
        )
        return {"id": cid, "project_id": project_id, "verification_state": body.verification_state, "property_key": body.property_key}


class ConditionPatchBody(BaseModel):
    subject_element_type: str | None = None
    property_key: str | None = None
    operator: str | None = None
    expected_value: Any = None
    expected_unit: str | None = None
    referenced_drawing: str | None = None
    verification_state: Literal["unverified_extracted", "pending_review", "verified", "rejected", "superseded", "invalidated"] | None = None


@router.patch("/projects/{project_id}/conditions/{condition_id}")
def patch_condition(project_id: str, condition_id: str, body: ConditionPatchBody):
    with _db() as db:
        _require_project(db, project_id)
        row = db.execute(
            "SELECT id, verification_state FROM v2_conditions WHERE project_id=? AND id=?",
            (project_id, condition_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Condition not found.")
        old_vstate = row[1]
        ts = _now()
        updates: list[str] = []
        params: list[Any] = []
        material_edit = False
        if body.subject_element_type is not None:
            updates.append("subject_element_type=?")
            params.append(body.subject_element_type)
            material_edit = True
        if body.property_key is not None:
            updates.append("property_key=?")
            params.append(body.property_key)
            material_edit = True
        if body.operator is not None:
            updates.append("operator=?")
            params.append(body.operator)
            material_edit = True
        if body.expected_value is not None:
            updates.append("expected_value=?")
            params.append(json.dumps(body.expected_value))
            material_edit = True
        if body.expected_unit is not None:
            updates.append("expected_unit=?")
            params.append(body.expected_unit)
            material_edit = True
        if body.referenced_drawing is not None:
            updates.append("referenced_drawing=?")
            params.append(body.referenced_drawing)
            material_edit = True

        target_vstate = body.verification_state
        if target_vstate is None and material_edit and old_vstate == "verified":
            target_vstate = "pending_review"

        if target_vstate is not None:
            updates.append("verification_state=?")
            params.append(target_vstate)
            if target_vstate == "verified":
                updates.append("info_category=?")
                params.append("explicit_condition")
        if updates:
            params.extend([project_id, condition_id])
            db.execute(f"UPDATE v2_conditions SET {', '.join(updates)} WHERE project_id=? AND id=?", params)

        if target_vstate is not None:
            state={"verified":"Confirmed","pending_review":"Reassessment required","unverified_extracted":"Proposed"}.get(target_vstate,target_vstate.title())
            db.execute("UPDATE project_records SET payload=json_set(payload,'$.status',?), updated_at=? WHERE id=? AND project_id=? AND kind='requirement'",(state,ts,condition_id,project_id))
        # Recompute & persist condition_fingerprint + updated_at on every edit
        _, new_fp, _ = get_condition_state_and_fingerprint(db, project_id, condition_id)
        cond_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()}
        if "condition_fingerprint" in cond_cols:
            db.execute("UPDATE v2_conditions SET condition_fingerprint=?, updated_at=? WHERE project_id=? AND id=?", (new_fp, ts, project_id, condition_id))

        # On material edit, invalidate stale pending confirmations / reopen resolved findings
        if material_edit and target_vstate not in ("rejected", "superseded", "invalidated"):
            ex_f = db.execute(
                "SELECT id, payload, verification_status, engineer_note FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, f"cond:{condition_id}"),
            ).fetchone()
            if ex_f and ex_f[2] not in ("superseded", "archived"):
                ef_id, ef_raw, ef_st, ef_note = ex_f
                ef_p = json.loads(ef_raw or "{}")
                if ef_st == "resolved_by_engineer":
                    pr = list(ef_p.get("prior_resolutions", []))
                    pr.append({"reopened_at": ts, "previous_status": ef_st, "previous_note": ef_note, "reason": f"Material edit to condition {condition_id}."})
                    ef_p["prior_resolutions"] = pr
                    new_fst = "reopened"
                elif ef_st == "awaiting_engineer_confirmation":
                    new_fst = "reassessment_required"
                else:
                    new_fst = ef_st
                ef_p["verification_status"] = new_fst
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status=?, linked_response_id=NULL, updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(ef_p), new_fst, ts, project_id, ef_id),
                )

        if target_vstate in ("rejected", "superseded", "invalidated"):
            ex_f = db.execute(
                "SELECT id, payload, verification_status, engineer_note FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, f"cond:{condition_id}"),
            ).fetchone()
            if ex_f and ex_f[2] != "superseded":
                ef_id, ef_raw, ef_st, ef_note = ex_f
                ef_p = json.loads(ef_raw or "{}")
                pr = list(ef_p.get("prior_resolutions", []))
                if ef_st == "resolved_by_engineer":
                    pr.append({"superseded_at": ts, "previous_status": ef_st, "previous_note": ef_note, "reason": f"Condition {condition_id} marked {target_vstate}."})
                ef_p["prior_resolutions"] = pr
                ef_p["verification_status"] = "superseded"
                ef_p["reason_for_reassessment"] = f"Condition {condition_id} is '{target_vstate}' and no longer active."
                db.execute(
                    "UPDATE v2_findings SET payload=?, verification_status='superseded', updated_at=? WHERE project_id=? AND id=?",
                    (json.dumps(ef_p), ts, project_id, ef_id),
                )
            db.execute(
                """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                   VALUES (?, ?, 'condition_status_changed', 'engineer', ?, ?, ?)""",
                (uuid.uuid4().hex, project_id, f"Condition {condition_id} changed from {old_vstate} to {target_vstate}.", json.dumps({"condition_id": condition_id, "new_state": target_vstate}), ts),
            )
        return {"id": condition_id, "updated": True, "verification_state": target_vstate or old_vstate}


@router.get("/templates/custom-project")
def get_custom_project_template():
    """Return a genuinely angled non-Al-Safa synthetic starter geometry template + sample R02 revision."""
    from .evidence_geometry import construct_frontage_driveway, extract_permitted_frontages

    base_geom: dict[str, Any] = {
        "units": "metres",
        "coordinate_reference": "LOCAL_PLOT_METRES",
        "plot_boundary": {"type": "Polygon", "coordinates": [[[100, 50], [180, 66], [180, 115], [100, 105], [100, 50]]]},
        "public_pavement": {"type": "Polygon", "coordinates": [[[100, 45], [180, 61], [180, 66], [100, 50], [100, 45]]]},
        "permitted_frontages": [
            {"id": "FRT-AQ-ANGLED", "associated_road": "Al Quoz Clinic Street (Angled)", "geometry": {"type": "LineString", "coordinates": [[100, 50], [180, 66]]}, "setback_m": 2.0}
        ],
        "water_corridor": {"type": "Polygon", "coordinates": [[[132, 48], [136, 48], [136, 74], [132, 74], [132, 48]]]},
        "electrical_corridor": {"type": "Polygon", "coordinates": [[[162, 54], [166, 54], [166, 80], [162, 80], [162, 54]]]},
        "emergency_corridor": {"type": "Polygon", "coordinates": [[[146, 58], [154, 58], [154, 96], [146, 96], [146, 58]]]},
        "accessible_route_branch": {"type": "Polygon", "coordinates": [[[122, 50], [125, 50], [125, 70], [122, 70], [122, 50]]], "width_m": 3.0},
        "pedestrian_entrance": {"type": "Point", "coordinates": [123.5, 70.0]},
        "pedestrian_route_main": {"type": "LineString", "coordinates": [[100, 50], [180, 66]], "width_m": 2.4},
        "pedestrian_crossing": {"type": "Polygon", "coordinates": [[[121, 46], [126, 46], [126, 51], [121, 51], [121, 46]]]},
    }
    frts = extract_permitted_frontages(base_geom)["frontages"]
    dv_r01 = construct_frontage_driveway(frts[0], distance_along_m=14.0, width_m=6.0, depth_in=14.0, depth_out=2.0)
    dv_r02 = construct_frontage_driveway(frts[0], distance_along_m=36.0, width_m=6.0, depth_in=14.0, depth_out=2.0)
    r01_geom = {**base_geom, "driveway": dv_r01}
    r02_geom = {**base_geom, "driveway": dv_r02}
    return {
        "name": "Al Quoz Mobility & Clinic Hub (Fictional Template)",
        "location": "Al Quoz, Dubai (Synthetic)",
        "description": "Community clinic and mobility hub with genuinely angled southern frontage and separate accessible drop-off.",
        "revision_code": "R01",
        "site_geometry": r01_geom,
        "sample_revision": {
            "revision_code": "R02",
            "stated_description": "Minor clinic reception signage update.",
            "site_geometry": r02_geom,
        },
    }

class ProjectEdit(BaseModel):
    name: str = Field(min_length=2,max_length=120)
    location: str = Field(default="",max_length=120)
    state: str = "active"
    confirmation: str = ""


@router.patch("/projects/{project_id}/details")
def edit_project(project_id: str, body: ProjectEdit):
    with _db_write() as db:
        project = _require_project(db, project_id)
        if body.state not in ("active","archived","deleted") or len(body.name.strip()) < 2:
            raise HTTPException(422,"Check project name and status.")
        if body.state == "deleted" and body.confirmation != project["name"]:
            raise HTTPException(409,"Type the current project name to confirm.")
        db.execute("INSERT OR REPLACE INTO project_visibility VALUES (?,?)",(project_id,body.state))
        db.execute("UPDATE v2_projects SET name=?,location=?,updated_at=? WHERE id=?",(body.name.strip(),body.location.strip(),_now(),project_id))
        db.execute("INSERT INTO v2_audit_events (id,project_id,event_type,actor,detail,metadata,created_at) VALUES (?,?,?,'engineer',?,'{}',?)",(uuid.uuid4().hex,project_id,"project_updated",body.name+" / "+body.state,_now()))
    return {"ok":True}


@router.get("/projects/{project_id}/activity")
def project_activity(project_id: str, search: str = "", offset: int = Query(0,ge=0)):
    with _db() as db:
        _require_project(db,project_id)
        return [{**dict(row),"metadata":json.loads(row["metadata"] or "{}")} for row in db.execute(
            """SELECT * FROM v2_audit_events WHERE project_id=? AND instr(lower(detail || ' ' || event_type || ' ' || actor),lower(?))>0
               ORDER BY created_at DESC,rowid DESC LIMIT 51 OFFSET ?""",(project_id,search.strip(),offset))]


@router.get("/projects/{project_id}/records")
def project_records(project_id: str, kind: str):
    with _db() as db:
        _require_project(db,project_id)
        return [dict(r) | {"payload":json.loads(r["payload"])} for r in db.execute("SELECT * FROM project_records WHERE project_id=? AND kind=? ORDER BY updated_at DESC",(project_id,kind))]


@router.post("/projects/{project_id}/records/{kind}")
def save_record(project_id: str, kind: str, body: dict[str,Any]):
    if kind not in ("issue","requirement","drawing") or not str(body.get("title","")).strip():
        raise HTTPException(422,"A record type and title are required.")
    with _db_write() as db:
        project = _require_project(db,project_id)
        rid = body.pop("id",None)
        if rid and not db.execute("SELECT 1 FROM project_records WHERE id=? AND project_id=? AND kind=?",(rid,project_id,kind)).fetchone():
            raise HTTPException(404,"Record unavailable.")
        if kind=="issue" and body.get("requirementId") and not db.execute("SELECT 1 FROM project_records WHERE id=? AND project_id=? AND kind='requirement'",(body["requirementId"],project_id)).fetchone():
            raise HTTPException(422,"Select a requirement from this project.")
        if kind=="issue":
            old=db.execute("SELECT payload FROM project_records WHERE id=? AND project_id=?",(rid,project_id)).fetchone()
            previous=json.loads(old[0]) if old else {}
            thread=previous.get("thread",[])
            if not thread and previous.get("comments"):
                thread=[{"text":previous["comments"],"at":None}]
            comment=str(body.pop("comments","")).strip()
            if comment:
                thread.append({"text":comment,"at":_now()})
            body["thread"]=thread
            body["comments"]=" | ".join(entry["text"] for entry in thread)
        if body.get("status")=="Resolved" and not str(body.get("evidence","")).strip():
            raise HTTPException(422,"Provide resolution evidence.")
        rid = rid or uuid.uuid4().hex
        ts = _now()
        if body.get("status") in ("Resolved","Confirmed"):
            body["revision"]=project["active_revision_id"]
        body.setdefault("revision",project["active_revision_id"])
        source=body.get("attachment") or "MANUAL"
        if source!="MANUAL":
            doc=db.execute("SELECT filename,page_count FROM v2_documents WHERE id=? AND project_id=? AND role='supporting'",(source,project_id)).fetchone()
            if not doc:
                raise HTTPException(404,"Evidence unavailable.")
            body["document"]=doc["filename"]
            if kind=="requirement" and str(body.get("page") or 1).isdecimal() and int(body.get("page") or 1)>doc["page_count"]:
                raise HTTPException(422,"Page exceeds document length.")
        if kind=="requirement":
            page=str(body.get("page") or "1")
            if not page.isdecimal() or not 1<=int(page)<=200:
                raise HTTPException(422,"Choose a page from 1 to 200.")
            verified=body.get("status")=="Confirmed"
            state="verified" if verified else "pending_review"
            values=(body.get("document") or "Manual requirement",int(page),str(body["title"])+" "+str(body.get("description","")),body.get("element"),state)
            existing=db.execute("SELECT id FROM v2_conditions WHERE id=? AND project_id=?",(rid,project_id)).fetchone()
            if existing:
                db.execute("UPDATE v2_conditions SET source_document_id=?,source_document_name=?,source_page=?,supporting_text=?,subject_element_type=?,verification_state=?,evidence_status='insufficient_evidence' WHERE id=? AND project_id=?",(source,*values,rid,project_id))
            else:
                db.execute("""INSERT INTO v2_conditions
                (id,project_id,source_document_id,source_document_name,source_page,supporting_text,subject_element_type,verification_state,
                related_element_ids,condition_type,operator,expected_value,evidence_status,recorded_revision,recorded_at,dependencies,reassessment_history,info_category)
                VALUES (?,?,?,?,?,?,?,?,'[]','manual_review','review','null','insufficient_evidence',?,?,'[]','[]','explicit_condition')""",
                (rid,project_id,source,*values,project["active_revision_id"],ts))
        payload = json.dumps(body,allow_nan=False)
        if len(payload)>16000000:
            raise HTTPException(413,"Record exceeds 16 MB.")
        db.execute("INSERT OR REPLACE INTO project_records VALUES (?,?,?,?,?)",(rid,project_id,kind,payload,ts))
        db.execute("UPDATE v2_projects SET updated_at=? WHERE id=?",(ts,project_id))
        db.execute("INSERT INTO v2_audit_events (id,project_id,event_type,actor,detail,metadata,created_at) VALUES (?,?,?,'engineer',?,?,?)",(uuid.uuid4().hex,project_id,kind+"_updated",str(body["title"])[:200],json.dumps({"record":rid,"status":body.get("status"),"revision_id":body.get("revision"),"document_id":body.get("attachment")}),ts))
    return {"id":rid}

class SheetPair(BaseModel):
    baseline: str
    current: str
    hide_text: bool = True
    margin: int = Field(default=0, ge=0, le=40)
    side: Literal["right", "bottom"] = "right"
    use_saved: bool = True


@router.post("/projects/{project_id}/sheet-review")
def sheet_review(project_id: str, pair: SheetPair):
    from .sheet_review import compare, decode
    if pair.baseline == pair.current:
        raise HTTPException(422, "Select two different sheets.")
    with _db() as db:
        _require_project(db, project_id)
        sheets = {r[0]: json.loads(r[1]) for r in db.execute(
            "SELECT id,payload FROM project_records WHERE project_id=? AND kind='drawing' AND id IN (?,?)",
            (project_id, pair.baseline, pair.current))}
    if len(sheets) != 2:
        raise HTTPException(404, "Sheet unavailable in this project.")
    current = sheets[pair.current]
    try:
        manual = None
        if pair.use_saved and current.get("reference") == pair.baseline:
            manual = json.loads(current["registration"])
        return compare(decode(sheets[pair.baseline]), decode(current), manual, pair.hide_text, pair.margin, pair.side)
    except Exception as exc:
        from .sheet_review import ALIGN
        raise HTTPException(422, ALIGN if str(exc)==ALIGN else "Could not read these sheets. Reimport the source pages.") from exc


@router.get("/projects/{project_id}/requirements/{rid}/citation")
def sheet_citation(project_id: str, rid: str):
    from .sheet_review import citation
    with _db() as db:
        _require_project(db, project_id)
        try:
            result = citation(db, project_id, rid)
        except (ValueError, OSError, RuntimeError, TypeError):
            result = None
    if not result:
        raise HTTPException(422, "Confirm the requirement and copy 12 to 2,000 characters from its attached PDF page into Evidence.")
    return result


@router.post("/projects/{project_id}/render-sheet")
def render_sheet(project_id: str, file: UploadFile, page: int = Query(1,ge=1,le=200)):
    import base64
    with _db() as db:
        _require_project(db,project_id)
    raw=file.file.read(20*1024*1024+1)
    if len(raw)>20*1024*1024:
        raise HTTPException(413,"Use a file smaller than 20 MB.")
    if not raw.startswith((b"%PDF-",bytes.fromhex("89504e470d0a1a0a"),bytes.fromhex("ffd8ff"))):
        raise HTTPException(422,"Choose a PDF, PNG or JPEG file.")
    try:
        with pymupdf.open(stream=raw) as doc:
            if doc.needs_pass or not page<=len(doc)<=200:
                raise ValueError
            sheet=doc[page-1]
            from .sheet_review import describe
            factor=min(2400/max(sheet.rect.width,sheet.rect.height),4)
            if not doc.is_pdf:
                factor=min(factor, 4/3)
            data=sheet.get_pixmap(matrix=pymupdf.Matrix(factor,factor),alpha=False).tobytes("png")
            if len(data)>11000000:
                raise HTTPException(413,"Reduce the drawing resolution.")
            return {"image":"data:image/png;base64,"+base64.b64encode(data).decode(),
                    "analysis":describe(sheet) if doc.is_pdf else "{}"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422,"Check file integrity, encryption and page number.") from exc

@router.post("/projects/{project_id}/supporting-file",status_code=201)
def supporting_file(project_id: str, file: UploadFile):
    raw=file.file.read(20*1024*1024+1)
    if len(raw)>20*1024*1024 or not raw.startswith(b"%PDF-"):
        raise HTTPException(422,"Select a PDF up to 20 MB.")
    try:
        with pymupdf.open(stream=raw,filetype="pdf") as pdf:
            if pdf.needs_pass or not 1<=len(pdf)<=200:
                raise ValueError
            count=len(pdf)
            excerpt=pdf[0].get_text()[:2000]
            candidates=[]
            for page in pdf:
                for line in page.get_text().splitlines():
                    if re.search(r"\b(shall|must|required|minimum|maximum|at least|no less than|no more than|prohibited)\b",line,re.I):
                        candidates.append({"page":page.number+1,"text":line.strip()[:500]})
                    if len(candidates)>=50:
                        break
                if len(candidates)>=50:
                    break
    except Exception as exc:
        raise HTTPException(422,"Use an unencrypted PDF with 1 to 200 pages.") from exc
    did=uuid.uuid4().hex
    path=_data_dir()/(did+".pdf")
    name=Path(file.filename or "Evidence.pdf").name[:160]
    try:
        with _db_write() as db:
            proj=_require_project(db,project_id)
            path.write_bytes(raw)
            db.execute("""INSERT INTO v2_documents
            (id,project_id,revision_id,title,filename,discipline,role,revision_label,page_count,extraction_method,has_text,is_fictional_demo,file_path,created_at)
            VALUES (?,?,?, ?,?,'review','supporting',?,?,'pdf',?,0,?,?)""",
            (did,project_id,proj["active_revision_id"],name,name,proj["active_revision_id"],count,int(bool(excerpt)),str(path),_now()))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"id":did,"name":name,"excerpt":excerpt,"candidates":candidates}


# ---------------------------------------------------------------------------
# Plotline Gov-Grade Extensions: DeepSeek Runtime Key, One-Click Dubai Demo,
# Road-Frontage Heat Strip, SHA-256 Pre-Submission Passport & Neighbor Radar
# ---------------------------------------------------------------------------


class RuntimeProviderKeyBody(BaseModel):
    provider: Literal["deepseek", "groq", "gemini", "nvidia", "openai_compatible"] = "deepseek"
    api_key: str = Field(default="", max_length=256)
    model: str | None = Field(default=None, max_length=120)


@router.post("/ai/runtime-key")
def configure_runtime_provider_key(body: RuntimeProviderKeyBody):
    """Store an optional in-memory-only session API key (never written to disk)."""
    res = set_runtime_provider_key(body.provider, body.api_key, body.model)
    info = get_provider_info()
    return {
        **res,
        "credentials_available": info.get("credentials_available", {}),
        "authorized_providers": info.get("authorized_providers", []),
        "sovereignty_mode": "cloud_opt_in_available" if any(info.get("credentials_available", {}).values()) else "air_gapped_local",
        "persistence": "session_memory_only_never_written_to_disk",
    }


@router.delete("/ai/runtime-key")
def remove_runtime_provider_key(provider: str | None = Query(default=None)):
    clear_runtime_provider_key(provider)
    info = get_provider_info()
    return {
        "cleared": provider or "all",
        "credentials_available": info.get("credentials_available", {}),
        "authorized_providers": info.get("authorized_providers", []),
    }


@router.post("/projects/sample-dubai-pack", status_code=201)
def launch_dubai_sample_pack():
    """Explicit user-triggered creation of the fictional Dubai Al Safa Residences demo pack."""
    with _db_write() as db:
        pid = seed_al_safa_project(db, _data_dir())
        # Make visible in the normal library only when explicitly launched by the user,
        # and activate REV-07 so the undeclared driveway shift + RTA/DEWA conflicts appear immediately.
        db.execute("DELETE FROM project_visibility WHERE project_id=?", (pid,))
        db.execute(
            "UPDATE v2_projects SET is_demo=0, is_synthetic=0, active_revision_id='REV-07', updated_at=? WHERE id=?",
            (_now(), pid),
        )
        # Ensure REV-07 conditions/findings are freshly evaluated
        rev7 = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND id='REV-07'", (pid,)).fetchone()
        base = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND is_baseline=1", (pid,)).fetchone()
        if rev7 and base:
            rev7_geom = json.loads(rev7["site_geometry"] or "{}")
            base_geom = json.loads(base["site_geometry"] or "{}")
            evaluate_conditions_for_revision(db, pid, "REV-07", rev7_geom, base_geom)
        return {
            "id": pid,
            "active_revision_id": "REV-07",
            "fictional_notice": FICTIONAL_BANNER,
        }


def _shape_from_geojson(geom: Any):
    if not isinstance(geom, dict) or not geom.get("type") or "coordinates" not in geom:
        return None
    try:
        from shapely.geometry import shape as shapely_shape
        shp = shapely_shape({"type": geom["type"], "coordinates": geom["coordinates"]})
        return None if shp.is_empty else shp
    except Exception:
        return None


def _bounds_from_geojson(geom: Any) -> tuple[float, float, float, float] | None:
    shp = _shape_from_geojson(geom)
    if shp is None:
        return None
    min_x, min_y, max_x, max_y = shp.bounds
    return (float(min_x), float(min_y), float(max_x), float(max_y))


@router.get("/projects/{project_id}/frontage-heatmap")
def get_frontage_heatmap(project_id: str, width_m: float = Query(default=6.0, ge=3.0, le=12.0), step_m: float = Query(default=2.0, ge=1.0, le=5.0)):
    """Sweep candidate driveway positions along the plot's road frontage and return conflict zones."""
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = proj["active_revision_id"]
        if not rev_id:
            return {"project_id": project_id, "revision_id": None, "zones": [], "recommended_center_x_m": None}
        rev = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
        if not rev:
            raise HTTPException(404, "Active revision not found.")
        geom = json.loads(rev["site_geometry"] or "{}")

    pb = _bounds_from_geojson(geom.get("plot_boundary"))
    if not pb:
        return {"project_id": project_id, "revision_id": rev_id, "zones": [], "recommended_center_x_m": None, "note": "Plot boundary missing."}

    min_x, min_y, max_x, max_y = pb
    half_w = width_m / 2.0
    check_layers = [
        ("water_corridor", "DEWA Water (DN300)", "DEWA"),
        ("electrical_corridor", "DEWA 11kV Cable", "DEWA"),
        ("accessible_route_branch", "Accessible Route", "DM Accessibility"),
        ("pedestrian_crossing", "Pedestrian Crossing", "RTA"),
        ("emergency_corridor", "Emergency Corridor", "Civil Defence"),
    ]
    parsed_layers = []
    for key, label, auth in check_layers:
        shp = _shape_from_geojson(geom.get(key))
        if shp is not None:
            parsed_layers.append((key, label, auth, shp))

    zones: list[dict[str, Any]] = []
    x = round(min_x + half_w + 1.0, 2)
    end_x = round(max_x - half_w - 1.0, 2)
    best_clear_x: float | None = None
    best_clear_dist = -1.0

    from shapely.geometry import box as shapely_box

    while x <= end_x + 1e-6:
        cand_shp = shapely_box(x - half_w, min_y - 3.0, x + half_w, min_y + 12.0)
        conflicts: list[str] = []
        authorities: set[str] = set()
        min_clearance = 999.0
        if cand_shp is not None:
            for key, label, auth, layer_shp in parsed_layers:
                dist = float(cand_shp.distance(layer_shp))
                min_clearance = min(min_clearance, dist)
                if cand_shp.intersects(layer_shp) and cand_shp.intersection(layer_shp).area > 0.05:
                    conflicts.append(label)
                    authorities.add(auth)
                elif dist < 1.5:
                    authorities.add(auth)
        if conflicts:
            status = "conflict"
        elif authorities:
            status = "review_required"
        else:
            status = "clear"
            if min_clearance > best_clear_dist:
                best_clear_dist = min_clearance
                best_clear_x = x
        zones.append({
            "center_x_m": round(x, 2),
            "width_m": width_m,
            "status": status,
            "conflicts": conflicts,
            "authorities": sorted(authorities),
            "min_clearance_m": round(min_clearance, 2) if min_clearance < 999.0 else None,
        })
        x = round(x + step_m, 2)

    return {
        "project_id": project_id,
        "revision_id": rev_id,
        "plot_bounds": {"min_x": min_x, "min_y": min_y, "max_x": max_x, "max_y": max_y},
        "width_m": width_m,
        "step_m": step_m,
        "zones": zones,
        "clear_count": sum(1 for z in zones if z["status"] == "clear"),
        "review_count": sum(1 for z in zones if z["status"] == "review_required"),
        "conflict_count": sum(1 for z in zones if z["status"] == "conflict"),
        "recommended_center_x_m": best_clear_x,
        "disclaimer": "Preliminary 2D geometric sweep. Subsurface invert depth surveys and authority review remain mandatory.",
    }


@router.get("/projects/{project_id}/passport")
def get_presubmission_passport(project_id: str):
    """Generate a tamper-evident SHA-256 Pre-Submission Readiness Passport (bilingual EN/AR)."""
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = proj["active_revision_id"]
        revs = [dict(r) for r in db.execute("SELECT * FROM v2_revisions WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()]
        active = next((r for r in revs if r["id"] == rev_id), None)
        base = next((r for r in revs if r.get("is_baseline")), revs[0] if revs else None)
        findings = [dict(r) for r in db.execute("SELECT * FROM v2_findings WHERE project_id=? AND revision_id=?", (project_id, rev_id or "")).fetchall()]
        docs = [dict(r) for r in db.execute("SELECT id, title, revision_id, discipline, role, page_count FROM v2_documents WHERE project_id=?", (project_id,)).fetchall()]

    def _sha(obj: Any) -> str:
        raw = json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    geom_hash = _sha(active["site_geometry"] if active else {})
    base_hash = _sha(base["site_geometry"] if base else {})
    findings_hash = _sha([{k: f.get(k) for k in ("id", "title", "verification_status", "source_document_name", "source_page", "engineer_note")} for f in findings])
    docs_hash = _sha(docs)

    open_findings = [f for f in findings if f.get("verification_status") != "resolved_by_engineer"]
    resolved_findings = [f for f in findings if f.get("verification_status") == "resolved_by_engineer"]

    if not active:
        readiness = "pending_baseline"
        readiness_ar = "بانتظار رفع المخطط الأساسي"
    elif open_findings:
        readiness = "action_required"
        readiness_ar = "يتطلب مراجعة واستكمال الملاحظات قبل التقديم"
    else:
        readiness = "ready_for_submission_check"
        readiness_ar = "جاهز للتدقيق النهائي قبل التقديم للجهات المختصة"

    manifest = {
        "schema": "plotline.dubai.passport.v1",
        "project_id": project_id,
        "project_name": proj["name"],
        "baseline_revision": base["revision_code"] if base else None,
        "active_revision": active["revision_code"] if active else None,
        "readiness": readiness,
        "hashes": {
            "active_geometry_sha256": geom_hash,
            "baseline_geometry_sha256": base_hash,
            "findings_state_sha256": findings_hash,
            "document_register_sha256": docs_hash,
        },
        "counts": {
            "documents": len(docs),
            "findings_total": len(findings),
            "findings_open": len(open_findings),
            "findings_resolved": len(resolved_findings),
        },
    }
    bundle_sha = _sha(manifest)

    return {
        **manifest,
        "bundle_sha256": bundle_sha,
        "short_code": f"DXB-{bundle_sha[:12].upper()}",
        "generated_at": _now(),
        "bilingual": {
            "en": {
                "title": "Dubai Pre-Submission Engineering Readiness Passport",
                "subtitle": "Upstream verification manifest prior to Dubai Municipality Single Window / AI Permitting intake",
                "verdict": readiness.replace("_", " ").upper(),
                "disclaimer": "Preliminary engineering consistency manifest — NOT an official RTA, DEWA, or Dubai Municipality approval.",
            },
            "ar": {
                "title": "جواز جاهزية المخططات الهندسية قبل التقديم — دبي",
                "subtitle": "وثيقة تحقق مبدئية لتطابق المخططات والموافقات قبل التقديم عبر النافذة الموحدة لبلدية دبي",
                "verdict": readiness_ar,
                "disclaimer": "تقرير تحقق هندسي مبدئي — لا يُعد موافقة رسمية أو شهادة عدم ممانعة من هيئة الطرق أو هيئة كهرباء ومياه دبي أو بلدية دبي.",
            },
        },
        "regulatory_anchors": [r["id"] for r in list_regulatory_references()["references"]],
    }


@router.get("/projects/{project_id}/neighbor-radar")
def get_neighbor_collision_radar(
    project_id: str,
    neighbor_driveway_x_m: float = Query(default=6.0, ge=2.0, le=56.0),
    neighbor_width_m: float = Query(default=6.0, ge=3.0, le=12.0),
    min_kerb_spacing_m: float = Query(default=12.0, ge=4.0, le=30.0),
):
    """Right-of-Way Neighbor Collision Radar (Administrative Resolution No. 273 of 2025)."""
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = proj["active_revision_id"]
        if not rev_id:
            return {"project_id": project_id, "revision_id": None, "alerts": [], "status": "pending_baseline"}
        rev = db.execute("SELECT * FROM v2_revisions WHERE project_id=? AND id=?", (project_id, rev_id)).fetchone()
        if not rev:
            raise HTTPException(404, "Active revision not found.")
        geom = json.loads(rev["site_geometry"] or "{}")

    pb = _bounds_from_geojson(geom.get("plot_boundary"))
    dv = _bounds_from_geojson(geom.get("driveway"))
    if not pb or not dv:
        return {"project_id": project_id, "revision_id": rev_id, "alerts": [], "status": "insufficient_evidence"}

    min_x, min_y, max_x, max_y = pb
    plot_w = max_x - min_x
    plot_a_dv_center = (dv[0] + dv[2]) / 2.0
    plot_a_dv_width = dv[2] - dv[0]
    plot_a_east_edge = dv[2]

    # Adjacent East Plot B sits immediately at x = max_x .. max_x + 50m on the same public road frontage
    plot_b_origin_x = max_x
    plot_b_dv_global_center = plot_b_origin_x + neighbor_driveway_x_m
    plot_b_west_edge = plot_b_dv_global_center - neighbor_width_m / 2.0
    edge_to_edge_gap_m = round(plot_b_west_edge - plot_a_east_edge, 2)
    center_to_center_m = round(plot_b_dv_global_center - plot_a_dv_center, 2)

    alerts: list[dict[str, Any]] = []
    if edge_to_edge_gap_m < min_kerb_spacing_m:
        alerts.append({
            "severity": "high" if edge_to_edge_gap_m < 6.0 else "medium",
            "code": "ROW-KERB-SPACING",
            "authority": "RTA (Right-of-Way)",
            "title": f"Adjacent kerb-cut spacing is {edge_to_edge_gap_m:.1f} m (below {min_kerb_spacing_m:.0f} m corridor check)",
            "detail": (
                f"Plot A driveway right edge ({plot_a_east_edge:.1f} m) and Adjacent Plot B driveway left edge "
                f"({plot_b_west_edge:.1f} m) leave only {edge_to_edge_gap_m:.1f} m of uninterrupted public pavement "
                f"along the shared right-of-way (Admin. Res. No. 273 of 2025 coordination check)."
            ),
        })

    # Check shared utility corridor excavation window near the party boundary
    elec_b = _bounds_from_geojson(geom.get("electrical_corridor"))
    if elec_b and abs(plot_b_west_edge - elec_b[2]) < 15.0:
        alerts.append({
            "severity": "medium",
            "code": "ROW-SHARED-TRENCH",
            "authority": "DEWA + RTA Joint Excavation",
            "title": "Overlapping 11kV / road-frontage excavation zone near plot boundary",
            "detail": (
                "Both plots interface with the public pavement near the shared eastern boundary. "
                "Coordinate joint RTA/DEWA excavation windows to avoid double trenching."
            ),
        })

    return {
        "project_id": project_id,
        "revision_id": rev_id,
        "regulation_ref": "REG-DXB-273-2025",
        "status": "collision_risk" if any(a["severity"] == "high" for a in alerts) else ("coordination_advised" if alerts else "clear"),
        "plot_a": {
            "name": proj["name"],
            "min_x": min_x,
            "max_x": max_x,
            "width_m": round(plot_w, 2),
            "driveway_center_x_m": round(plot_a_dv_center, 2),
            "driveway_width_m": round(plot_a_dv_width, 2),
        },
        "plot_b": {
            "name": "Adjacent Plot B (Simulated East Neighbor)",
            "min_x": plot_b_origin_x,
            "max_x": plot_b_origin_x + 50.0,
            "driveway_local_x_m": neighbor_driveway_x_m,
            "driveway_global_center_x_m": round(plot_b_dv_global_center, 2),
            "driveway_width_m": neighbor_width_m,
        },
        "edge_to_edge_gap_m": edge_to_edge_gap_m,
        "center_to_center_m": center_to_center_m,
        "min_kerb_spacing_m": min_kerb_spacing_m,
        "alerts": alerts,
        "disclaimer": "Synthetic adjacent-plot corridor check for right-of-way coordination planning. Verify against official Dubai GIS / RTA permits.",
    }


# ---------------------------------------------------------------------------
# Stale NOC / Letter Reference Scanner (Rule 5 of Dubai Brief) &
# Interactive Pilot Proof Scorecard (Page 3 of Dubai Brief)
# ---------------------------------------------------------------------------

_REV_TOKEN_RE = re.compile(r"\b(?:REV[-\s]?0*\d+[A-Z]?|R0*\d+[A-Z]?|revision\s+[A-Z0-9-]+)\b", re.I)
_DRAWING_TOKEN_RE = re.compile(r"\b(?:A|R|W|E|S|M)-\d{2,4}\b", re.I)


def _scan_pages_against_active(pages: list[tuple[int, str]], active_code: str, baseline_code: str | None) -> dict[str, Any]:
    active_norm = (active_code or "").strip().upper()
    base_norm = (baseline_code or "").strip().upper()
    matches: list[dict[str, Any]] = []
    stale_hits: list[dict[str, Any]] = []
    current_hits: list[dict[str, Any]] = []

    for page_no, page_text in pages:
        for line in (page_text or "").splitlines():
            clean = line.strip()
            if not clean:
                continue
            revs = [m.group(0).strip() for m in _REV_TOKEN_RE.finditer(clean)]
            drawings = [m.group(0).strip().upper() for m in _DRAWING_TOKEN_RE.finditer(clean)]
            if not revs and not drawings:
                continue
            authority = "DEWA (Utilities)" if re.search(r"\b(dewa|water|11\s*kv|electric|cable|dn300|utility)\b", clean, re.I) else (
                "RTA (Roads & Right-of-Way)" if re.search(r"\b(rta|road|driveway|kerb|pavement|traffic|crossing|right-of-way)\b", clean, re.I) else
                "Dubai Municipality / Project Engineer"
            )
            for rev in (revs or ["(no revision number)"]):
                rev_norm = re.sub(r"\s+", "-", rev.upper()).replace("REVISION-", "REV-")
                is_active = bool(active_norm and (rev_norm == active_norm or active_norm in rev_norm))
                is_stale = bool(
                    revs
                    and active_norm
                    and not is_active
                    and (base_norm and (rev_norm == base_norm or base_norm in rev_norm) or rev_norm != active_norm)
                )
                hit = {
                    "page": page_no,
                    "excerpt": clean[:240],
                    "cited_revision": rev,
                    "drawings": drawings,
                    "active_revision": active_code,
                    "status": "stale" if is_stale else ("matches_active" if is_active else "check_manually"),
                    "authority": authority,
                }
                matches.append(hit)
                if is_stale:
                    stale_hits.append(hit)
                elif is_active:
                    current_hits.append(hit)

    if stale_hits:
        verdict = "stale_reference_detected"
        first = stale_hits[0]
        plain = (
            f"Watch out: this document cites older revision '{first['cited_revision']}' (page {first['page']}), "
            f"but your active plan is '{active_code}'. Ask {first['authority']} whether the earlier approval still covers the new plan."
        )
    elif current_hits:
        verdict = "matches_active_revision"
        plain = f"This document explicitly references your active revision '{active_code}'. Confirm any conditions with the engineer before closing."
    else:
        verdict = "uncertain_manual_check_required"
        plain = (
            f"No clear drawing or revision number was matched against '{active_code}'. "
            "Have the project engineer verify manually whether this paperwork still covers the updated design."
        )

    return {
        "verdict": verdict,
        "active_revision": active_code,
        "baseline_revision": baseline_code,
        "stale_count": len(stale_hits),
        "current_count": len(current_hits),
        "matches": matches[:25],
        "plain_english": plain,
        "disclaimer": "Automated reference check only. Only the responsible authority can confirm whether an earlier NOC still applies.",
    }


class ScanLetterBody(BaseModel):
    text: str = Field(min_length=3, max_length=30000)
    document_name: str = Field(default="Pasted NOC / Letter", max_length=160)


@router.post("/projects/{project_id}/scan-letter")
def scan_letter_text(project_id: str, body: ScanLetterBody):
    with _db() as db:
        proj = _require_project(db, project_id)
        revs = [dict(r) for r in db.execute("SELECT id, revision_code, is_baseline FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall()]
        active = next((r for r in revs if r["id"] == proj["active_revision_id"]), None)
        base = next((r for r in revs if r.get("is_baseline")), revs[0] if revs else None)
    active_code = active["revision_code"] if active else (proj["active_revision_id"] or "REV-07")
    base_code = base["revision_code"] if base else None
    result = _scan_pages_against_active([(1, body.text)], active_code, base_code)
    result["document_name"] = body.document_name
    return result


@router.post("/projects/{project_id}/scan-letter-pdf")
def scan_letter_pdf(project_id: str, file: UploadFile):
    raw = file.file.read(15 * 1024 * 1024 + 1)
    if len(raw) > 15 * 1024 * 1024 or not raw.startswith(b"%PDF-"):
        raise HTTPException(422, "Upload an unencrypted PDF up to 15 MB.")
    pages: list[tuple[int, str]] = []
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            if pdf.needs_pass or len(pdf) < 1:
                raise ValueError("Encrypted or empty PDF")
            for idx, page in enumerate(pdf, 1):
                if idx > 40:
                    break
                pages.append((idx, page.get_text() or ""))
    except Exception as exc:
        raise HTTPException(422, "Could not read PDF text. Check encryption or integrity.") from exc
    with _db() as db:
        proj = _require_project(db, project_id)
        revs = [dict(r) for r in db.execute("SELECT id, revision_code, is_baseline FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall()]
        active = next((r for r in revs if r["id"] == proj["active_revision_id"]), None)
        base = next((r for r in revs if r.get("is_baseline")), revs[0] if revs else None)
    active_code = active["revision_code"] if active else (proj["active_revision_id"] or "REV-07")
    base_code = base["revision_code"] if base else None
    result = _scan_pages_against_active(pages, active_code, base_code)
    result["document_name"] = Path(file.filename or "Uploaded-Letter.pdf").name[:160]
    result["pages_scanned"] = len(pages)
    return result


class PilotIssueLabel(BaseModel):
    key: str
    title: str = ""
    important: bool = True
    expected_status: Literal["open", "resolved"] = "open"


class PilotScoreBody(BaseModel):
    minutes: float = Field(default=4.2, ge=0.1, le=600.0)
    manual_baseline_minutes: float = Field(default=45.0, ge=1.0, le=1200.0)
    issues: list[PilotIssueLabel] = Field(default_factory=list)


@router.post("/projects/{project_id}/pilot-score")
def score_pilot_evaluation(project_id: str, body: PilotScoreBody):
    """Score Plotline findings against an independent engineer's checklist (Page 3 of Dubai Brief)."""
    with _db() as db:
        proj = _require_project(db, project_id)
        rev_id = proj["active_revision_id"] or ""
        findings = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM v2_findings WHERE project_id=? AND revision_id=?",
                (project_id, rev_id),
            ).fetchall()
        ]

    # Map current findings by id, discipline, and normalized title keywords
    def _finding_label(f: dict[str, Any]) -> str:
        return str(f.get("title") or f.get("original_condition") or f.get("condition_id") or f["id"])

    def _match_finding(label: PilotIssueLabel) -> dict[str, Any] | None:
        k = label.key.strip().lower()
        t = (label.title or "").strip().lower()
        for f in findings:
            blob = " ".join(str(v) for v in f.values() if v is not None).lower()
            if f["id"].lower() == k or (f.get("discipline") or "").lower() == k or (f.get("condition_id") or "").lower() == k:
                return f
            if k and k in blob:
                return f
            if t and any(tok in blob for tok in ("driveway", "water", "accessible", "electrical", "emergency") if tok in t):
                return f
        return None

    # If user didn't pass custom labels, build a transparent synthetic demonstration checklist from active findings
    eval_labels = body.issues
    is_preset = False
    if not eval_labels:
        is_preset = True
        eval_labels = [
            PilotIssueLabel(
                key=f["id"],
                title=_finding_label(f),
                important=True,
                expected_status="resolved" if f["verification_status"] == "resolved_by_engineer" else "open",
            )
            for f in findings
        ]

    missed_important = 0
    incorrectly_cleared = 0
    breakdown: list[dict[str, Any]] = []

    for item in eval_labels:
        matched = _match_finding(item)
        app_status = "missing" if not matched else ("resolved" if matched["verification_status"] == "resolved_by_engineer" else "open")
        is_missed = item.important and app_status == "missing"
        is_wrong_clear = item.expected_status == "open" and app_status == "resolved"
        if is_missed:
            missed_important += 1
        if is_wrong_clear:
            incorrectly_cleared += 1
        breakdown.append({
            "key": item.key,
            "title": item.title or (_finding_label(matched) if matched else item.key),
            "important": item.important,
            "expected_status": item.expected_status,
            "plotline_status": app_status,
            "outcome": "missed" if is_missed else ("incorrectly_cleared" if is_wrong_clear else "matched"),
        })

    time_saved_min = round(max(0.0, body.manual_baseline_minutes - body.minutes), 1)
    speedup = round(body.manual_baseline_minutes / max(body.minutes, 0.1), 1)

    return {
        "project_id": project_id,
        "revision_id": rev_id,
        "is_synthetic_preset": is_preset,
        "important_issues_missed": missed_important,
        "issues_incorrectly_cleared": incorrectly_cleared,
        "minutes_to_review": round(body.minutes, 1),
        "manual_baseline_minutes": round(body.manual_baseline_minutes, 1),
        "minutes_saved": time_saved_min,
        "speedup_factor": speedup,
        "total_expected_issues": len(eval_labels),
        "breakdown": breakdown,
        "note": (
            "Synthetic walkthrough score from current project state. Real pilot proof requires an anonymized Dubai consultancy pack and timed engineer review."
            if is_preset
            else "Scored against supplied independent engineer labels."
        ),
    }


# ---------------------------------------------------------------------------
# Plotline Copilot Chat, PNG/JPEG Analyzer, Dubai Red-Cloud Diff & Pack Intake
# ---------------------------------------------------------------------------

class CopilotChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=3000)
    history: list[dict[str, str]] = Field(default_factory=list)
    provider: Literal["deterministic_fallback", "deepseek", "groq", "gemini"] = "deterministic_fallback"
    lang: Literal["en", "ar"] = "en"
    attach_sheet_id: str | None = None


class RedCloudDiffBody(BaseModel):
    baseline: str
    current: str
    max_clouds: int = Field(default=12, ge=1, le=30)


@router.post("/projects/{project_id}/chat")
def copilot_chat(project_id: str, body: CopilotChatBody):
    from .vision_and_chat import run_copilot_chat

    with _db() as db:
        proj = dict(_require_project(db, project_id))
        active_rev = proj.get("active_revision_id")
        baseline_rev = proj.get("baseline_revision_id")
        revs = [dict(r) for r in db.execute(
            "SELECT * FROM v2_revisions WHERE project_id=? ORDER BY created_at",
            (project_id,),
        ).fetchall()]
        active_code = next((r["revision_code"] for r in revs if r["id"] == active_rev), active_rev)
        baseline_code = next((r["revision_code"] for r in revs if r.get("is_baseline")), baseline_rev)

        findings_rows = [dict(r) for r in db.execute(
            "SELECT * FROM v2_findings WHERE project_id=? AND revision_id=? ORDER BY id",
            (project_id, active_rev or ""),
        ).fetchall()]
        cond_map = {
            r["id"]: dict(r)
            for r in db.execute("SELECT * FROM v2_conditions WHERE project_id=?", (project_id,)).fetchall()
        }
        open_findings = []
        for f in findings_rows:
            if f.get("verification_status") == "resolved_by_engineer":
                continue
            cond = cond_map.get(f.get("condition_id") or "", {})
            label = f.get("title") or cond.get("title") or f.get("summary") or f.get("condition_id") or f["id"]
            disc = f.get("discipline") or cond.get("discipline") or "general"
            reason = f.get("reason_for_reassessment") or f.get("explanation") or ""
            open_findings.append({
                "id": f["id"],
                "title": label,
                "discipline": disc,
                "status": f.get("verification_status", "open"),
                "reason": reason,
            })

        sheet_rows = db.execute(
            "SELECT id, payload FROM project_records WHERE project_id=? AND kind='drawing' ORDER BY updated_at DESC",
            (project_id,),
        ).fetchall()
        saved_sheets: list[str] = []
        attached_image_b64: str | None = None
        for sr_row in sheet_rows:
            try:
                p = json.loads(sr_row[1])
                saved_sheets.append(p.get("title", sr_row[0]))
                if body.attach_sheet_id and sr_row[0] == body.attach_sheet_id:
                    attached_image_b64 = p.get("image")
            except Exception:
                pass

        # Gather citations from findings / documents
        citations: list[dict[str, Any]] = []
        docs = [dict(r) for r in db.execute(
            "SELECT * FROM v2_documents WHERE project_id=? LIMIT 8",
            (project_id,),
        ).fetchall()]
        stale_docs = [
            d for d in docs
            if d.get("referenced_revision") and active_code and d["referenced_revision"] != active_code
        ]
        for d in docs[:6]:
            citations.append({
                "doc_id": d["id"],
                "title": d["title"],
                "page": 1,
                "label": f"{d['title']} ({d.get('referenced_revision') or 'ref'})",
            })

    # Pull changes & community impact safely if active revision has geometry
    changes_list: list[dict[str, Any]] = []
    impact_summary: dict[str, str] = {}
    try:
        chg = get_changes(project_id)
        for ch in chg.get("changes", [])[:8]:
            changes_list.append({
                "element": ch.get("element_name") or ch.get("element_id"),
                "undeclared": bool(ch.get("undeclared")),
                "summary": ch.get("summary") or ch.get("description") or "",
            })
    except Exception:
        pass
    try:
        imp = get_community_impact(project_id)
        for key in ("pedestrian_connectivity", "accessibility", "utilities", "emergency_access"):
            blk = imp.get(key)
            if isinstance(blk, dict):
                impact_summary[key.replace("_", " ").title()] = f"{blk.get('status', '')} — {blk.get('summary', '')}"
    except Exception:
        pass

    ctx = {
        "project_id": project_id,
        "project_name": proj["name"],
        "location": proj.get("location", ""),
        "active_revision": active_code,
        "baseline_revision": baseline_code,
        "changes": changes_list,
        "open_findings": open_findings,
        "stale_documents": stale_docs,
        "saved_sheets": saved_sheets,
        "impact_summary": impact_summary,
        "citations": citations,
    }
    return run_copilot_chat(
        ctx=ctx,
        message=body.message,
        history=body.history,
        provider=body.provider,
        lang=body.lang,
        attached_image_b64=attached_image_b64,
    )


@router.post("/projects/{project_id}/analyze-image")
async def analyze_image_endpoint(
    project_id: str,
    file: UploadFile = File(...),
    provider: str = Form("auto"),
    page_number: int = Form(1),
):
    from .vision_and_chat import analyze_drawing_image

    with _db() as db:
        _require_project(db, project_id)
    data = await file.read()
    if not data:
        raise HTTPException(400, "Uploaded file is empty.")
    try:
        return analyze_drawing_image(data, file.filename or "drawing.png", provider=provider, page_number=page_number)
    except Exception as exc:
        raise HTTPException(422, f"Unable to analyze drawing image: {exc}") from exc


@router.post("/projects/{project_id}/red-cloud-export")
def red_cloud_export(project_id: str, body: RedCloudDiffBody):
    from .vision_and_chat import generate_red_cloud_diff

    if body.baseline == body.current:
        raise HTTPException(422, "Select two different sheets to generate a Red-Cloud diff.")
    with _db() as db:
        _require_project(db, project_id)
        sheets = {
            r[0]: json.loads(r[1])
            for r in db.execute(
                "SELECT id, payload FROM project_records WHERE project_id=? AND kind='drawing' AND id IN (?,?)",
                (project_id, body.baseline, body.current),
            )
        }
    if len(sheets) != 2:
        raise HTTPException(404, "Selected sheets were not found in this project.")
    try:
        current = sheets[body.current]
        manual = None
        if current.get("reference") == body.baseline and current.get("registration"):
            try:
                manual = json.loads(current["registration"])
            except (ValueError, TypeError):
                manual = None
        return generate_red_cloud_diff(
            sheets[body.baseline],
            current,
            max_clouds=body.max_clouds,
            manual=manual,
        )
    except Exception as exc:
        from .sheet_review import ALIGN
        raise HTTPException(422, ALIGN if str(exc) == ALIGN else f"Red-cloud generation failed: {exc}") from exc


@router.post("/projects/{project_id}/pack-intake")
async def pack_intake(project_id: str, files: list[UploadFile] = File(...)):
    from .vision_and_chat import scan_submission_pack

    with _db() as db:
        proj = dict(_require_project(db, project_id))
        active_rev = proj.get("active_revision_id")
        baseline_rev = proj.get("baseline_revision_id")
        revs = [dict(r) for r in db.execute(
            "SELECT id, revision_code FROM v2_revisions WHERE project_id=?", (project_id,)
        ).fetchall()]
        active_code = next((r["revision_code"] for r in revs if r["id"] == active_rev), active_rev or "R02")
        baseline_code = next((r["revision_code"] for r in revs if r["id"] == baseline_rev), baseline_rev)

    loaded: list[tuple[str, bytes]] = []
    for f in files[:20]:
        content = await f.read()
        if content:
            loaded.append((f.filename or "document", content))
    if not loaded:
        raise HTTPException(400, "No readable files were uploaded.")
    return scan_submission_pack(loaded, active_revision=active_code, baseline_revision=baseline_code)


@router.get("/projects/{project_id}/export-bundle")
def export_presubmission_bundle(project_id: str):
    from fastapi.responses import Response
    from .vision_and_chat import build_presubmission_bundle, generate_red_cloud_diff

    passport_data = get_presubmission_passport(project_id)
    with _db() as db:
        proj = dict(_require_project(db, project_id))
        active_rev = proj.get("active_revision_id") or ""
        revs = [dict(r) for r in db.execute(
            "SELECT * FROM v2_revisions WHERE project_id=?", (project_id,)
        ).fetchall()]
        active_code = next((r["revision_code"] for r in revs if r["id"] == active_rev), active_rev or "R01")

        findings_rows = [dict(r) for r in db.execute(
            "SELECT * FROM v2_findings WHERE project_id=? AND revision_id=? ORDER BY id",
            (project_id, active_rev),
        ).fetchall()]
        cond_map = {
            r["id"]: dict(r)
            for r in db.execute("SELECT * FROM v2_conditions WHERE project_id=?", (project_id,)).fetchall()
        }
        enriched_findings = []
        for f in findings_rows:
            cond = cond_map.get(f.get("condition_id") or "", {})
            enriched_findings.append({
                **f,
                "title": f.get("title") or cond.get("title") or f.get("condition_id") or f["id"],
                "discipline": f.get("discipline") or cond.get("discipline") or "general",
            })

        sheet_rows = db.execute(
            "SELECT id, payload FROM project_records WHERE project_id=? AND kind='drawing' ORDER BY updated_at ASC",
            (project_id,),
        ).fetchall()

    red_cloud_b64: str | None = None
    if len(sheet_rows) >= 2:
        try:
            base_rec = json.loads(sheet_rows[0][1])
            curr_rec = json.loads(sheet_rows[-1][1])
            manual = None
            if curr_rec.get("reference") == sheet_rows[0][0] and curr_rec.get("registration"):
                manual = json.loads(curr_rec["registration"])
            diff = generate_red_cloud_diff(base_rec, curr_rec, max_clouds=12, manual=manual)
            red_cloud_b64 = diff.get("image")
        except Exception:
            red_cloud_b64 = None

    zip_bytes = build_presubmission_bundle(
        project_name=proj["name"],
        project_id=project_id,
        active_code=active_code,
        passport_data=passport_data,
        findings=enriched_findings,
        red_cloud_png_b64=red_cloud_b64,
    )
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", project_id)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="Plotline_Dubai_Bundle_{safe_id}.zip"'},
    )



