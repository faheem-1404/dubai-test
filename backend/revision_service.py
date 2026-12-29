"""Transactional Revision Lifecycle Service (Plotline V7).

Owns ALL revision activation, promotion, draft staleness checks, and
single-active-revision invariant enforcement across SQLite transactions.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .evidence_geometry import compute_evidence_fingerprint, normalize_geometry_for_fingerprint


class RevisionLifecycleError(Exception):
    """Base error raised when a revision lifecycle transition is invalid."""


class StaleDraftConflictError(RevisionLifecycleError):
    """Raised (mapped to HTTP 409) when promoting a draft created on an outdated active revision."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonicalize_value(val: Any) -> Any:
    """Recursively normalize geometry and metadata values for deterministic fingerprinting."""
    if isinstance(val, dict):
        if "type" in val and "coordinates" in val:
            norm = normalize_geometry_for_fingerprint(val)
            # Preserve ALL non-geometry metadata fields (e.g. width_m, diameter_mm, voltage_kv, setback_m)
            for mk, mv in sorted(val.items()):
                if mk not in ("type", "coordinates", "bbox"):
                    norm[mk] = _canonicalize_value(mv)
            return norm
        return {k: _canonicalize_value(v) for k, v in sorted(val.items())}
    if isinstance(val, list):
        return [_canonicalize_value(v) for v in val]
    if isinstance(val, float):
        return round(val, 6)
    return val


def geometry_fingerprint_for_revision(site_geom: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint covering ALL site geometry, nested networks/barriers, and material metadata."""
    if not isinstance(site_geom, dict) or not site_geom:
        return ""
    norm = _canonicalize_value({k: v for k, v in sorted(site_geom.items()) if k != "synthetic"})
    return compute_evidence_fingerprint(norm)


def get_active_revision_fingerprint(db: sqlite3.Connection, project_id: str) -> tuple[str, str]:
    """Return (active_revision_id, evidence_fingerprint) for the project."""
    proj = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    active_id = (proj[0] or "") if proj else ""
    if not active_id:
        return "", ""
    row = db.execute(
        "SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?",
        (project_id, active_id),
    ).fetchone()
    if not row:
        return active_id, ""
    try:
        geom = json.loads(row[0] or "{}")
    except Exception:
        geom = {}
    return active_id, geometry_fingerprint_for_revision(geom)


def check_draft_staleness(db: sqlite3.Connection, project_id: str, draft_row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Determine whether the project's active revision moved since this draft was created."""
    current_active_id, current_fp = get_active_revision_fingerprint(db, project_id)
    row_dict = dict(draft_row)
    base_rev = row_dict.get("base_active_revision_id")
    if base_rev is None:
        base_rev = row_dict.get("parent_revision_id") or ""
    base_fp = row_dict.get("base_evidence_fingerprint") or ""

    rev_changed = (current_active_id or "") != (base_rev or "")
    fp_changed = bool(base_fp and current_fp and base_fp != current_fp)
    is_stale = rev_changed or fp_changed
    reason = None
    if rev_changed:
        reason = (
            f"Draft was created against active revision '{base_rev or 'none'}', "
            f"but the current active revision is now '{current_active_id or 'none'}'. "
            "Review and explicitly reconcile before promoting."
        )
    elif fp_changed:
        reason = (
            f"Active revision '{current_active_id}' geometry changed after this draft was created. "
            "Review and explicitly reconcile before promoting."
        )
    return {
        "is_stale": is_stale,
        "draft_base_revision_id": base_rev or None,
        "current_active_revision_id": current_active_id or None,
        "stale_reason": reason,
    }


def assert_project_revision_invariants(db: sqlite3.Connection, project_id: str) -> dict[str, Any]:
    """Verify exact single-active-revision consistency between v2_projects and v2_revisions."""
    proj = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        raise RevisionLifecycleError(f"Project '{project_id}' not found while asserting revision invariants.")
    active_id = proj[0] or ""
    is_active_ids = [r[0] for r in db.execute("SELECT id FROM v2_revisions WHERE project_id=? AND is_active=1", (project_id,)).fetchall()]
    lc_active_ids = [r[0] for r in db.execute("SELECT id FROM v2_revisions WHERE project_id=? AND lifecycle_state='active'", (project_id,)).fetchall()]

    if not active_id:
        if is_active_ids or lc_active_ids:
            raise RevisionLifecycleError(
                f"Invariant violation for project '{project_id}': active_revision_id is empty, "
                f"but is_active={is_active_ids}, lifecycle_state='active'={lc_active_ids}."
            )
    else:
        if is_active_ids != [active_id] or lc_active_ids != [active_id]:
            raise RevisionLifecycleError(
                f"Invariant violation for project '{project_id}': expected [{active_id}], "
                f"got is_active={is_active_ids}, lifecycle_state='active'={lc_active_ids}."
            )
    return {"active_revision_id": active_id or None, "is_active_ids": is_active_ids, "lifecycle_active_ids": lc_active_ids}


def demote_current_active_revisions(db: sqlite3.Connection, project_id: str, keep_revision_id: str | None = None) -> None:
    """Demote existing active revision(s) to superseded before activating another (keeps partial unique indexes valid)."""
    if keep_revision_id:
        db.execute(
            """UPDATE v2_revisions
               SET is_active = 0,
                   lifecycle_state = CASE WHEN lifecycle_state = 'active' THEN 'superseded' ELSE lifecycle_state END
               WHERE project_id = ? AND id != ? AND (is_active = 1 OR lifecycle_state = 'active')""",
            (project_id, keep_revision_id),
        )
    else:
        db.execute(
            """UPDATE v2_revisions
               SET is_active = 0,
                   lifecycle_state = CASE WHEN lifecycle_state = 'active' THEN 'superseded' ELSE lifecycle_state END
               WHERE project_id = ? AND (is_active = 1 OR lifecycle_state = 'active')""",
            (project_id,),
        )


def activate_committed_revision(db: sqlite3.Connection, project_id: str, target_rev_id: str) -> dict[str, Any]:
    """Atomically switch active revision among committed revisions, updating both is_active and lifecycle_state."""
    demote_current_active_revisions(db, project_id, keep_revision_id=target_rev_id)
    db.execute(
        "UPDATE v2_revisions SET is_active = 1, lifecycle_state = 'active' WHERE project_id = ? AND id = ?",
        (project_id, target_rev_id),
    )
    db.execute(
        "UPDATE v2_projects SET active_revision_id = ?, setup_status = 'ready', updated_at = ? WHERE id = ?",
        (target_rev_id, _now(), project_id),
    )
    return assert_project_revision_invariants(db, project_id)


def _layer_canonical(val: Any) -> str:
    if val is None:
        return "MISSING"
    return json.dumps(_canonicalize_value(val), sort_keys=True, separators=(",", ":"), default=str)


def compute_three_way_reconciliation(
    base_geom: dict[str, Any],
    current_geom: dict[str, Any],
    draft_geom: dict[str, Any],
    conflict_resolutions: dict[str, str] | None = None,
    replace_all_from_draft: bool = False,
) -> dict[str, Any]:
    """Genuine layer-level 3-way geometric reconciliation across BASE, CURRENT, and DRAFT.

    Rules:
      1. Incompatible units or coordinate_reference -> blocked (incompatible_calibration).
      2. Changed/added only in CURRENT -> preserved in merged_geometry (`retained_from_current`).
      3. Changed/added only in DRAFT -> applied in merged_geometry (`applied_from_draft`).
      4. Changed identically in both -> preserved (`identical_changes`).
      5. Divergent changes OR deleted-in-one / modified-in-other -> explicit conflict unless
         resolved via `conflict_resolutions[layer] in ('keep_current', 'apply_draft')`.
    """
    import copy

    u_cur = str((current_geom or {}).get("units") or "").strip().lower()
    u_dr = str((draft_geom or {}).get("units") or "").strip().lower()
    crs_cur = str((current_geom or {}).get("coordinate_reference") or "").strip().lower()
    crs_dr = str((draft_geom or {}).get("coordinate_reference") or "").strip().lower()
    if (u_cur and u_dr and u_cur != u_dr) or (crs_cur and crs_dr and crs_cur != crs_dr):
        return {
            "status": "incompatible_calibration",
            "retained_from_current": [],
            "applied_from_draft": [],
            "identical_changes": [],
            "conflicts": [{"layer": "calibration", "conflict_type": "incompatible_calibration", "current_summary": f"{u_cur}/{crs_cur}", "draft_summary": f"{u_dr}/{crs_dr}"}],
            "resolved_conflicts": {},
            "has_unresolved_conflicts": True,
            "merged_geometry": None,
            "reason": f"Incompatible units/CRS between current ({u_cur}/{crs_cur}) and draft ({u_dr}/{crs_dr}).",
        }

    if replace_all_from_draft:
        return {
            "status": "explicit_full_replacement",
            "retained_from_current": [],
            "applied_from_draft": sorted(k for k in (draft_geom or {}).keys() if k not in ("units", "coordinate_reference", "synthetic")),
            "identical_changes": [],
            "conflicts": [],
            "resolved_conflicts": {},
            "has_unresolved_conflicts": False,
            "merged_geometry": copy.deepcopy(draft_geom),
            "reason": "Explicit full replacement from draft requested by engineer.",
        }

    resolutions = conflict_resolutions or {}
    merged: dict[str, Any] = copy.deepcopy(current_geom or {})
    retained_from_current: list[str] = []
    applied_from_draft: list[str] = []
    identical_changes: list[str] = []
    conflicts: list[dict[str, Any]] = []
    resolved_conflicts: dict[str, str] = {}

    meta_keys = {"units", "coordinate_reference", "synthetic"}
    all_keys = sorted((set((base_geom or {}).keys()) | set((current_geom or {}).keys()) | set((draft_geom or {}).keys())) - meta_keys)

    for k in all_keys:
        b_val = (base_geom or {}).get(k)
        c_val = (current_geom or {}).get(k)
        d_val = (draft_geom or {}).get(k)

        bc = _layer_canonical(b_val)
        cc = _layer_canonical(c_val)
        dc = _layer_canonical(d_val)

        cur_changed = cc != bc
        dr_changed = dc != bc

        if not cur_changed and not dr_changed:
            continue
        if cur_changed and not dr_changed:
            # Changed/added/deleted only in CURRENT -> preserve CURRENT
            if c_val is None:
                merged.pop(k, None)
            else:
                merged[k] = copy.deepcopy(c_val)
            retained_from_current.append(k)
        elif dr_changed and not cur_changed:
            # Changed/added/deleted only in DRAFT -> apply DRAFT
            if d_val is None:
                merged.pop(k, None)
            else:
                merged[k] = copy.deepcopy(d_val)
            applied_from_draft.append(k)
        elif cc == dc:
            # Both changed identically
            if d_val is None:
                merged.pop(k, None)
            else:
                merged[k] = copy.deepcopy(d_val)
            identical_changes.append(k)
        else:
            # Genuine conflict (divergent modification or delete-vs-modify)
            ctype = "delete_modify_conflict" if (c_val is None or d_val is None) else "divergent_modification"
            choice = resolutions.get(k)
            if choice == "keep_current":
                if c_val is None:
                    merged.pop(k, None)
                else:
                    merged[k] = copy.deepcopy(c_val)
                retained_from_current.append(k)
                resolved_conflicts[k] = "keep_current"
            elif choice == "apply_draft":
                if d_val is None:
                    merged.pop(k, None)
                else:
                    merged[k] = copy.deepcopy(d_val)
                applied_from_draft.append(k)
                resolved_conflicts[k] = "apply_draft"
            else:
                conflicts.append({
                    "layer": k,
                    "conflict_type": ctype,
                    "base_present": b_val is not None,
                    "current_present": c_val is not None,
                    "draft_present": d_val is not None,
                    "current_bbox": c_val.get("bbox") if isinstance(c_val, dict) else None,
                    "draft_bbox": d_val.get("bbox") if isinstance(d_val, dict) else None,
                })

    has_unresolved = len(conflicts) > 0
    return {
        "status": "conflicts_require_resolution" if has_unresolved else "clean_merge",
        "retained_from_current": retained_from_current,
        "applied_from_draft": applied_from_draft,
        "identical_changes": identical_changes,
        "conflicts": conflicts,
        "resolved_conflicts": resolved_conflicts,
        "has_unresolved_conflicts": has_unresolved,
        "merged_geometry": merged,
        "reason": (
            f"Unresolved reconciliation conflict(s) on: {', '.join(c['layer'] for c in conflicts)}. Explicit resolution required."
            if has_unresolved
            else f"3-way reconciliation ready: {len(retained_from_current)} retained from current, {len(applied_from_draft)} applied from draft."
        ),
    }


def compute_reconciliation_fingerprint(
    base_revision_id: str | None,
    current_revision_id: str | None,
    current_active_fingerprint: str,
    draft_revision_id: str,
    draft_fingerprint: str,
    replace_all_from_draft: bool,
    conflict_resolutions: dict[str, str] | None,
    merged_geometry: dict[str, Any] | None,
) -> str:
    """Bind engineer confirmation to the EXACT reviewed reconciliation mode, choices, and merged result."""
    payload = {
        "base_revision_id": base_revision_id or "",
        "current_revision_id": current_revision_id or "",
        "current_active_fingerprint": current_active_fingerprint or "",
        "draft_revision_id": draft_revision_id or "",
        "draft_fingerprint": draft_fingerprint or "",
        "reconciliation_mode": "explicit_full_replacement" if replace_all_from_draft else "three_way_merge",
        "replace_all_from_draft": bool(replace_all_from_draft),
        "conflict_resolutions": dict(sorted((conflict_resolutions or {}).items())),
        "merged_geometry_fingerprint": geometry_fingerprint_for_revision(merged_geometry or {}),
    }
    return compute_evidence_fingerprint(payload)


def build_reconciliation_preview(
    db: sqlite3.Connection,
    project_id: str,
    draft_row: sqlite3.Row,
    conflict_resolutions: dict[str, str] | None = None,
    replace_all_from_draft: bool = False,
) -> dict[str, Any]:
    """Compute a non-mutating 3-way reconciliation preview (or explicit full replacement preview)."""
    staleness = check_draft_staleness(db, project_id, draft_row)
    current_active_id, current_fp = get_active_revision_fingerprint(db, project_id)
    base_rev_id = staleness["draft_base_revision_id"] or ""
    draft_geom = json.loads(draft_row["site_geometry"] or "{}")
    draft_fp = geometry_fingerprint_for_revision(draft_geom)

    base_geom: dict[str, Any] = {}
    if base_rev_id:
        b_row = db.execute("SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?", (project_id, base_rev_id)).fetchone()
        if b_row:
            base_geom = json.loads(b_row[0] or "{}")
    current_geom: dict[str, Any] = {}
    if current_active_id:
        c_row = db.execute("SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?", (project_id, current_active_id)).fetchone()
        if c_row:
            current_geom = json.loads(c_row[0] or "{}")

    recon = compute_three_way_reconciliation(
        base_geom,
        current_geom,
        draft_geom,
        conflict_resolutions=conflict_resolutions,
        replace_all_from_draft=replace_all_from_draft,
    )
    normal_recon = compute_three_way_reconciliation(base_geom, current_geom, draft_geom, conflict_resolutions=conflict_resolutions) if replace_all_from_draft else recon
    discarded_current_only = list(normal_recon.get("retained_from_current") or []) if replace_all_from_draft else []
    recon_fp = compute_reconciliation_fingerprint(
        base_rev_id or None,
        current_active_id or None,
        current_fp,
        draft_row["id"],
        draft_fp,
        bool(replace_all_from_draft),
        conflict_resolutions,
        recon.get("merged_geometry"),
    )
    return {
        "draft_revision_id": draft_row["id"],
        "base_revision_id": base_rev_id or None,
        "current_revision_id": current_active_id or None,
        "is_stale": staleness["is_stale"],
        "current_active_fingerprint": current_fp,
        "draft_fingerprint": draft_fp,
        "reconciliation_mode": "explicit_full_replacement" if replace_all_from_draft else "three_way_merge",
        "replace_all_from_draft": bool(replace_all_from_draft),
        "conflict_resolutions": dict(sorted((conflict_resolutions or {}).items())),
        "discarded_current_only_layers": discarded_current_only,
        "reconciliation_fingerprint": recon_fp,
        **recon,
    }


def promote_draft_revision_tx(
    db: sqlite3.Connection,
    project_id: str,
    draft_row: sqlite3.Row,
    validation_summary: dict[str, Any],
    is_first_baseline: bool,
    force_reconcile: bool = False,
    expected_active_revision_id: str | None = None,
    expected_active_fingerprint: str | None = None,
    expected_draft_revision_id: str | None = None,
    expected_draft_fingerprint: str | None = None,
    expected_reconciliation_fingerprint: str | None = None,
    conflict_resolutions: dict[str, str] | None = None,
    replace_all_from_draft: bool = False,
    validate_fn: Any | None = None,
) -> dict[str, Any]:
    """Promote a validated draft revision to active using genuine 3-way reconciliation & exact preview binding."""
    staleness = check_draft_staleness(db, project_id, draft_row)
    current_active_id, current_fp = get_active_revision_fingerprint(db, project_id)
    draft_id = draft_row["id"]
    draft_geom = json.loads(draft_row["site_geometry"] or "{}")
    current_draft_fp = geometry_fingerprint_for_revision(draft_geom)

    if expected_active_revision_id is not None and expected_active_revision_id != (current_active_id or ""):
        raise StaleDraftConflictError(
            f"Active revision changed since preview (expected '{expected_active_revision_id}', current '{current_active_id}'). Refresh reconciliation preview before promoting.",
            details={"expected_active_revision_id": expected_active_revision_id, "current_active_revision_id": current_active_id},
        )
    if expected_active_fingerprint and current_fp and expected_active_fingerprint != current_fp:
        raise StaleDraftConflictError(
            "Active revision geometry changed since reconciliation preview was generated. Refresh reconciliation preview before promoting.",
            details={"expected_active_fingerprint": expected_active_fingerprint, "current_active_fingerprint": current_fp},
        )
    if expected_draft_revision_id is not None and expected_draft_revision_id != draft_id:
        raise StaleDraftConflictError(
            f"Draft revision mismatch (expected '{expected_draft_revision_id}', actual '{draft_id}').",
            details={"expected_draft_revision_id": expected_draft_revision_id, "actual_draft_revision_id": draft_id},
        )
    if expected_draft_fingerprint and current_draft_fp and expected_draft_fingerprint != current_draft_fp:
        raise StaleDraftConflictError(
            "Draft geometry changed since reconciliation preview was generated. Refresh reconciliation preview before promoting.",
            details={"expected_draft_fingerprint": expected_draft_fingerprint, "current_draft_fingerprint": current_draft_fp},
        )

    if staleness["is_stale"] and not force_reconcile:
        raise StaleDraftConflictError(
            staleness["stale_reason"] or "Draft is stale relative to the current active revision.",
            details=staleness,
        )
    if staleness["is_stale"] and force_reconcile:
        missing_pre = []
        if not expected_active_revision_id:
            missing_pre.append("expected_active_revision_id")
        if not expected_active_fingerprint:
            missing_pre.append("expected_active_fingerprint")
        if not expected_draft_revision_id:
            missing_pre.append("expected_draft_revision_id")
        if not expected_draft_fingerprint:
            missing_pre.append("expected_draft_fingerprint")
        if not expected_reconciliation_fingerprint:
            missing_pre.append("expected_reconciliation_fingerprint")
        if missing_pre:
            raise StaleDraftConflictError(
                f"Stale draft reconciliation requires explicit reviewed preview preconditions ({', '.join(missing_pre)}). "
                "Call GET/POST /revisions/{rev_id}/reconcile-preview first and pass all preview identifiers and fingerprints.",
                details={"missing_preconditions": missing_pre, **staleness},
            )

    final_geom = draft_geom
    final_val = validation_summary
    recon_summary: dict[str, Any] = {}
    original_base_id = staleness["draft_base_revision_id"] or draft_row["parent_revision_id"]

    if force_reconcile and staleness["is_stale"] and current_active_id:
        base_geom: dict[str, Any] = {}
        if original_base_id:
            b_row = db.execute("SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?", (project_id, original_base_id)).fetchone()
            if b_row:
                base_geom = json.loads(b_row[0] or "{}")
        c_row = db.execute("SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?", (project_id, current_active_id)).fetchone()
        current_geom = json.loads(c_row[0] or "{}") if c_row else {}

        recon = compute_three_way_reconciliation(
            base_geom,
            current_geom,
            draft_geom,
            conflict_resolutions=conflict_resolutions,
            replace_all_from_draft=replace_all_from_draft,
        )
        if recon["status"] == "incompatible_calibration":
            raise RevisionLifecycleError(recon["reason"])
        if recon["has_unresolved_conflicts"]:
            raise StaleDraftConflictError(recon["reason"], details=recon)
        final_geom = recon["merged_geometry"]
        actual_recon_fp = compute_reconciliation_fingerprint(
            original_base_id,
            current_active_id,
            current_fp,
            draft_id,
            current_draft_fp,
            bool(replace_all_from_draft),
            conflict_resolutions,
            final_geom,
        )
        if expected_reconciliation_fingerprint != actual_recon_fp:
            raise StaleDraftConflictError(
                "Promotion request does not match the exact reviewed reconciliation preview "
                "(mode, conflict resolutions, or merged geometry changed). Refresh reconciliation preview before promoting.",
                details={
                    "expected_reconciliation_fingerprint": expected_reconciliation_fingerprint,
                    "actual_reconciliation_fingerprint": actual_recon_fp,
                    "reconciliation_mode": "explicit_full_replacement" if replace_all_from_draft else "three_way_merge",
                },
            )
        if validate_fn is not None:
            final_val = validate_fn(final_geom)
            if not final_val.get("calibration_valid") or final_val.get("plot_boundary_status") != "valid" or final_val.get("invalid_layers"):
                raise RevisionLifecycleError(f"Merged geometry failed validation: {'; '.join(final_val.get('errors') or [])}")
        recon_summary = {
            "status": recon["status"],
            "original_base_revision_id": original_base_id,
            "reconciled_onto_revision_id": current_active_id,
            "retained_from_current": recon["retained_from_current"],
            "applied_from_draft": recon["applied_from_draft"],
            "identical_changes": recon["identical_changes"],
            "resolved_conflicts": recon["resolved_conflicts"],
            "replace_all_from_draft": replace_all_from_draft,
        }

    demote_current_active_revisions(db, project_id, keep_revision_id=draft_id)

    if force_reconcile and staleness["is_stale"] and current_active_id:
        db.execute(
            """UPDATE v2_revisions
               SET lifecycle_state = 'active', is_active = 1, is_baseline = ?,
                   parent_revision_id = ?, original_parent_revision_id = ?,
                   base_active_revision_id = ?, site_geometry = ?,
                   validation_summary = ?, reconciliation_summary = ?
               WHERE project_id = ? AND id = ?""",
            (
                1 if is_first_baseline else 0,
                current_active_id,
                original_base_id,
                current_active_id,
                json.dumps(final_geom),
                json.dumps(final_val),
                json.dumps(recon_summary),
                project_id,
                draft_id,
            ),
        )
    else:
        db.execute(
            """UPDATE v2_revisions
               SET lifecycle_state = 'active', is_active = 1, is_baseline = ?,
                   original_parent_revision_id = COALESCE(original_parent_revision_id, parent_revision_id),
                   validation_summary = ?
               WHERE project_id = ? AND id = ?""",
            (1 if is_first_baseline else 0, json.dumps(final_val), project_id, draft_id),
        )

    db.execute(
        "UPDATE v2_projects SET active_revision_id = ?, setup_status = 'ready', updated_at = ? WHERE id = ?",
        (draft_id, _now(), project_id),
    )
    inv = assert_project_revision_invariants(db, project_id)
    return {
        "invariant": inv,
        "staleness": staleness,
        "reconciled": bool(force_reconcile and staleness["is_stale"]),
        "merged_geometry": final_geom,
        "validation": final_val,
        "reconciliation_summary": recon_summary,
    }
