"""Reverse Design & Isolated Scenario Simulation Engine (Plotline V4).

Fixes over V3:
  1. Uses explicit frontage geometry (`extract_permitted_frontages`) with local tangent and
     inward normal vectors instead of assuming frontage lies at `min_y` or axis-aligned rectangles.
  2. Separates `internal_footprint`, `external_footprint`, and `boundary_connection`, and
     requires FULL internal containment (>= 99% inside `plot_boundary`) plus exclusion clearance.
  3. Validates calibration (`units`, `coordinate_reference`) and EVERY mandatory constraint layer
     via `evidence_geometry.validate_geometry` — never Python dict truthiness.
  4. Never guesses a valid frontage from a bounding box alone: returns
     `manual_review_required` / `manual_frontage_selection_required` when unestablished.
  5. Preserves requested width & position in `parse_nl_request` without silent clamping to [0, 60].
"""
from __future__ import annotations

import copy
import re
import uuid
from typing import Any

from shapely.geometry import shape

from .community_impact import evaluate_community_impact
from .engineering_units import convert_value
from .evidence_geometry import (
    construct_frontage_driveway,
    extract_permitted_frontages,
    extract_plot_bounds,
    validate_calibration,
    validate_geometry,
)
from .independent_verifier import verify_candidate_geometry_independently

DEFAULT_WEIGHTS = {
    "infra_impact": 0.45,
    "affected_reviews": 0.25,
    "distance_from_request": 0.15,
    "coordination_effort": 0.15,
}

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
}

REQUIRED_CONSTRAINT_LAYERS = (
    "plot_boundary",
    "emergency_corridor",
    "accessible_route_branch",
    "pedestrian_crossing",
    "water_corridor",
    "electrical_corridor",
)


MIN_SUPPORTED_DRIVEWAY_WIDTH_M = 2.0
MAX_SUPPORTED_DRIVEWAY_WIDTH_M = 20.0
MAX_CANDIDATES = 10


def _mask_span(text: str, start: int, end: int) -> str:
    return text[:start] + (" " * (end - start)) + text[end:]


def validate_design_parameters(
    width_m: float | None = None,
    num_candidates: int | None = None,
) -> list[str]:
    """Shared syntactic parameter validator for numeric and natural-language design requests."""
    errs: list[str] = []
    if width_m is not None:
        if width_m <= 0:
            errs.append(f"Requested width {width_m:.2f} m must be greater than zero (supported range [{MIN_SUPPORTED_DRIVEWAY_WIDTH_M:.1f}, {MAX_SUPPORTED_DRIVEWAY_WIDTH_M:.1f}] m).")
        elif width_m < MIN_SUPPORTED_DRIVEWAY_WIDTH_M or width_m > MAX_SUPPORTED_DRIVEWAY_WIDTH_M:
            errs.append(f"Requested width {width_m:.2f} m is outside supported range [{MIN_SUPPORTED_DRIVEWAY_WIDTH_M:.1f}, {MAX_SUPPORTED_DRIVEWAY_WIDTH_M:.1f}] m.")
    if num_candidates is not None:
        if num_candidates <= 0 or num_candidates > MAX_CANDIDATES:
            errs.append(f"Requested candidate count {num_candidates} is outside supported range [1, {MAX_CANDIDATES}].")
    return errs


def parse_nl_request(
    request_text: str,
    current_center_x: float,
    current_width_m: float = 6.0,
    plot_min_x: float | None = None,
    plot_max_x: float | None = None,
) -> dict[str, Any]:
    """Span-disjoint natural language engineering request parser with unit conversion & strict provenance.

    Never substitutes default width or clamps candidate count when an explicit parameter is invalid.
    """
    raw = (request_text or "").strip()
    masked = raw.lower()
    target_center = float(current_center_x)
    width: float | None = float(current_width_m)
    num_candidates: int | None = 3
    mode = "optimize"
    width_explicit = False
    center_explicit = False
    width_status = "omitted"
    position_status = "omitted"
    candidate_count_status = "omitted"
    raw_requested_width: float | None = None
    raw_requested_unit: str | None = None
    normalised_requested_width_m: float | None = None
    raw_requested_center_x: float | None = None
    provenance: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    known_unit_pat = r"(mm|millimetres?|millimeters?|cm|centimetres?|centimeters?|m|metres?|meters?)"
    any_unit_pat = r"([a-z]+)"

    # 1. Detect explicit preserve-width phrase first
    m_keep_w = re.search(r"\b(?:without\s+changing\s+(?:the\s+)?width|keep(?:ing)?\s+(?:the\s+)?(?:existing|current)\s+width)\b", masked)
    preserve_width = bool(m_keep_w)
    if m_keep_w:
        width_status = "valid"
        provenance["width_m"] = {"source": "preserved_existing", "span": m_keep_w.group(0)}
        masked = _mask_span(masked, m_keep_w.start(), m_keep_w.end())

    # 2. Extract ALL WIDTH spans BEFORE position spans so "Widen to 8 m" NEVER leaks into center_x
    #    and conflicting widths ("width 6 m and width 9 m") or negative/unsupported units are caught!
    if not preserve_width:
        width_patterns = [
            rf"\b(?:widen(?:\s+(?:it|the\s+driveway|the\s+entrance))?\s+to|increase\s+(?:the\s+)?width\s+to|set\s+(?:the\s+)?width\s+to|width(?:\s+of)?|make\s+it)\s+(-?\d+(?:\.\d+)?)\s*{any_unit_pat}?\b",
            rf"\b(-?\d+(?:\.\d+)?)\s*{known_unit_pat}?\s+(?:wide|clear\s+width)\b",
        ]
        matched_widths: list[dict[str, Any]] = []
        for pat in width_patterns:
            for m_w in list(re.finditer(pat, masked)):
                val_num = float(m_w.group(1))
                u_tok = (m_w.group(2) or "m").lower()
                # Ignore non-unit trailing words like "and", "at", "with", "or", "to", "for"
                if not re.fullmatch(known_unit_pat, u_tok) and u_tok in {"and", "at", "with", "or", "to", "for", "from", "by", "in", "on", "of", "the", "a", "as", "is"}:
                    u_str = "m"
                else:
                    u_str = u_tok
                matched_widths.append({
                    "val": val_num,
                    "unit": u_str,
                    "span": raw[m_w.start():m_w.end()],
                    "start": m_w.start(),
                    "end": m_w.end(),
                })
                masked = _mask_span(masked, m_w.start(), m_w.end())

        if matched_widths:
            width_explicit = True
            parsed_vals: list[float] = []
            has_unit_err = False
            for mw in matched_widths:
                conv = convert_value(mw["val"], mw["unit"], "m")
                if conv["status"] != "ok" or conv["value"] is None:
                    has_unit_err = True
                    raw_requested_width = mw["val"]
                    raw_requested_unit = mw["unit"]
                    errors.append(f"Unsupported width unit: '{mw['unit']}'.")
                else:
                    parsed_vals.append(float(conv["value"]))

            if has_unit_err:
                width = None
                width_status = "unsupported_unit"
            elif len({round(v, 3) for v in parsed_vals}) > 1:
                width = None
                width_status = "ambiguous"
                raw_requested_width = matched_widths[0]["val"]
                raw_requested_unit = matched_widths[0]["unit"]
                errors.append(f"Conflicting width instructions detected: {[round(v, 2) for v in parsed_vals]} m.")
            else:
                mw0 = matched_widths[0]
                norm_w = parsed_vals[0]
                raw_requested_width = mw0["val"]
                raw_requested_unit = mw0["unit"]
                normalised_requested_width_m = round(norm_w, 4)
                w_errs = validate_design_parameters(width_m=norm_w)
                if w_errs:
                    width = None
                    width_status = "invalid"
                    errors.extend(w_errs)
                else:
                    width = round(norm_w, 2)
                    width_status = "valid"
                    provenance["width_m"] = {
                        "source": "parsed_span",
                        "span": mw0["span"],
                        "raw_value": mw0["val"],
                        "raw_unit": mw0["unit"],
                    }

    # 3. Candidate count (reject invalid counts instead of silently clamping)
    m_cnt = re.search(r"\bcompare\s+(-?\d+|one|two|three|four|five)\b", masked)
    if m_cnt:
        raw_c = m_cnt.group(1)
        parsed_c = int(raw_c) if raw_c.lstrip("-").isdigit() else NUMBER_WORDS.get(raw_c, 3)
        c_errs = validate_design_parameters(num_candidates=parsed_c)
        if c_errs:
            num_candidates = None
            candidate_count_status = "invalid"
            errors.extend(c_errs)
        else:
            num_candidates = parsed_c
            candidate_count_status = "valid"
            provenance["num_candidates"] = {"source": "parsed_span", "span": raw[m_cnt.start():m_cnt.end()]}
        masked = _mask_span(masked, m_cnt.start(), m_cnt.end())

    # 4. Relative movement (on remaining unconsumed text)
    m_rel = re.search(
        rf"\b(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen)\s*{known_unit_pat}?\s*(east|west|right|left)\b",
        masked,
    )
    if m_rel:
        val_raw, u_str, direction = m_rel.group(1), m_rel.group(2) or "m", m_rel.group(3)
        dist_raw = float(val_raw) if val_raw.replace(".", "").isdigit() else float(NUMBER_WORDS[val_raw])
        conv = convert_value(dist_raw, u_str, "m")
        dist_m = float(conv["value"]) if conv["status"] == "ok" and conv["value"] is not None else dist_raw
        sign = 1.0 if direction in ("east", "right") else -1.0
        target_center = current_center_x + sign * dist_m
        raw_requested_center_x = round(target_center, 3)
        if plot_min_x is not None and plot_max_x is not None and plot_max_x > plot_min_x:
            target_center = max(plot_min_x, min(plot_max_x, target_center))
        mode = "relative_move"
        center_explicit = True
        position_status = "valid"
        provenance["requested_center_x_m"] = {"source": "relative_move", "span": raw[m_rel.start():m_rel.end()], "delta_m": sign * dist_m}
        masked = _mask_span(masked, m_rel.start(), m_rel.end())

    # 5. Absolute position (ONLY on remaining unconsumed spans!)
    if not center_explicit:
        m_abs = re.search(r"\b(?:at\s+x\s*=\s*|x\s*=\s*|(?:move|shift|relocate)\b[^.;\n]{0,24}\bto\s+x?\s*=?\s*)(-?\d+(?:\.\d+)?)\s*(?:m|metre|metres|meter|meters)?\b", masked)
        if m_abs:
            target_center = float(m_abs.group(1))
            raw_requested_center_x = target_center
            mode = "absolute_move"
            center_explicit = True
            position_status = "valid"
            provenance["requested_center_x_m"] = {"source": "parsed_span", "span": raw[m_abs.start():m_abs.end()]}

    if any(k in raw.lower() for k in ("minimise", "minimize", "preserve", "lower community", "safest", "least", "accessible")):
        mode = "optimize"

    return {
        "mode": mode,
        "requested_center_x_m": round(target_center, 2),
        "raw_requested_center_x": raw_requested_center_x,
        "position_status": position_status,
        "requested_width_m": width,
        "effective_width_m": width,
        "raw_requested_width": raw_requested_width,
        "raw_requested_unit": raw_requested_unit,
        "normalised_requested_width_m": normalised_requested_width_m,
        "width_status": width_status,
        "center_explicit": center_explicit,
        "width_explicit": width_explicit,
        "num_candidates": num_candidates,
        "candidate_count_status": candidate_count_status,
        "parameter_provenance": provenance,
        "validation_status": "invalid_request" if errors else "valid",
        "validation_errors": errors,
        "supported_width_range_m": [MIN_SUPPORTED_DRIVEWAY_WIDTH_M, MAX_SUPPORTED_DRIVEWAY_WIDTH_M],
        "supported_candidate_range": [1, MAX_CANDIDATES],
        "raw_request": request_text,
    }


def _layer_status_audit(base_geom: dict[str, Any]) -> tuple[list[str], list[str], dict[str, Any]]:
    """Validate every required constraint layer (including pedestrian network prerequisite) via evidence_geometry."""
    missing_layers: list[str] = []
    invalid_layers: list[str] = []
    shapes: dict[str, Any] = {}
    has_ped_net = isinstance(base_geom.get("pedestrian_network"), dict) and bool(base_geom["pedestrian_network"].get("segments"))
    req_layers = list(REQUIRED_CONSTRAINT_LAYERS) + ([] if has_ped_net else ["pedestrian_route_main"])
    for lyr in req_layers:
        v = validate_geometry(base_geom.get(lyr))
        if v["status"] == "missing":
            missing_layers.append(lyr)
        elif v["status"] != "valid" or v["shape"] is None:
            invalid_layers.append(f"{lyr}:{v['status']}")
        else:
            shapes[lyr] = v["shape"]
    return missing_layers, invalid_layers, shapes


def _project_x_to_frontage_s(frontage: dict[str, Any], target_x: float) -> float:
    """Project a requested world X coordinate onto the closest valid position along frontage."""
    sx, sy = float(frontage["start"][0]), float(frontage["start"][1])
    tx, ty = float(frontage["tangent"][0]), float(frontage["tangent"][1])
    length = float(frontage["length_m"])
    if abs(tx) < 1e-4:
        return length * 0.5
    s = (target_x - sx) / tx
    return max(0.0, min(length, s))


def _make_axis_aligned_fallback_driveway(center_x: float, width_m: float, min_y: float = 0.0, depth_in: float = 14.0, depth_out: float = 2.0) -> dict[str, Any]:
    """Only used for describing an invalid/missing-frontage requested evaluation — NEVER certified feasible."""
    fake_frt = {
        "id": "FRT-UNVERIFIED",
        "start": [center_x - width_m, min_y],
        "tangent": [1.0, 0.0],
        "inward_normal": [0.0, 1.0],
        "length_m": width_m * 2.0,
    }
    return construct_frontage_driveway(fake_frt, width_m, width_m, depth_in=depth_in, depth_out=depth_out)


def evaluate_candidate(
    base_geom: dict[str, Any],
    center_x: float,
    width_m: float,
    requested_center_x: float,
    baseline_geom: dict[str, Any] | None = None,
    weights: dict[str, float] | None = None,
    enforce_hard_constraints: bool = True,
    min_width_m: float = 5.5,
    max_center_x_m: float | None = None,
    frontage: dict[str, Any] | None = None,
    distance_along_m: float | None = None,
    depth_in: float = 14.0,
    depth_out: float = 2.0,
    containment_ratio_threshold: float = 0.99,
) -> dict[str, Any]:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    cal = validate_calibration(base_geom)
    missing_layers, invalid_layers, shapes = _layer_status_audit(base_geom)
    bounds_info = extract_plot_bounds(base_geom)

    min_x, min_y, max_x, max_y, plot_shape = bounds_info if bounds_info else (0.0, 0.0, 0.0, 0.0, None)
    plot_width = max_x - min_x

    # Choose frontage geometry
    used_frontage = frontage
    frontage_status = "valid" if used_frontage else None
    frontage_reason = None
    if used_frontage is None and plot_shape is not None:
        frt_res = extract_permitted_frontages(base_geom)
        frontage_status = frt_res["status"]
        frontage_reason = frt_res.get("reason")
        if frt_res["frontages"]:
            # Pick frontage whose midpoint X is closest to center_x
            used_frontage = min(
                frt_res["frontages"],
                key=lambda f: abs((f["start"][0] + f["end"][0]) * 0.5 - center_x),
            )
            if distance_along_m is None:
                distance_along_m = _project_x_to_frontage_s(used_frontage, center_x)

    if used_frontage is not None:
        s_along = float(distance_along_m if distance_along_m is not None else used_frontage["length_m"] * 0.5)
        dv_geom = construct_frontage_driveway(used_frontage, s_along, width_m, depth_in=depth_in, depth_out=depth_out)
        eff_center_x = float(dv_geom["center_x_m"])
    else:
        dv_geom = _make_axis_aligned_fallback_driveway(center_x, width_m, min_y=min_y, depth_in=depth_in, depth_out=depth_out)
        eff_center_x = round(center_x, 3)

    dv_shape = shape({"type": dv_geom["type"], "coordinates": dv_geom["coordinates"]})
    int_shape = shape(dv_geom["internal_footprint"])
    cand_geom = copy.deepcopy(base_geom)
    cand_geom["driveway"] = dv_geom

    violations: list[str] = []
    containment_ratio: float | None = None

    if not cal["valid"]:
        violations.append(cal["reason"])
    if width_m < min_width_m:
        violations.append(f"Driveway width ({width_m:.1f} m) is below minimum {min_width_m:.1f} m.")

    if used_frontage is None and plot_shape is not None and frontage_status == "manual_frontage_selection_required":
        violations.append(frontage_reason or "No permitted frontage could be established.")

    if plot_shape is not None:
        if int_shape.is_empty or int_shape.area <= 0.1:
            containment_ratio = 0.0
            violations.append("Candidate internal footprint is empty.")
        else:
            inside_area = float(int_shape.intersection(plot_shape.buffer(1e-2)).area)
            containment_ratio = round(inside_area / float(int_shape.area), 4)
            if containment_ratio < containment_ratio_threshold:
                violations.append(
                    f"Internal footprint only {containment_ratio:.1%} contained within plot boundary (required >={containment_ratio_threshold:.0%})."
                )

        # Check internal exclusions
        exclusions = base_geom.get("internal_exclusions")
        if isinstance(exclusions, list):
            for idx, ex in enumerate(exclusions):
                ve = validate_geometry(ex.get("geometry", ex) if isinstance(ex, dict) else ex)
                if ve["status"] == "valid" and ve["shape"] is not None:
                    ex_ov = float(int_shape.intersection(ve["shape"]).area)
                    if ex_ov > 0.1:
                        violations.append(f"Overlaps internal exclusion #{idx + 1} ({ex_ov:.1f} m²).")

        # Check road/pavement contact when supplied
        vpav = validate_geometry(base_geom.get("public_pavement") or base_geom.get("road_frontage"))
        if vpav["status"] == "valid" and vpav["shape"] is not None:
            pav_ov = float(dv_shape.intersection(vpav["shape"].buffer(0.25)).area)
            if pav_ov <= 0.05:
                violations.append("External crossing does not connect to valid public pavement or road frontage.")

    water_overlap = elec_overlap = emg_overlap = acc_overlap = cross_overlap = None
    if not missing_layers and not invalid_layers and cal["valid"]:
        emg_overlap = round(float(dv_shape.intersection(shapes["emergency_corridor"]).area), 4)
        if emg_overlap > 0.1:
            violations.append("Obstructs protected emergency access corridor.")

        acc_overlap = round(float(dv_shape.intersection(shapes["accessible_route_branch"]).area), 4)
        if acc_overlap > 0.1:
            violations.append("Disrupts step-free accessible pedestrian entrance branch.")

        cross_overlap = round(float(dv_shape.intersection(shapes["pedestrian_crossing"]).area), 4)
        if cross_overlap > 0.1:
            violations.append("Directly intersects mid-block pedestrian crossing.")

        water_overlap = round(float(dv_shape.intersection(shapes["water_corridor"]).area), 4)
        if water_overlap > 0.1:
            violations.append(f"2D overlap with water corridor ({water_overlap:.1f} m²).")

        elec_overlap = round(float(dv_shape.intersection(shapes["electrical_corridor"]).area), 4)
        if elec_overlap > 0.1:
            violations.append(f"2D overlap with electrical utility corridor ({elec_overlap:.1f} m²).")

    # Determine eligibility status cleanly
    if not cal["valid"] or invalid_layers:
        feasibility_status = "invalid_geometry"
        feasible = False
    elif missing_layers:
        feasibility_status = "provisional_incomplete_evidence"
        feasible = False
    elif used_frontage is None and frontage_status == "manual_frontage_selection_required":
        feasibility_status = "manual_review_required"
        feasible = False
    elif violations:
        feasibility_status = "infeasible"
        feasible = False
    else:
        ind_check = verify_candidate_geometry_independently(
            base_geom,
            {
                "driveway_center_x_m": eff_center_x,
                "driveway_width_m": width_m,
                "geometry": dv_geom,
                "internal_footprint": dv_geom["internal_footprint"],
                "external_footprint": dv_geom["external_footprint"],
            },
            min_width_m=min_width_m,
            containment_ratio_threshold=containment_ratio_threshold,
        )
        if ind_check["verified_feasible"]:
            feasibility_status = "feasible"
            feasible = True
        else:
            feasibility_status = ind_check["verification_status"] if ind_check["verification_status"] != "feasible" else "infeasible"
            feasible = False
            for vmsg in ind_check["violations"]:
                if vmsg not in violations:
                    violations.append(vmsg)

    affected_decisions: list[str] = []
    affected_docs: list[str] = []
    if max_center_x_m is not None and eff_center_x > max_center_x_m:
        affected_decisions.append("access_location_condition")
        affected_docs.append("road_interface_drawing")
    if water_overlap and water_overlap > 0.1:
        affected_docs.append("water_corridor_drawing")
    if elec_overlap and elec_overlap > 0.1:
        affected_decisions.append("electrical_corridor_decision")
        affected_docs.append("electrical_corridor_drawing")
    if (acc_overlap and acc_overlap > 0.1) or (cross_overlap and cross_overlap > 0.1):
        affected_decisions.append("accessibility_decision")
        affected_docs.append("accessibility_layout")
    if emg_overlap and emg_overlap > 0.1:
        affected_decisions.append("emergency_corridor_decision")
        affected_docs.append("emergency_access_diagram")

    impact_result = evaluate_community_impact(cand_geom, baseline_geom or base_geom, affected_review_count=len(affected_docs))
    acc_dom = next((d for d in impact_result["domains"] if d["domain"] == "accessibility"), None)
    base_impact = evaluate_community_impact(baseline_geom or base_geom, baseline_geom or base_geom)
    base_acc_dom = next((d for d in base_impact["domains"] if d["domain"] == "accessibility"), None)
    base_acc_ok = bool(
        base_acc_dom
        and base_acc_dom["status"] == "no_identified_issue"
        and base_acc_dom.get("metrics", {}).get("end_to_end_verified") is True
    )
    acc_incomplete = bool(acc_dom and acc_dom["status"] in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"))
    acc_verified = bool(
        acc_dom
        and acc_dom["status"] == "no_identified_issue"
        and acc_dom.get("metrics", {}).get("end_to_end_verified") is True
    )
    infra_penalty = None if (acc_incomplete or not acc_verified) else impact_result["transparent_comparison_index"]["value"]

    accessibility_delta = "cannot_assess"
    if acc_verified and base_acc_ok:
        accessibility_delta = "maintained_verified"
    elif acc_verified and not base_acc_ok:
        accessibility_delta = "resolved"
    elif not acc_incomplete:
        if base_acc_ok:
            accessibility_delta = "introduced_deficiency"
        elif (acc_overlap and acc_overlap > 0.1) or (cross_overlap and cross_overlap > 0.1):
            accessibility_delta = "worsened"
        else:
            accessibility_delta = "unchanged_deficient"

    if not acc_verified and (not cal["valid"] or not invalid_layers) and not missing_layers and not (
        any(v for v in violations if "Accessible route" not in v and "accessible" not in v.lower() and "pedestrian entrance" not in v.lower() and "end-to-end" not in v.lower())
    ):
        feasible = False
        if acc_incomplete:
            feasibility_status = "provisional_incomplete_evidence"
        elif not base_acc_ok and (acc_overlap is None or acc_overlap <= 0.1) and (cross_overlap is None or cross_overlap <= 0.1):
            feasibility_status = "existing_constraint_violation"
        else:
            feasibility_status = "candidate_induced_violation"
        if acc_dom:
            msg = (
                f"Pre-existing accessibility deficiency cannot be resolved by driveway relocation alone: {acc_dom['summary']}"
                if feasibility_status == "existing_constraint_violation"
                else acc_dom["summary"]
            )
            if msg not in violations:
                violations.append(msg)
    elif feasible and not acc_verified:
        feasible = False
        if acc_incomplete:
            feasibility_status = "provisional_incomplete_evidence" if acc_dom and acc_dom["status"] in ("insufficient_evidence", "partially_assessed") else (acc_dom["status"] if acc_dom else "insufficient_evidence")
        elif not base_acc_ok and (acc_overlap is None or acc_overlap <= 0.1) and (cross_overlap is None or cross_overlap <= 0.1):
            feasibility_status = "existing_constraint_violation"
        else:
            feasibility_status = "candidate_induced_violation"
        if acc_dom:
            msg = (
                f"Pre-existing accessibility deficiency cannot be resolved by driveway relocation alone: {acc_dom['summary']}"
                if feasibility_status == "existing_constraint_violation"
                else acc_dom["summary"]
            )
            if msg not in violations:
                violations.append(msg)

    norm_reviews = min(1.0, len(affected_docs) / 5.0)
    norm_dist = min(1.0, abs(eff_center_x - requested_center_x) / max(plot_width, 1.0)) if plot_width > 0 else 0.0
    norm_effort = min(1.0, (len(affected_decisions) + len(affected_docs) * 0.5) / 5.0)

    obj_score = round(
        w["infra_impact"] * infra_penalty
        + w["affected_reviews"] * norm_reviews
        + w["distance_from_request"] * norm_dist
        + w["coordination_effort"] * norm_effort,
        4,
    ) if (feasible and infra_penalty is not None) else None

    if not cal["valid"]:
        missing_evidence = [cal["reason"]]
    elif invalid_layers:
        missing_evidence = [f"Invalid geometry layer: {il}" for il in invalid_layers]
    elif missing_layers:
        missing_evidence = [f"Missing constraint layer: {m}" for m in missing_layers]
    elif acc_incomplete and acc_dom is not None:
        missing_evidence = [acc_dom["summary"]]
    elif (water_overlap and water_overlap > 0.1) or (elec_overlap and elec_overlap > 0.1):
        missing_evidence = ["Subsurface utility invert depth survey"]
    else:
        missing_evidence = ["Standard kerb-cut detail confirmation"]

    if not cal["valid"] or invalid_layers:
        reason = f"Invalid or uncalibrated geometry: {'; '.join(violations)}"
    elif missing_layers:
        reason = f"Provisional only — cannot certify feasibility due to missing constraint layer(s): {', '.join(missing_layers)}."
    elif feasibility_status == "manual_review_required":
        reason = f"Manual frontage selection required — {frontage_reason or 'no permitted road frontage established.'}"
    elif feasible:
        reason = (
            f"Feasible position on {dv_geom['frontage_id']} at s={dv_geom['distance_along_m']:.1f} m "
            f"(centre x={eff_center_x:.1f} m, w={width_m:.1f} m, {containment_ratio:.0%} contained, {len(affected_docs)} review(s))."
        )
    else:
        reason = f"Rejected by hard constraint(s): {'; '.join(violations)}"

    return {
        "id": f"ALT-{int(round(eff_center_x))}-{uuid.uuid4().hex[:4]}",
        "label": f"Candidate x={eff_center_x:.1f} m (w={width_m:.1f} m)",
        "driveway_center_x_m": round(eff_center_x, 2),
        "driveway_center_y_m": round(float(dv_geom.get("center_y_m", min_y)), 2),
        "driveway_width_m": round(width_m, 2),
        "orientation_deg": dv_geom.get("orientation_deg", 0.0),
        "frontage_id": dv_geom.get("frontage_id"),
        "distance_along_m": dv_geom.get("distance_along_m"),
        "internal_containment_ratio": containment_ratio,
        "internal_footprint": dv_geom["internal_footprint"],
        "external_footprint": dv_geom["external_footprint"],
        "boundary_connection": dv_geom["boundary_connection"],
        "feasible": feasible,
        "feasibility_status": feasibility_status,
        "accessibility_delta": accessibility_delta,
        "missing_layers": missing_layers,
        "invalid_layers": invalid_layers,
        "hard_constraint_violations": violations,
        "objective_score": obj_score,
        "score_breakdown": {
            "weights": w,
            "norm_infra_impact": round(infra_penalty, 4) if infra_penalty is not None else None,
            "norm_affected_reviews": round(norm_reviews, 4),
            "norm_distance_from_request": round(norm_dist, 4),
            "norm_coordination_effort": round(norm_effort, 4),
        },
        "community_impacts": impact_result["domains"],
        "affected_decision_ids": affected_decisions,
        "affected_document_ids": affected_docs,
        "missing_evidence": missing_evidence,
        "ranking_reason": reason,
        "geometry": dv_geom,
        "disclaimer": "Preliminary engineering scenario — subject to professional review.",
    }


def generate_alternatives(
    base_geom: dict[str, Any],
    requested_center_x: float = 17.0,
    width_m: float = 6.0,
    baseline_geom: dict[str, Any] | None = None,
    weights: dict[str, float] | None = None,
    max_candidates: int = 3,
    min_separation_m: float = 4.0,
) -> dict[str, Any]:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    cal = validate_calibration(base_geom)
    missing_layers, invalid_layers, _ = _layer_status_audit(base_geom)

    if not cal["valid"] or invalid_layers:
        reason = cal["reason"] if not cal["valid"] else f"Invalid constraint layer(s): {', '.join(invalid_layers)}"
        return {
            "requested_center_x_m": round(requested_center_x, 2),
            "requested_width_m": round(width_m, 2),
            "weights": w,
            "frontage_status": "invalid_geometry",
            "total_positions_evaluated": 0,
            "feasible_count": 0,
            "alternatives": [],
            "requested_evaluation": evaluate_candidate(base_geom, requested_center_x, width_m, requested_center_x, baseline_geom, w),
            "explanation": reason,
            "disclaimer": "All alternatives are preliminary engineering scenarios subject to professional review.",
        }

    bounds_info = extract_plot_bounds(base_geom)
    if bounds_info is None:
        return {
            "requested_center_x_m": round(requested_center_x, 2),
            "requested_width_m": round(width_m, 2),
            "weights": w,
            "frontage_status": "missing",
            "total_positions_evaluated": 0,
            "feasible_count": 0,
            "alternatives": [],
            "requested_evaluation": evaluate_candidate(base_geom, requested_center_x, width_m, requested_center_x, baseline_geom, w),
            "explanation": "Plot boundary is missing or invalid — cannot generate verified feasible candidates.",
            "disclaimer": "All alternatives are preliminary engineering scenarios subject to professional review.",
        }

    if missing_layers:
        return {
            "requested_center_x_m": round(requested_center_x, 2),
            "requested_width_m": round(width_m, 2),
            "weights": w,
            "frontage_status": "provisional_incomplete_evidence",
            "total_positions_evaluated": 0,
            "feasible_count": 0,
            "alternatives": [],
            "requested_evaluation": evaluate_candidate(base_geom, requested_center_x, width_m, requested_center_x, baseline_geom, w),
            "explanation": f"Incomplete constraint geometry ({', '.join(missing_layers)}) prevents certifying feasible candidates.",
            "disclaimer": "All alternatives are preliminary engineering scenarios subject to professional review.",
        }

    frt_res = extract_permitted_frontages(base_geom)
    if frt_res["status"] != "valid" or not frt_res["frontages"]:
        return {
            "requested_center_x_m": round(requested_center_x, 2),
            "requested_width_m": round(width_m, 2),
            "weights": w,
            "frontage_status": frt_res["status"],
            "total_positions_evaluated": 0,
            "feasible_count": 0,
            "alternatives": [],
            "requested_evaluation": evaluate_candidate(base_geom, requested_center_x, width_m, requested_center_x, baseline_geom, w),
            "explanation": frt_res.get("reason") or "Manual frontage selection required.",
            "disclaimer": "All alternatives are preliminary engineering scenarios subject to professional review.",
        }

    all_evals: list[dict[str, Any]] = []
    half = width_m / 2.0
    for frt in frt_res["frontages"]:
        setback = float(frt.get("setback_m", 0.0))
        s_start = half + max(0.5, setback)
        s_end = float(frt["length_m"]) - half - max(0.5, setback)
        if s_end < s_start:
            continue
        s = s_start
        while s <= s_end + 1e-6:
            cx = float(frt["start"][0]) + float(frt["tangent"][0]) * s
            all_evals.append(
                evaluate_candidate(
                    base_geom,
                    cx,
                    width_m,
                    requested_center_x,
                    baseline_geom,
                    w,
                    frontage=frt,
                    distance_along_m=s,
                )
            )
            s += 1.0

    feasible_evals = sorted(
        [e for e in all_evals if e["feasible"] and e["objective_score"] is not None],
        key=lambda e: float(e["objective_score"]),
    )

    selected: list[dict[str, Any]] = []
    for cand in feasible_evals:
        if all(
            (cand["driveway_center_x_m"] - s["driveway_center_x_m"]) ** 2
            + (cand["driveway_center_y_m"] - s["driveway_center_y_m"]) ** 2
            >= min_separation_m ** 2
            for s in selected
        ):
            selected.append(cand)
        if len(selected) >= max_candidates:
            break

    # Preserve non-worsening provisional alternatives separately (NEVER counted in feasible_count!)
    provisional_pool = sorted(
        [
            e for e in all_evals
            if not e["feasible"]
            and e.get("feasibility_status") in ("existing_constraint_violation", "provisional_incomplete_evidence")
        ],
        key=lambda e: (len(e.get("affected_document_ids") or []), abs(e["driveway_center_x_m"] - requested_center_x)),
    )
    provisional_selected: list[dict[str, Any]] = []
    for cand in provisional_pool:
        if all(
            (cand["driveway_center_x_m"] - s["driveway_center_x_m"]) ** 2
            + (cand["driveway_center_y_m"] - s["driveway_center_y_m"]) ** 2
            >= min_separation_m ** 2
            for s in provisional_selected
        ):
            provisional_selected.append(cand)
        if len(provisional_selected) >= max_candidates:
            break

    requested_eval = evaluate_candidate(base_geom, requested_center_x, width_m, requested_center_x, baseline_geom, w)

    explanation = None
    if not selected and provisional_selected:
        explanation = (
            "No fully verified feasible candidates exist because mandatory accessibility evidence or existing route "
            "conditions are unsatisfied. Driveway relocation alone cannot resolve these deficiencies; "
            f"{len(provisional_selected)} non-worsening provisional option(s) are returned separately."
        )
    elif not selected:
        explanation = "No feasible candidate positions satisfy all hard constraints and full internal containment along permitted frontage(s)."
    elif len(selected) < max_candidates:
        explanation = f"Only {len(selected)} distinct feasible position(s) (≥{min_separation_m:.0f} m apart) satisfy all hard constraints."

    return {
        "requested_center_x_m": round(requested_center_x, 2),
        "requested_width_m": round(width_m, 2),
        "weights": w,
        "frontage_status": "valid",
        "frontages_evaluated": [f["id"] for f in frt_res["frontages"]],
        "total_positions_evaluated": len(all_evals),
        "feasible_count": len(feasible_evals),
        "provisional_count": len(provisional_pool),
        "alternatives": selected,
        "provisional_alternatives": provisional_selected,
        "requested_evaluation": requested_eval,
        "explanation": explanation,
        "disclaimer": "All alternatives are preliminary engineering scenarios subject to professional review.",
    }
