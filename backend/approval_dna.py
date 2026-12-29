"""Approval DNA — evidence-aware condition extraction, evaluation, and idempotent reopening.

Plotline V3 fixes:
  1. Uses backend/evidence_geometry.py: missing or invalid geometry yields `insufficient_evidence`
     and `observed_value = None` — NEVER `supported_by_available_evidence`.
  2. Deterministic evidence fingerprints prevent unchanged revisions from reopening resolved findings
     and preserve `reopened` status across repeated agent investigations without duplicating history.
  3. Generic threshold interpolation (uses actual condition `expected_value`, never hardcoded 18.0 / 5.5).
  4. Persists extracted conditions into `v2_conditions` and `v2_memory_nodes`/`v2_memory_edges`.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .engineering_units import compare_engineering_measurements
from .evidence_geometry import (
    compute_evidence_fingerprint,
    evaluate_intersection,
    normalize_geometry_for_fingerprint,
    validate_calibration,
    validate_geometry,
)
from .memory_graph import EngineeringMemoryGraph


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_revision_superseded(
    db: sqlite3.Connection,
    project_id: str,
    referenced_rev_id: str,
    active_rev_id: str,
) -> bool:
    """Return True if referenced_rev_id is an ancestor of active_rev_id via parent_revision_id lineage."""
    if not referenced_rev_id or not active_rev_id or referenced_rev_id == active_rev_id:
        return False
    visited: set[str] = set()
    cur = active_rev_id
    while cur and cur not in visited:
        visited.add(cur)
        row = db.execute(
            "SELECT parent_revision_id FROM v2_revisions WHERE project_id=? AND id=?",
            (project_id, cur),
        ).fetchone()
        if not row:
            break
        parent = row[0]
        if parent == referenced_rev_id:
            return True
        cur = parent
    return False


def extract_conditions_from_text(
    text: str,
    source_doc_id: str = "UNKNOWN",
    source_page: int = 1,
) -> list[dict[str, Any]]:
    """Extract structured approval condition statements directly from raw correspondence text."""
    results: list[dict[str, Any]] = []
    if not text:
        return results

    _u_map = {"mm": "mm", "millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm", "cm": "cm", "centimetre": "cm", "centimetres": "cm", "centimeter": "cm", "centimeters": "cm", "m": "metres", "metre": "metres", "metres": "metres", "meter": "metres", "meters": "metres"}
    _u_pat = r"(mm|millimetres?|millimeters?|cm|centimetres?|centimeters?|m|metres?|meters?)"

    for m in re.finditer(rf"driveway\s+centreline[^\n.]{{0,60}}(?:west\s+of|<=|not\s+exceed)\s*x?\s*=?\s*(\d+(?:\.\d+)?)\s*{_u_pat}\b", text, re.I):
        unit_tok = _u_map.get(m.group(2).lower(), "metres")
        results.append({
            "condition_type": "numeric_max",
            "field": "driveway_center_x_m",
            "subject_element_type": "driveway",
            "property_key": "driveway.center_x_m",
            "operator": "<=",
            "expected_value": float(m.group(1)),
            "unit": unit_tok,
            "source_document_id": source_doc_id,
            "source_page": source_page,
            "supporting_text": m.group(0).strip(),
        })
    for m in re.finditer(rf"(?:minimum\s+(?:driveway\s+)?(?:clear\s+)?width|clear\s+width\s*(?:>=|at\s+least|shall\s+be|of\s+at\s+least)|width\s*(?:>=|at\s+least))\s*(?:shall\s+be\s*)?(\d+(?:\.\d+)?)\s*{_u_pat}\b", text, re.I):
        unit_tok = _u_map.get(m.group(2).lower(), "metres")
        results.append({
            "condition_type": "numeric_min",
            "field": "driveway_width_m",
            "subject_element_type": "driveway",
            "property_key": "driveway.clear_width_m",
            "operator": ">=",
            "expected_value": float(m.group(1)),
            "unit": unit_tok,
            "source_document_id": source_doc_id,
            "source_page": source_page,
            "supporting_text": m.group(0).strip(),
        })
    for m in re.finditer(rf"accessible\s+(?:pedestrian\s+)?route\s+(?:clear\s+)?width\s*(?:>=|at\s+least|shall\s+be)\s*(\d+(?:\.\d+)?)\s*{_u_pat}\b", text, re.I):
        unit_tok = _u_map.get(m.group(2).lower(), "metres")
        results.append({
            "condition_type": "numeric_min",
            "field": "accessible_route_width_m",
            "subject_element_type": "accessible_route",
            "property_key": "accessible_route.minimum_width_m",
            "operator": ">=",
            "expected_value": float(m.group(1)),
            "unit": unit_tok,
            "source_document_id": source_doc_id,
            "source_page": source_page,
            "supporting_text": m.group(0).strip(),
        })
    for m in re.finditer(r"(?:no\s+uncoordinated\s+(?:2d\s+)?overlap[^\n.]+|corridor[^\n.]+must\s+remain\s+unobstructed)", text, re.I):
        results.append({
            "condition_type": "clearance",
            "field": "corridor_clearance",
            "operator": "intersects_none",
            "expected_value": "no_2d_overlap",
            "unit": "boolean",
            "source_document_id": source_doc_id,
            "source_page": source_page,
            "supporting_text": m.group(0).strip(),
        })
    for m in re.finditer(r"\b(?:subject\s+to|on\s+condition\s+that|conditional\s+(?:upon|on)|contingent\s+(?:upon|on)|only\s+(?:if|after|when)|provided\s+(?:that)?|unless)\s+([^.;\n]+)", text, re.I):
        results.append({
            "condition_type": "document_required",
            "field": "supporting_document",
            "operator": "requires",
            "expected_value": m.group(1).strip(),
            "unit": None,
            "source_document_id": source_doc_id,
            "source_page": source_page,
            "supporting_text": m.group(0).strip(),
        })
    return results


_FIELD_TO_PROP = {
    "driveway_center_x_m": ("driveway", "driveway.center_x_m"),
    "driveway_width_m": ("driveway", "driveway.clear_width_m"),
    "accessible_route_width_m": ("accessible_route", "accessible_route.minimum_width_m"),
    "corridor_clearance": ("corridor", None),
    "supporting_document": ("document", None),
}


def persist_extracted_conditions(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    conditions: list[dict[str, Any]],
) -> int:
    """Persist validated extracted conditions into v2_conditions and memory graph as unverified_extracted records."""
    mg = EngineeringMemoryGraph(db, project_id)
    ts = _now()
    cols = {r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()}
    has_v4_cols = "verification_state" in cols
    inserted = 0
    for c in conditions:
        quote = str(c.get("supporting_text", "")).strip()
        if not quote:
            continue
        cid = f"EXT-{compute_evidence_fingerprint({'p': project_id, 'd': c.get('source_document_id'), 'q': quote})[:8].upper()}"
        exists = db.execute("SELECT id FROM v2_conditions WHERE project_id=? AND id=?", (project_id, cid)).fetchone()
        if exists:
            continue
        subj_type, prop_key = _FIELD_TO_PROP.get(str(c.get("field", "")), (None, None))
        if has_v4_cols:
            db.execute(
                """INSERT INTO v2_conditions
                   (id, project_id, source_document_id, source_document_name, source_page,
                    supporting_text, referenced_drawing, referenced_revision, related_element_ids,
                    condition_type, operator, expected_value, observed_value, evidence_status,
                    recorded_revision, recorded_at, dependencies, reassessment_history, info_category,
                    subject_element_type, property_key, expected_unit, verification_state)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?, '[]', ?, ?, ?, NULL, 'insufficient_evidence', ?, ?, '[]', '[]', 'ai_inferred', ?, ?, ?, 'unverified_extracted')""",
                (
                    cid, project_id, c.get("source_document_id", "UNKNOWN"),
                    c.get("source_document_id", "Extracted document"), int(c.get("source_page", 1)),
                    quote, revision_id, c.get("condition_type", "document_required"),
                    c.get("operator"), json.dumps(c.get("expected_value")), revision_id, ts,
                    subj_type, prop_key, c.get("unit"),
                ),
            )
        else:
            db.execute(
                """INSERT INTO v2_conditions
                   (id, project_id, source_document_id, source_document_name, source_page,
                    supporting_text, referenced_drawing, referenced_revision, related_element_ids,
                    condition_type, operator, expected_value, observed_value, evidence_status,
                    recorded_revision, recorded_at, dependencies, reassessment_history, info_category)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?, '[]', ?, ?, ?, NULL, 'insufficient_evidence', ?, ?, '[]', '[]', 'ai_inferred')""",
                (
                    cid, project_id, c.get("source_document_id", "UNKNOWN"),
                    c.get("source_document_id", "Extracted document"), int(c.get("source_page", 1)),
                    quote, revision_id, c.get("condition_type", "document_required"),
                    c.get("operator"), json.dumps(c.get("expected_value")), revision_id, ts,
                ),
            )
        mg.add_node(cid, "condition", quote[:68], revision_id, {"extraction": "text_parsed", "verification_state": "unverified_extracted"})
        if c.get("source_document_id"):
            mg.add_edge(cid, c["source_document_id"], "supported_by", revision_id, {"page": c.get("source_page", 1), "quote": quote}, "ai_inferred")
        inserted += 1
    return inserted


def _layer_fp(site_geom: dict[str, Any], key: str) -> dict[str, Any]:
    return normalize_geometry_for_fingerprint(site_geom.get(key))


def _measure_layer_width_m(site_geom: dict[str, Any], key: str) -> float | None:
    raw = site_geom.get(key)
    v = validate_geometry(raw)
    if v["status"] != "valid" or v["shape"] is None:
        return None
    if isinstance(raw, dict) and raw.get("width_m") is not None:
        return round(float(raw["width_m"]), 3)
    minx, miny, maxx, maxy = v["shape"].bounds
    return round(float(min(maxx - minx, maxy - miny)), 3)


def _infer_property_key(ctype: str, op: str | None, related_els: list[str], supporting_text: str) -> str | None:
    """Fallback property binding for legacy pre-V4 rows without explicit property_key."""
    tl = (supporting_text or "").lower()
    if ctype == "numeric_max" and op == "<=":
        return "driveway.center_x_m"
    if ctype == "numeric_min" and op == ">=":
        if "accessible" in tl or "EL-ACC-BRANCH" in related_els:
            return "accessible_route.minimum_width_m"
        if "pedestrian" in tl:
            return "pedestrian_route.clear_width_m"
        if "emergency" in tl or "EL-EMERGENCY" in related_els:
            return "emergency_corridor.clear_width_m"
        return "driveway.clear_width_m"
    if ctype == "clearance" and ("EL-WATER" in related_els or "water" in tl):
        return "water_corridor.non_overlap"
    if ctype == "clearance" and ("EL-EMERGENCY" in related_els or "emergency" in tl):
        return "emergency_corridor.non_overlap"
    if ctype == "continuity" or "EL-ACC-BRANCH" in related_els:
        return "accessible_route.continuity"
    return None


def _eval_numeric_property(
    observed: float | None,
    observed_unit: str | None,
    op: str | None,
    expected: Any,
    expected_unit: str | None,
    discipline: str,
    element_label: str,
    prop_label: str,
    missing_reason: str,
    allow_negative: bool = False,
) -> tuple[Any, str, str, str, str, str, dict[str, Any] | None]:
    if observed is None or expected is None:
        return None, "insufficient_evidence", missing_reason, discipline, element_label, "medium", None
    cmp_res = compare_engineering_measurements(
        observed,
        observed_unit or "metres",
        op,
        expected,
        expected_unit or observed_unit or "metres",
        allow_negative=allow_negative,
    )
    if cmp_res["status"] != "ok" or cmp_res["satisfied"] is None:
        return (
            observed,
            "insufficient_evidence",
            f"Cannot evaluate {prop_label}: {cmp_res.get('reason')}",
            discipline,
            element_label,
            "medium",
            cmp_res,
        )
    fmt = cmp_res["formatted_comparison"]
    if not cmp_res["satisfied"]:
        return (
            observed,
            "reassessment_required",
            f"Previous condition requires reassessment. Observed {prop_label} fails documented constraint ({fmt}).",
            discipline,
            element_label,
            "high",
            cmp_res,
        )
    return (
        observed,
        "supported_by_available_evidence",
        f"Available evidence remains consistent with documented condition ({prop_label}: {fmt}).",
        discipline,
        element_label,
        "low",
        cmp_res,
    )


def evaluate_conditions_for_revision(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    site_geom: dict[str, Any],
    persist: bool = True,
) -> dict[str, Any]:
    """Evaluate all ApprovalCondition records with typed property binding, strict evidence checking & idempotent reopening."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()}
    has_v4_cols = "property_key" in cols
    select_extra = ", subject_element_type, property_key, expected_unit, verification_state" if has_v4_cols else ""
    rows = db.execute(
        f"""SELECT id, source_document_id, source_document_name, source_page, supporting_text,
                   referenced_drawing, referenced_revision, related_element_ids,
                   condition_type, operator, expected_value, observed_value,
                   evidence_status, recorded_revision, reassessment_history, info_category
                   {select_extra}
            FROM v2_conditions WHERE project_id=? ORDER BY id""",
        (project_id,),
    ).fetchall()

    cal = validate_calibration(site_geom)
    units = cal["units"] if cal["valid"] else None
    crs = cal["coordinate_reference"] if cal["valid"] else None
    dv_raw = site_geom.get("driveway")
    dv_val = validate_geometry(dv_raw)
    dv_valid = dv_val["status"] == "valid"
    dv_center_x: float | None = None
    dv_width: float | None = None
    if dv_valid and dv_val["shape"] is not None:
        minx, _, maxx, _ = dv_val["shape"].bounds
        dv_center_x = round(float(dv_raw.get("center_x_m", (minx + maxx) / 2.0)), 3)
        dv_width = round(float(dv_raw.get("width_m", maxx - minx)), 3)

    water_inter = evaluate_intersection(dv_raw, site_geom.get("water_corridor"), "driveway", "water_corridor", units, crs)
    cross_inter = evaluate_intersection(dv_raw, site_geom.get("pedestrian_crossing"), "driveway", "pedestrian_crossing", units, crs)
    branch_inter = evaluate_intersection(dv_raw, site_geom.get("accessible_route_branch"), "driveway", "accessible_route_branch", units, crs)
    emg_inter = evaluate_intersection(dv_raw, site_geom.get("emergency_corridor"), "driveway", "emergency_corridor", units, crs)

    evaluated: list[dict[str, Any]] = []
    findings_to_upsert: list[dict[str, Any]] = []
    ts = _now()

    for r in rows:
        cid, src_doc_id, src_doc_name, src_page, supporting_text = r[0], r[1], r[2], r[3], r[4]
        ref_drawing, ref_rev = r[5], r[6]
        related_els = json.loads(r[7]) if r[7] else []
        ctype, op = r[8], r[9]
        expected = json.loads(r[10]) if r[10] is not None else None
        prev_observed = json.loads(r[11]) if r[11] is not None else None
        prev_status = r[12]
        recorded_rev = r[13]
        history = json.loads(r[14]) if r[14] else []
        info_cat = r[15]
        subject_element_type = r[16] if has_v4_cols else None
        explicit_prop_key = r[17] if has_v4_cols else None
        expected_unit = (r[18] if has_v4_cols else None) or "metres"
        verification_state = (r[19] if has_v4_cols else None) or "verified"

        prop_key = explicit_prop_key or _infer_property_key(ctype, op, related_els, supporting_text)
        observed: Any = None
        new_status = "supported_by_available_evidence"
        reason = "Available evidence remains consistent with the documented condition."
        discipline = "coordination"
        element_affected = "Engineering Element"
        action = "No additional action required under currently modelled evidence."
        severity = "low"
        unit_eval: dict[str, Any] | None = None
        fp_layers: dict[str, Any] = {"dv": _layer_fp(site_geom, "driveway")}

        # Inactive lifecycle states MUST NEVER produce active reassessment findings
        if verification_state in ("rejected", "superseded", "invalidated"):
            new_status = "superseded"
            reason = f"Condition is '{verification_state}' and excluded from active engineering evaluation."
            action = "No action required unless condition is formally reinstated."
            severity = "low"
            if persist:
                db.execute(
                    """UPDATE v2_conditions
                       SET observed_value=?, evidence_status=?, reassessment_history=?
                       WHERE project_id=? AND id=?""",
                    (json.dumps(None), "superseded", json.dumps(history), project_id, cid),
                )
                ex_f = db.execute(
                    "SELECT id, payload, verification_status, engineer_note FROM v2_findings WHERE project_id=? AND finding_key=?",
                    (project_id, f"cond:{cid}"),
                ).fetchone()
                if ex_f and ex_f[2] != "superseded":
                    ef_id, ef_raw, ef_st, ef_note = ex_f
                    ef_p = json.loads(ef_raw or "{}")
                    pr = list(ef_p.get("prior_resolutions", []))
                    if ef_st == "resolved_by_engineer":
                        pr.append({"superseded_at": ts, "previous_status": ef_st, "previous_note": ef_note, "reason": f"Condition {cid} became {verification_state}."})
                    ef_p["prior_resolutions"] = pr
                    ef_p["verification_status"] = "superseded"
                    ef_p["reason_for_reassessment"] = reason
                    db.execute(
                        "UPDATE v2_findings SET payload=?, verification_status='superseded', updated_at=? WHERE project_id=? AND id=?",
                        (json.dumps(ef_p), ts, project_id, ef_id),
                    )
            evaluated.append({
                "id": cid, "project_id": project_id, "source_document_id": src_doc_id,
                "source_document_name": src_doc_name, "source_page": src_page,
                "supporting_text": supporting_text, "referenced_drawing": ref_drawing,
                "referenced_revision": ref_rev, "related_element_ids": related_els,
                "condition_type": ctype, "operator": op, "expected_value": expected,
                "expected_unit": expected_unit, "subject_element_type": subject_element_type,
                "property_key": prop_key, "verification_state": verification_state,
                "observed_value": None, "evidence_status": "superseded",
                "evidence_fingerprint": None, "recorded_revision": recorded_rev,
                "reassessment_history": history, "info_category": info_cat,
                "assessment_summary": reason, "unit_evaluation": None,
            })
            continue

        if prop_key == "driveway.center_x_m":
            obs_in = dv_center_x if (dv_valid and cal["valid"]) else None
            observed, new_status, reason, discipline, element_affected, severity, unit_eval = _eval_numeric_property(
                obs_in, units, op or "<=", expected, expected_unit, "roads", "Main Vehicle Driveway", "driveway centre x",
                "Cannot evaluate maximum coordinate condition — valid driveway geometry, units, or CRS missing.",
                allow_negative=True,
            )
            action = f"Relocate driveway to satisfy x {op or '<='} {expected} {expected_unit}." if new_status == "reassessment_required" else "Provide calibrated driveway geometry."

        elif prop_key == "driveway.clear_width_m":
            obs_in = dv_width if (dv_valid and cal["valid"]) else None
            observed, new_status, reason, discipline, element_affected, severity, unit_eval = _eval_numeric_property(
                obs_in, units, op or ">=", expected, expected_unit, "roads", "Main Vehicle Driveway", "driveway clear width",
                "Cannot evaluate minimum driveway width — valid driveway geometry, units, or CRS missing.",
            )
            action = f"Adjust driveway width to satisfy {op or '>='} {expected} {expected_unit}." if new_status == "reassessment_required" else "Provide calibrated driveway geometry."

        elif prop_key == "accessible_route.minimum_width_m":
            fp_layers["branch"] = _layer_fp(site_geom, "accessible_route_branch")
            obs_w = _measure_layer_width_m(site_geom, "accessible_route_branch") if cal["valid"] else None
            observed, new_status, reason, discipline, element_affected, severity, unit_eval = _eval_numeric_property(
                obs_w, units, op or ">=", expected, expected_unit, "accessibility", "Accessible Pedestrian Route", "accessible route clear width",
                "Cannot evaluate accessible route width — accessible_route_branch geometry, units, or CRS missing.",
            )
            action = f"Widen accessible pedestrian route to satisfy {op or '>='} {expected} {expected_unit}." if new_status == "reassessment_required" else "Supply calibrated accessible route geometry."

        elif prop_key == "pedestrian_route.clear_width_m":
            fp_layers["ped"] = _layer_fp(site_geom, "pedestrian_route_main")
            obs_w = _measure_layer_width_m(site_geom, "pedestrian_route_main") if cal["valid"] else None
            observed, new_status, reason, discipline, element_affected, severity, unit_eval = _eval_numeric_property(
                obs_w, units, op or ">=", expected, expected_unit, "accessibility", "Pedestrian Route", "pedestrian route clear width",
                "Cannot evaluate pedestrian route width — pedestrian_route_main geometry, units, or CRS missing.",
            )
            action = f"Widen pedestrian route to satisfy {op or '>='} {expected} {expected_unit}." if new_status == "reassessment_required" else "Supply calibrated pedestrian route geometry."

        elif prop_key == "emergency_corridor.clear_width_m":
            fp_layers["emergency"] = _layer_fp(site_geom, "emergency_corridor")
            obs_w = _measure_layer_width_m(site_geom, "emergency_corridor") if cal["valid"] else None
            observed, new_status, reason, discipline, element_affected, severity, unit_eval = _eval_numeric_property(
                obs_w, units, op or ">=", expected, expected_unit, "emergency_access", "Emergency Access Corridor", "emergency corridor clear width",
                "Cannot evaluate emergency corridor width — emergency_corridor geometry, units, or CRS missing.",
            )
            action = f"Restore emergency corridor clear width {op or '>='} {expected} {expected_unit}." if new_status == "reassessment_required" else "Supply calibrated emergency corridor geometry."

        elif prop_key == "water_corridor.non_overlap":
            discipline = "utilities_water"
            element_affected = "Water Corridor"
            fp_layers["water"] = _layer_fp(site_geom, "water_corridor")
            if water_inter["evaluation_status"] != "valid":
                observed = None
                new_status = "insufficient_evidence"
                reason = f"Cannot evaluate water corridor clearance — {water_inter['reason']}"
                action = "Supply valid driveway and water corridor geometry."
                severity = "medium"
            elif water_inter["intersection_confirmed"]:
                w_area = water_inter["overlap_area_m2"]
                observed = f"2d_overlap_{w_area:.1f}sqm"
                new_status = "reassessment_required"
                reason = (
                    f"Supporting evidence is inconsistent with the revised design. "
                    f"2D driveway footprint overlaps water corridor by {w_area:.1f} m². "
                    "Vertical depth/clearance data unavailable — additional utility investigation required."
                )
                action = "Submit updated utility crossing drawing with invert levels and slab protection assessment."
                severity = "high"
            else:
                observed = "no_2d_overlap"

        elif prop_key == "accessible_route.continuity":
            discipline = "accessibility"
            element_affected = "Accessible Pedestrian Route"
            fp_layers["crossing"] = _layer_fp(site_geom, "pedestrian_crossing")
            fp_layers["branch"] = _layer_fp(site_geom, "accessible_route_branch")
            if cross_inter["evaluation_status"] != "valid" or branch_inter["evaluation_status"] != "valid":
                observed = None
                new_status = "insufficient_evidence"
                reason = "Cannot verify accessible pedestrian route continuity — required geometry layer(s) missing or invalid."
                action = "Supply valid driveway, pedestrian crossing, and accessible branch geometry."
                severity = "medium"
            else:
                continuous = not (cross_inter["intersection_confirmed"] or branch_inter["intersection_confirmed"])
                observed = continuous
                if not continuous:
                    new_status = "reassessment_required"
                    parts = []
                    if cross_inter["intersection_confirmed"]:
                        parts.append(f"pedestrian crossing ({cross_inter['overlap_area_m2']:.1f} m²)")
                    if branch_inter["intersection_confirmed"]:
                        parts.append(f"accessible branch ({branch_inter['overlap_area_m2']:.1f} m²)")
                    reason = f"Previous condition requires reassessment. Driveway interferes with {' and '.join(parts)}."
                    action = "Preserve continuous step-free accessible route and verify kerb-cut separation."
                    severity = "high"

        elif prop_key == "emergency_corridor.non_overlap":
            discipline = "emergency_access"
            element_affected = "Emergency Access Corridor"
            fp_layers["emergency"] = _layer_fp(site_geom, "emergency_corridor")
            if emg_inter["evaluation_status"] != "valid":
                observed = None
                new_status = "insufficient_evidence"
                reason = f"Cannot evaluate emergency access clearance — {emg_inter['reason']}"
                action = "Supply valid driveway and emergency access corridor geometry."
                severity = "medium"
            elif emg_inter["intersection_confirmed"]:
                e_area = emg_inter["overlap_area_m2"]
                observed = f"2d_overlap_{e_area:.1f}sqm"
                new_status = "reassessment_required"
                reason = f"Previous condition requires reassessment. Driveway overlaps protected emergency access corridor by {e_area:.1f} m²."
                action = "Restore unobstructed emergency access corridor."
                severity = "high"
            else:
                observed = "no_2d_overlap"
        else:
            observed = None
            new_status = "insufficient_evidence"
            reason = "Condition requires manual engineering property binding or supporting document verification."
            action = "Review condition text and bind an applicable geometry property."
            severity = "medium"

        # Deterministic vertex-sensitive evidence fingerprint
        evidence_fp = compute_evidence_fingerprint({
            "cid": cid,
            "prop_key": prop_key,
            "expected": expected,
            "observed": observed,
            "layers": fp_layers,
        })

        if prev_observed != observed or prev_status != new_status:
            history.append({
                "timestamp": ts,
                "revision_id": revision_id,
                "previous_observed": prev_observed,
                "new_observed": observed,
                "previous_status": prev_status,
                "new_status": new_status,
                "evidence_fingerprint": evidence_fp,
                "reason": reason,
            })

        if persist:
            db.execute(
                """UPDATE v2_conditions
                   SET observed_value=?, evidence_status=?, reassessment_history=?
                   WHERE project_id=? AND id=?""",
                (json.dumps(observed), new_status, json.dumps(history), project_id, cid),
            )

        evaluated.append({
            "id": cid,
            "project_id": project_id,
            "source_document_id": src_doc_id,
            "source_document_name": src_doc_name,
            "source_page": src_page,
            "supporting_text": supporting_text,
            "referenced_drawing": ref_drawing,
            "referenced_revision": ref_rev,
            "related_element_ids": related_els,
            "condition_type": ctype,
            "operator": op,
            "expected_value": expected,
            "observed_value": observed,
            "evidence_status": new_status,
            "evidence_fingerprint": evidence_fp,
            "recorded_revision": recorded_rev,
            "reassessment_history": history,
            "info_category": info_cat,
            "subject_element_type": subject_element_type,
            "property_key": prop_key,
            "expected_unit": expected_unit,
            "verification_state": verification_state,
            "unit_evaluation": unit_eval,
            "assessment_summary": reason,
        })

        # Unverified extracted / pending_review conditions stay preliminary — do NOT promote into authoritative findings!
        if verification_state == "verified" and new_status == "supported_by_available_evidence" and persist:
            ex_open = db.execute(
                "SELECT id, payload, verification_status FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, f"cond:{cid}"),
            ).fetchone()
            if ex_open and ex_open[2] not in ("resolved_by_engineer", "superseded"):
                ep = json.loads(ex_open[1] or "{}")
                ep["current_observed_value"] = observed
                ep["evidence_fingerprint"] = evidence_fp
                ep["updated_at"] = ts
                db.execute(
                    "UPDATE v2_findings SET revision_id=?, payload=?, updated_at=? WHERE project_id=? AND id=?",
                    (revision_id, json.dumps(ep), ts, project_id, ex_open[0]),
                )
        elif verification_state == "verified" and new_status != "supported_by_available_evidence":
            findings_to_upsert.append({
                "finding_key": f"cond:{cid}",
                "revision_id": revision_id,
                "title": f"{cid}: {element_affected} requires reassessment",
                "element_affected": element_affected,
                "element_id": related_els[0] if related_els else "EL-DRIVEWAY",
                "discipline": discipline,
                "previous_observed_value": prev_observed,
                "current_observed_value": observed,
                "original_condition": supporting_text,
                "condition_id": cid,
                "source_document_id": src_doc_id,
                "source_document_name": src_doc_name,
                "source_page": src_page,
                "supporting_text": supporting_text,
                "reason_for_reassessment": reason,
                "recommended_action": action,
                "verification_status": new_status,
                "evidence_fingerprint": evidence_fp,
                "info_category": "observed_property" if dv_valid else "ai_inferred",
                "severity": severity,
            })

    reopened_count = 0
    created_count = 0
    if persist:
        mg = EngineeringMemoryGraph(db, project_id)
        for fdata in findings_to_upsert:
            new_fp = fdata["evidence_fingerprint"]
            existing = db.execute(
                "SELECT id, payload, verification_status, engineer_note, linked_response_id FROM v2_findings WHERE project_id=? AND finding_key=?",
                (project_id, fdata["finding_key"]),
            ).fetchone()
            if existing:
                old_id, old_payload_raw, old_status, old_note, old_resp = existing
                old_payload = json.loads(old_payload_raw)
                prior_resolutions = list(old_payload.get("prior_resolutions", []))
                resolved_fp = old_payload.get("resolved_fingerprint")
                reopened_fp = old_payload.get("reopened_fingerprint")
                last_fp = old_payload.get("evidence_fingerprint")

                # IDEMPOTENT STATE MACHINE
                if old_status == "resolved_by_engineer":
                    if resolved_fp == new_fp:
                        # Unchanged material evidence -> preserve resolution!
                        continue
                    # Material evidence changed -> reopen and preserve prior resolution!
                    prior_resolutions.append({
                        "reopened_at": ts,
                        "reopened_by_revision": revision_id,
                        "previous_status": old_status,
                        "previous_note": old_note,
                        "previous_response_id": old_resp,
                        "previous_value": old_payload.get("current_observed_value"),
                        "new_value": fdata["current_observed_value"],
                        "previous_fingerprint": resolved_fp,
                        "new_fingerprint": new_fp,
                        "reason": f"Subsequent revision {revision_id} materially changed supporting evidence.",
                    })
                    target_status = "reopened"
                    reopened_fp = new_fp
                    reopened_count += 1
                    db.execute(
                        """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
                           VALUES (?, ?, 'finding_reopened', 'plotline_approval_dna', ?, ?, ?)""",
                        (
                            uuid.uuid4().hex, project_id,
                            f"Reopened {fdata['finding_key']} after revision {revision_id} changed material evidence. Prior resolution preserved.",
                            json.dumps({"finding_id": old_id, "revision_id": revision_id, "evidence_fingerprint": new_fp}),
                            ts,
                        ),
                    )
                elif old_status == "reopened":
                    # Preserve `reopened` state across repeated investigations (never overwrite back to reassessment_required!)
                    target_status = "reopened"
                    if reopened_fp == new_fp:
                        continue
                    reopened_fp = new_fp
                elif old_status in ("awaiting_engineer_confirmation", "awaiting_corrected_document", "awaiting_response", "contradictory_evidence") and last_fp == new_fp:
                    # Do not wipe out pending response workflow state when evidence hasn't changed
                    continue
                else:
                    target_status = fdata["verification_status"]

                updated_payload = {
                    **old_payload,
                    **fdata,
                    "id": old_id,
                    "project_id": project_id,
                    "prior_resolutions": prior_resolutions,
                    "verification_status": target_status,
                    "reopened_fingerprint": reopened_fp,
                    "updated_at": ts,
                }
                db.execute(
                    """UPDATE v2_findings
                       SET revision_id=?, payload=?, verification_status=?, updated_at=?
                       WHERE project_id=? AND id=?""",
                    (revision_id, json.dumps(updated_payload), target_status, ts, project_id, old_id),
                )
            else:
                new_id = f"FND-{uuid.uuid4().hex[:8]}"
                payload = {
                    **fdata,
                    "id": new_id,
                    "project_id": project_id,
                    "prior_resolutions": [],
                    "linked_response_id": None,
                    "engineer_note": "",
                    "updated_at": ts,
                }
                db.execute(
                    """INSERT INTO v2_findings
                       (id, project_id, finding_key, revision_id, payload, verification_status, linked_response_id, engineer_note, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, NULL, '', ?)""",
                    (new_id, project_id, fdata["finding_key"], revision_id, json.dumps(payload), fdata["verification_status"], ts),
                )
                mg.add_node(new_id, "finding", fdata["title"], revision_id, {"discipline": fdata["discipline"]})
                mg.add_edge(new_id, fdata["condition_id"], "conflicts_with", revision_id, {"reason": fdata["reason_for_reassessment"]}, "observed_property")
                created_count += 1

    # Detect stale supporting docs using explicit revision lineage (not hardcoded REV-06)
    stale_docs = []
    docs = db.execute(
        """SELECT id, title, drawing_id, discipline, referenced_drawing, referenced_revision
           FROM v2_documents WHERE project_id=? AND role IN ('road', 'utility', 'supporting')
           AND referenced_revision IS NOT NULL""",
        (project_id,),
    ).fetchall()
    for d in docs:
        if is_revision_superseded(db, project_id, d[5], revision_id):
            superseded = db.execute(
                "SELECT id FROM v2_documents WHERE project_id=? AND drawing_id=? AND revision_id=?",
                (project_id, d[2], revision_id),
            ).fetchone()
            stale_docs.append({
                "document_id": d[0],
                "title": d[1],
                "drawing_id": d[2],
                "discipline": d[3],
                "referenced_revision": d[5],
                "active_revision": revision_id,
                "has_updated_issue": bool(superseded),
            })

    active_eval = [c for c in evaluated if c.get("verification_state", "verified") == "verified"]
    return {
        "project_id": project_id,
        "revision_id": revision_id,
        "conditions": evaluated,
        "reassessment_required_count": sum(1 for c in active_eval if c["evidence_status"] not in ("supported_by_available_evidence", "superseded")),
        "insufficient_evidence_count": sum(1 for c in active_eval if c["evidence_status"] == "insufficient_evidence"),
        "supported_count": sum(1 for c in active_eval if c["evidence_status"] == "supported_by_available_evidence"),
        "unverified_count": sum(1 for c in evaluated if c.get("verification_state") in ("unverified_extracted", "pending_review")),
        "rejected_count": sum(1 for c in evaluated if c.get("verification_state") in ("rejected", "superseded", "invalidated")),
        "findings_created": created_count,
        "findings_reopened": reopened_count,
        "stale_supporting_documents": stale_docs,
        "disclaimer": "Review support only. Plotline does not declare any authority approval legally invalid or issue official approvals.",
    }
