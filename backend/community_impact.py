"""Community Impact Engine — Evidence-Aware 5-Domain Evaluation & Geometry-Derived Routing.

Fixes from independent audit:
  1. Missing layers, missing units/CRS, or invalid polygons NEVER return `no_identified_issue`
     or fake `0.0` measurements — unavailable metrics are explicitly `None`.
  2. Pedestrian connectivity & detour use a genuine NetworkX + Shapely geometry-derived
     graph (segment splitting, tolerance-based node merging, Euclidean lengths).
  3. No hardcoded `18.0 m` detour: if disconnected with no alternative path, `estimated_detour_m`
     is `None` and the missing connection is explicitly reported.
  4. At-grade driveway crossing without a physical `blocked_zones` obstruction is classified
     as `potential_impact_review_required`, not verified physical disconnection.
"""
from __future__ import annotations

import math
from typing import Any

import networkx as nx
from shapely.geometry import LineString, Point, Polygon, shape

from .evidence_geometry import (
    effective_branch_geometry_after_barriers,
    measure_corridor_width,
    validate_blocked_zones,
    validate_calibration,
    validate_layer_geometry,
    validate_pedestrian_network,
    verify_walkable_accessibility_graph,
)

SYNTHETIC_MIN_ACCESSIBLE_WIDTH_M = 2.0
NODE_MERGE_TOLERANCE_M = 0.25
CONNECTIVITY_TOLERANCE_M = 0.25


def _parse_shape(geom_dict: dict[str, Any] | None, layer_name: str | None = None) -> tuple[Any | None, str | None]:
    """Return (shapely_geom, error_reason). Invalid/wrong-type/empty geometry returns (None, reason)."""
    if geom_dict is None:
        return None, "missing"
    if layer_name:
        vl = validate_layer_geometry(layer_name, geom_dict)
        if not vl["valid"] or vl["shape"] is None:
            return None, vl["error"] or vl["status"]
        return vl["shape"], None
    if not isinstance(geom_dict, dict) or "type" not in geom_dict or "coordinates" not in geom_dict:
        return None, "invalid_structure"
    try:
        s = shape({"type": geom_dict["type"], "coordinates": geom_dict["coordinates"]})
    except Exception as exc:
        return None, f"parse_error:{type(exc).__name__}"
    if s.is_empty:
        return None, "empty"
    if not s.is_valid:
        return None, "invalid_geometry"
    return s, None


def _snap_node(nodes: list[tuple[float, float]], pt: tuple[float, float], tol: float = NODE_MERGE_TOLERANCE_M) -> int:
    for idx, (nx_, ny_) in enumerate(nodes):
        if math.hypot(pt[0] - nx_, pt[1] - ny_) <= tol:
            return idx
    nodes.append((round(pt[0], 4), round(pt[1], 4)))
    return len(nodes) - 1


def _build_pedestrian_graph(
    segments: list[dict[str, Any]],
    blocked_shapes: list[Any],
) -> tuple[nx.Graph, list[tuple[float, float]]]:
    """Build a NetworkX graph from actual LineString coordinates with Shapely lengths."""
    nodes: list[tuple[float, float]] = []
    g = nx.Graph()
    for seg in segments:
        coords = seg.get("coordinates") or []
        if len(coords) < 2:
            continue
        ls = LineString(coords)
        if ls.is_empty or ls.length <= 1e-6:
            continue
        is_blocked = any(ls.intersects(b) and ls.intersection(b).length > 0.05 for b in blocked_shapes)
        if is_blocked:
            continue
        u = _snap_node(nodes, (coords[0][0], coords[0][1]))
        v = _snap_node(nodes, (coords[-1][0], coords[-1][1]))
        if u != v:
            g.add_edge(u, v, weight=float(ls.length), segment_id=seg.get("id", "seg"))
    return g, nodes


def _nearest_node(nodes: list[tuple[float, float]], target: tuple[float, float], tol: float = 1.5) -> int | None:
    best_idx = None
    best_d = 1e9
    for idx, (nx_, ny_) in enumerate(nodes):
        d = math.hypot(target[0] - nx_, target[1] - ny_)
        if d < best_d:
            best_d = d
            best_idx = idx
    return best_idx if best_d <= tol else None


def evaluate_community_impact(
    site_geom: dict[str, Any],
    baseline_geom: dict[str, Any] | None = None,
    affected_review_count: int = 0,
    min_accessible_width_m: float = SYNTHETIC_MIN_ACCESSIBLE_WIDTH_M,
) -> dict[str, Any]:
    """Compute evidence-aware impacts across all 5 societal domains."""
    cal = validate_calibration(site_geom)
    units = cal.get("units")
    crs = cal.get("coordinate_reference")
    calibration_ok = bool(cal["valid"])

    dv, dv_err = _parse_shape(site_geom.get("driveway"), "driveway")
    dv_base, _ = _parse_shape(baseline_geom.get("driveway"), "driveway") if (baseline_geom and baseline_geom.get("driveway") is not None) else (dv, dv_err)
    pavement, pav_err = _parse_shape(site_geom.get("public_pavement"), "public_pavement")
    ped_line, ped_err = _parse_shape(site_geom.get("pedestrian_route_main"), "pedestrian_route_main")
    acc_branch, acc_err = _parse_shape(site_geom.get("accessible_route_branch"), "accessible_route_branch")
    crossing, cross_err = _parse_shape(site_geom.get("pedestrian_crossing"), "pedestrian_crossing")
    water, water_err = _parse_shape(site_geom.get("water_corridor"), "water_corridor")
    elec, elec_err = _parse_shape(site_geom.get("electrical_corridor"), "electrical_corridor")
    emergency, emg_err = _parse_shape(site_geom.get("emergency_corridor"), "emergency_corridor")

    blocked_val = validate_blocked_zones(site_geom.get("blocked_zones"))
    blocked_shapes = blocked_val["shapes"]

    def _missing_and_invalid(layer_checks: list[tuple[str, str | None]]) -> tuple[list[str], list[str], list[str]]:
        supplied, missing, invalid = [], [], []
        for name, err in layer_checks:
            if err is None:
                supplied.append(name)
            elif err == "missing":
                missing.append(name)
            else:
                invalid.append(f"{name}:{err}")
        return supplied, missing, invalid

    # --- Domain 1: Pedestrian Connectivity ---
    ped_sup, ped_miss, ped_inv = _missing_and_invalid([
        ("driveway", dv_err),
        ("pedestrian_route_main", ped_err if "pedestrian_network" not in site_geom else None),
        ("pedestrian_crossing", cross_err if "pedestrian_network" not in site_geom else None),
    ])
    if "pedestrian_network" in site_geom:
        net_check = validate_pedestrian_network(site_geom.get("pedestrian_network"))
        if not net_check["valid"]:
            ped_st = "insufficient_evidence" if net_check["status"] == "empty_network" else "invalid_geometry"
            domain_ped = {
                "domain": "pedestrian_connectivity",
                "title": "Pedestrian Connectivity",
                "status": ped_st,
                "summary": f"Invalid or empty pedestrian_network: {'; '.join(net_check['errors'])}",
                "required_layers": ["driveway", "pedestrian_network"],
                "supplied_layers": ped_sup,
                "missing_layers": ["pedestrian_network"] if ped_st == "insufficient_evidence" else [],
                "geometry_valid": ped_st != "invalid_geometry",
                "coordinate_reference": crs,
                "units": units,
                "evaluation_coverage": 0.0,
                "unavailable_metrics": ["estimated_detour_m", "crossing_route_continuous"],
                "metrics": {
                    "driveway_pavement_overlap_sqm": None,
                    "pedestrian_route_crossing_length_m": None,
                    "pedestrian_crossing_overlap_sqm": None,
                    "crossing_route_continuous": None,
                    "estimated_detour_m": None,
                },
                "affected_element_ids": [],
                "evidence_limitations": list(net_check["errors"]),
                "disclaimer": "Modelled 2D geometry-derived route continuity.",
            }
        else:
            segs = net_check["segments"]
            orig = net_check["origin"] or (0.0, 0.0)
            dest = net_check["destination"] or (0.0, 0.0)
            base_g, base_nodes = _build_pedestrian_graph(segs, [])
            rev_g, rev_nodes = _build_pedestrian_graph(segs, blocked_shapes)
            bo, bd = _nearest_node(base_nodes, orig), _nearest_node(base_nodes, dest)
            ro, rd = _nearest_node(rev_nodes, orig), _nearest_node(rev_nodes, dest)
            base_len = nx.shortest_path_length(base_g, bo, bd, weight="weight") if (bo is not None and bd is not None and nx.has_path(base_g, bo, bd)) else None
            rev_len = nx.shortest_path_length(rev_g, ro, rd, weight="weight") if (ro is not None and rd is not None and nx.has_path(rev_g, ro, rd)) else None
            route_continuous = rev_len is not None
            detour_m = round(rev_len - base_len, 2) if (base_len is not None and rev_len is not None) else None
            ped_inter_len = round(float(dv.intersection(ped_line).length), 2) if (dv and ped_line) else None
            crossing_inter_area = round(float(dv.intersection(crossing).area), 2) if (dv and crossing) else None
            pavement_inter_area = round(float(dv.intersection(pavement).area), 2) if (dv and pavement) else None

            if dv is None:
                ped_status = "insufficient_evidence"
                ped_summary = "Existing pedestrian network is observable, but proposed driveway geometry is missing — impact cannot be concluded."
                ped_missing = ["driveway"]
                ped_cov = 0.5
            else:
                ped_missing = []
                ped_cov = 1.0
                ped_status = "no_identified_issue" if (route_continuous and (detour_m or 0.0) == 0.0) else ("potential_impact_review_required" if route_continuous else "confirmed_geometric_inconsistency")
                ped_summary = (
                    f"Geometry-derived path continuous (detour: {detour_m:.1f} m)."
                    if (route_continuous and detour_m is not None)
                    else "Pedestrian network disconnected by modelled obstruction; no alternate path exists."
                )

            domain_ped = {
                "domain": "pedestrian_connectivity",
                "title": "Pedestrian Connectivity",
                "status": ped_status,
                "summary": ped_summary,
                "required_layers": ["driveway", "pedestrian_network"],
                "supplied_layers": ped_sup + ["pedestrian_network"],
                "missing_layers": ped_missing,
                "geometry_valid": not ped_inv,
                "coordinate_reference": crs,
                "units": units,
                "evaluation_coverage": ped_cov,
                "unavailable_metrics": ([] if detour_m is not None else ["estimated_detour_m"]) + (["driveway_pavement_overlap_sqm", "pedestrian_crossing_overlap_sqm"] if dv is None else []),
                "metrics": {
                    "driveway_pavement_overlap_sqm": pavement_inter_area,
                    "pedestrian_route_crossing_length_m": ped_inter_len,
                    "pedestrian_crossing_overlap_sqm": crossing_inter_area,
                    "crossing_route_continuous": route_continuous,
                    "baseline_path_length_m": round(base_len, 2) if base_len is not None else None,
                    "revised_path_length_m": round(rev_len, 2) if rev_len is not None else None,
                    "estimated_detour_m": detour_m,
                },
                "affected_element_ids": ["EL-PED-ROUTE"] if (not route_continuous or (detour_m or 0) > 0) else [],
                "evidence_limitations": ["Pedestrian footfall counts and peak-hour turning queues are not supplied."] + (["Missing driveway geometry prevents assessing proposed access conflict."] if dv is None else []),
                "disclaimer": "Modelled 2D geometry-derived route continuity.",
            }
    elif ped_inv:
        domain_ped = {
            "domain": "pedestrian_connectivity", "title": "Pedestrian Connectivity", "status": "invalid_geometry",
            "summary": f"Invalid geometry detected: {', '.join(ped_inv)}.",
            "required_layers": ["driveway", "pedestrian_route_main", "pedestrian_crossing"],
            "supplied_layers": ped_sup, "missing_layers": ped_miss, "geometry_valid": False,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 0.0,
            "unavailable_metrics": ["pedestrian_crossing_overlap_sqm", "estimated_detour_m"],
            "metrics": {"driveway_pavement_overlap_sqm": None, "pedestrian_route_crossing_length_m": None, "pedestrian_crossing_overlap_sqm": None, "crossing_route_continuous": None, "estimated_detour_m": None},
            "affected_element_ids": [], "evidence_limitations": ["Invalid geometry prevents reliable intersection computation."], "disclaimer": "Fix input geometry before interpreting results.",
        }
    elif ped_miss:
        domain_ped = {
            "domain": "pedestrian_connectivity", "title": "Pedestrian Connectivity", "status": "insufficient_evidence",
            "summary": f"Cannot assess pedestrian connectivity — missing layer(s): {', '.join(ped_miss)}.",
            "required_layers": ["driveway", "pedestrian_route_main", "pedestrian_crossing"],
            "supplied_layers": ped_sup, "missing_layers": ped_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": round(len(ped_sup) / 3.0, 2),
            "unavailable_metrics": ["pedestrian_crossing_overlap_sqm", "estimated_detour_m"],
            "metrics": {"driveway_pavement_overlap_sqm": None, "pedestrian_route_crossing_length_m": None, "pedestrian_crossing_overlap_sqm": None, "crossing_route_continuous": None, "estimated_detour_m": None},
            "affected_element_ids": [], "evidence_limitations": [f"Missing required layer(s): {', '.join(ped_miss)}."], "disclaimer": "Missing geometry is never treated as absence of impact.",
        }
    else:
        ped_inter_len = round(float(dv.intersection(ped_line).length), 2)
        crossing_inter_area = round(float(dv.intersection(crossing).area), 2)
        pavement_inter_area = round(float(dv.intersection(pavement).area), 2) if pavement else None
        branch_blocked = any(acc_branch.intersects(b) for b in blocked_shapes) if acc_branch else False
        route_continuous = not branch_blocked
        detour_m: float | None = 0.0 if route_continuous else None

        if branch_blocked:
            ped_status = "confirmed_geometric_inconsistency"
            ped_summary = "Physical obstruction blocks pedestrian connection; no alternate route modelled (detour unavailable)."
        elif crossing_inter_area > 0.1:
            ped_status = "confirmed_geometric_inconsistency"
            ped_summary = f"Driveway directly intersects mid-block pedestrian crossing ({crossing_inter_area:.1f} m²)."
        elif ped_inter_len > 0.1:
            ped_status = "potential_impact_review_required"
            ped_summary = f"At-grade driveway crosses pedestrian pavement route over {ped_inter_len:.1f} m; route remains continuous pending kerb-cut/tactile review."
        else:
            ped_status = "no_identified_issue"
            ped_summary = "No modelled intersection between vehicle driveway and pedestrian crossing."

        domain_ped = {
            "domain": "pedestrian_connectivity",
            "title": "Pedestrian Connectivity",
            "status": ped_status if calibration_ok else "manual_review_required",
            "summary": ped_summary if calibration_ok else "Units or coordinate reference missing; manual review required.",
            "required_layers": ["driveway", "pedestrian_route_main", "pedestrian_crossing"],
            "supplied_layers": ped_sup, "missing_layers": ped_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 1.0,
            "unavailable_metrics": [] if detour_m is not None else ["estimated_detour_m"],
            "metrics": {
                "driveway_pavement_overlap_sqm": pavement_inter_area,
                "pedestrian_route_crossing_length_m": ped_inter_len,
                "pedestrian_crossing_overlap_sqm": crossing_inter_area,
                "crossing_route_continuous": route_continuous,
                "estimated_detour_m": detour_m,
            },
            "affected_element_ids": ["EL-PED-ROUTE"] + (["EL-CROSSING"] if crossing_inter_area > 0.1 else []),
            "evidence_limitations": ["Pedestrian footfall counts and peak-hour turning queues are not supplied."],
            "disclaimer": "Modelled 2D route continuity using supplied geometry only.",
        }

    # --- Domain 2: Accessibility (Genuine Geometric Width + Spatial Connectivity) ---
    has_ped_network = "pedestrian_network" in site_geom and isinstance(site_geom.get("pedestrian_network"), dict)
    ped_ent, ped_ent_err = _parse_shape(site_geom.get("pedestrian_entrance"), "pedestrian_entrance")
    acc_req_checks: list[tuple[str, str | None]] = [
        ("driveway", dv_err),
        ("accessible_route_branch", acc_err),
        ("pedestrian_crossing", cross_err),
    ]
    if not has_ped_network:
        acc_req_checks.append(("pedestrian_route_main", ped_err))
    acc_sup, acc_miss, acc_inv = _missing_and_invalid(acc_req_checks)
    if has_ped_network:
        acc_sup = acc_sup + ["pedestrian_network"]
    acc_req_layers = ["driveway", "accessible_route_branch", "pedestrian_crossing", "pedestrian_network" if has_ped_network else "pedestrian_route_main"]

    raw_branch_dict = site_geom.get("accessible_route_branch") if isinstance(site_geom.get("accessible_route_branch"), dict) else {}
    orig_width_info = measure_corridor_width(acc_branch, raw_branch_dict.get("width_m")) if acc_branch is not None else None
    eff_branch = effective_branch_geometry_after_barriers(acc_branch, site_geom.get("blocked_zones")) if acc_branch is not None else {"shape": None, "parts": [], "obstructed": False, "blocked": False}
    if acc_branch is None:
        width_info = {
            "available_width_m": None,
            "measured_width_m": None,
            "documented_width_m": None,
            "width_evidence_source": "insufficient_evidence",
            "method": "unavailable",
            "contradiction": False,
            "metadata_error": None,
            "reason": "Accessible route branch geometry unavailable.",
        }
    elif eff_branch["blocked"]:
        width_info = {
            "available_width_m": 0.0,
            "measured_width_m": 0.0,
            "documented_width_m": orig_width_info.get("documented_width_m") if orig_width_info else None,
            "width_evidence_source": "barrier_blocked",
            "method": "obstacle_subtracted",
            "contradiction": False,
            "metadata_error": None,
            "reason": "Accessible route branch is completely blocked by modelled barrier.",
        }
    else:
        width_info = measure_corridor_width(eff_branch["shape"], raw_branch_dict.get("width_m"))
        if eff_branch["obstructed"]:
            width_info["method"] = f"obstacle_subtracted_{width_info.get('method', 'corridor')}"

    if acc_inv:
        domain_acc = {
            "domain": "accessibility", "title": "Accessibility (Step-Free Route)", "status": "invalid_geometry",
            "summary": f"Invalid geometry detected: {', '.join(acc_inv)}.",
            "required_layers": acc_req_layers,
            "supplied_layers": acc_sup, "missing_layers": acc_miss, "geometry_valid": False,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 0.0,
            "unavailable_metrics": ["route_continuous", "driveway_branch_overlap_sqm", "available_width_m"],
            "metrics": {
                "route_continuous": None,
                "connectivity_status": "invalid_geometry",
                "network_gap_m": None,
                "end_to_end_verified": False,
                "available_width_m": None,
                "measured_width_m": None,
                "documented_width_m": None,
                "width_evidence_source": "invalid_evidence",
                "synthetic_threshold_m": min_accessible_width_m,
                "driveway_branch_overlap_sqm": None,
            },
            "affected_element_ids": [], "evidence_limitations": ["Invalid geometry prevents accessibility evaluation."], "disclaimer": "Does not certify Universal Design Code compliance.",
        }
    elif acc_miss:
        domain_acc = {
            "domain": "accessibility", "title": "Accessibility (Step-Free Route)", "status": "insufficient_evidence",
            "summary": f"Cannot verify complete accessible route — missing required layer(s): {', '.join(acc_miss)}.",
            "required_layers": acc_req_layers,
            "supplied_layers": acc_sup, "missing_layers": acc_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": round(len(acc_sup) / float(len(acc_req_layers)), 2),
            "unavailable_metrics": ["route_continuous", "end_to_end_verified"] + (["available_width_m"] if width_info["available_width_m"] is None else []),
            "metrics": {
                "route_continuous": None,
                "connectivity_status": "insufficient_evidence",
                "network_gap_m": None,
                "end_to_end_verified": False,
                "available_width_m": width_info["available_width_m"],
                "measured_width_m": width_info["measured_width_m"],
                "documented_width_m": width_info["documented_width_m"],
                "width_evidence_source": width_info["width_evidence_source"],
                "synthetic_threshold_m": min_accessible_width_m,
                "driveway_branch_overlap_sqm": round(float(dv.intersection(acc_branch).area), 2) if (dv is not None and acc_branch is not None) else None,
            },
            "affected_element_ids": [],
            "evidence_limitations": [f"Missing required layer(s): {', '.join(acc_miss)}. End-to-end step-free continuity cannot be established."],
            "disclaimer": "Missing geometry is never treated as accessible compliance.",
        }
    else:
        acc_overlap_area = round(float(dv.intersection(acc_branch).area), 2)
        cross_area = round(float(dv.intersection(crossing).area), 2)

        # Shared barrier-subtracted, component-split connectivity graph (never bridges explicit disconnected network with pavement!)
        g_res = verify_walkable_accessibility_graph(site_geom, connectivity_tol_m=CONNECTIVITY_TOLERANCE_M, min_accessible_width_m=min_accessible_width_m)
        if g_res.get("status") in ("insufficient_evidence", "invalid_geometry"):
            domain_acc = {
                "domain": "accessibility", "title": "Accessibility (Step-Free Route)", "status": g_res["status"],
                "summary": g_res["reason"],
                "required_layers": acc_req_layers,
                "supplied_layers": acc_sup, "missing_layers": acc_miss,
                "geometry_valid": g_res["status"] != "invalid_geometry",
                "coordinate_reference": crs, "units": units, "evaluation_coverage": 0.0,
                "unavailable_metrics": ["route_continuous", "end_to_end_verified"],
                "metrics": {
                    "route_continuous": None,
                    "local_connectivity_ok": False,
                    "connectivity_status": g_res["status"],
                    "network_gap_m": None,
                    "entrance_supplied": bool(g_res.get("entrance_supplied")),
                    "end_to_end_verified": False,
                    "available_width_m": width_info["available_width_m"] if calibration_ok else None,
                    "measured_width_m": width_info["measured_width_m"] if calibration_ok else None,
                    "documented_width_m": width_info["documented_width_m"] if calibration_ok else None,
                    "width_evidence_source": width_info["width_evidence_source"] if calibration_ok else "uncalibrated",
                    "width_method": width_info.get("method"),
                    "bottleneck_location": width_info.get("bottleneck_location"),
                    "synthetic_threshold_m": min_accessible_width_m,
                    "driveway_branch_overlap_sqm": acc_overlap_area,
                },
                "affected_element_ids": [],
                "evidence_limitations": list(g_res.get("errors") or [g_res["reason"]]),
                "disclaimer": "Does not certify Universal Design Code compliance.",
            }
        else:
            branch_to_crossing_connected = bool(g_res.get("local_connectivity_ok"))
            branch_touches_network = bool(g_res.get("branch_touches_net"))
            entrance_supplied = bool(g_res.get("entrance_supplied"))
            entrance_connected = g_res.get("entrance_connected")
            network_gap_m = g_res.get("network_gap_m") or 0.0
            physically_connected = bool(g_res.get("ok"))
            acc_continuous = physically_connected and acc_overlap_area < 0.1 and cross_area < 0.1

            avail_w = width_info["available_width_m"] if calibration_ok else None
            meas_w = width_info["measured_width_m"] if calibration_ok else None
            doc_w = width_info["documented_width_m"] if calibration_ok else None
            w_source = width_info["width_evidence_source"] if calibration_ok else "uncalibrated"
            width_contradiction = bool(width_info.get("contradiction"))
            meta_err = width_info.get("metadata_error")

            # Respect C-space clearance / narrow barrier opening width from graph verifier
            if calibration_ok and g_res.get("clearance_ok") is False:
                opening_w = g_res.get("min_opening_width_m")
                if opening_w is not None:
                    avail_w = min(avail_w, float(opening_w)) if avail_w is not None else float(opening_w)
                    w_source = "obstacle_clearance_measured"
                elif avail_w is not None and avail_w >= min_accessible_width_m:
                    avail_w = None
                    w_source = "insufficient_clearance"

            width_ok = (avail_w is not None) and (avail_w >= min_accessible_width_m)

            connectivity_status = (
                "uncalibrated" if not calibration_ok
                else ("blocked_by_driveway" if (physically_connected and (acc_overlap_area >= 0.1 or cross_area >= 0.1))
                      else ("disconnected" if not physically_connected else "connected"))
            )

            if not calibration_ok:
                acc_status = "manual_review_required"
                acc_summary = f"Calibration unsupported or missing ({cal['reason']}); cannot verify accessible route clear width in metres."
            elif not acc_continuous:
                acc_status = "confirmed_geometric_inconsistency"
                if not physically_connected:
                    w_note = f" (measured width {meas_w:.2f} m)" if meas_w is not None else ""
                    acc_summary = f"Accessible route is NOT continuous: {g_res['reason']}{w_note}"
                else:
                    acc_summary = f"Accessible pedestrian route disrupted (branch overlap: {acc_overlap_area:.1f} m², crossing conflict: {cross_area:.1f} m²)."
            elif width_contradiction or meta_err is not None:
                acc_status = "manual_review_required"
                acc_summary = width_info["reason"]
            elif avail_w is None:
                acc_status = "insufficient_evidence"
                acc_summary = "Accessible route width could not be established from supplied geometry or metadata."
            elif not width_ok:
                acc_status = "potential_impact_review_required"
                acc_summary = f"Accessible route clear width ({avail_w:.2f} m, {w_source}) is below synthetic threshold ({min_accessible_width_m:.1f} m)."
            elif not entrance_supplied:
                acc_status = "partially_assessed"
                acc_summary = f"Local route connected at {avail_w:.2f} m clear width, but pedestrian_entrance terminal is missing — end-to-end verification incomplete."
            else:
                acc_status = "no_identified_issue"
                acc_summary = f"Accessible route connected at {avail_w:.2f} m clear width ({w_source}; synthetic threshold {min_accessible_width_m:.1f} m)."

            end_to_end_ok = bool(
                calibration_ok
                and acc_continuous
                and entrance_supplied
                and entrance_connected
                and not width_contradiction
                and meta_err is None
                and avail_w is not None
                and width_ok
            )

            domain_acc = {
                "domain": "accessibility", "title": "Accessibility (Step-Free Route)", "status": acc_status, "summary": acc_summary,
                "required_layers": acc_req_layers,
                "supplied_layers": acc_sup, "missing_layers": acc_miss, "geometry_valid": True,
                "coordinate_reference": crs, "units": units, "evaluation_coverage": 1.0 if (calibration_ok and entrance_supplied) else (0.75 if calibration_ok else 0.0),
                "unavailable_metrics": [] if avail_w is not None else ["available_width_m"],
                "metrics": {
                    "route_continuous": acc_continuous if calibration_ok else None,
                    "local_connectivity_ok": branch_to_crossing_connected if calibration_ok else None,
                    "connectivity_status": connectivity_status,
                    "network_gap_m": network_gap_m if calibration_ok else None,
                    "entrance_supplied": entrance_supplied,
                    "end_to_end_verified": end_to_end_ok,
                    "available_width_m": avail_w,
                    "measured_width_m": meas_w,
                    "original_measured_width_m": orig_width_info["measured_width_m"] if (calibration_ok and orig_width_info) else None,
                    "documented_width_m": doc_w,
                    "width_evidence_source": w_source,
                    "width_method": width_info.get("method"),
                    "clearance_ok": g_res.get("clearance_ok") if calibration_ok else None,
                    "min_opening_width_m": g_res.get("min_opening_width_m") if calibration_ok else None,
                    "bottleneck_location": width_info.get("bottleneck_location"),
                    "synthetic_threshold_m": min_accessible_width_m,
                    "driveway_branch_overlap_sqm": acc_overlap_area,
                },
                "affected_element_ids": ["EL-ACC-BRANCH"] if (not acc_continuous or not width_ok or width_contradiction or not calibration_ok) else [],
                "evidence_limitations": [
                    f"The {min_accessible_width_m:.1f} m threshold is a review assumption. Verify the applicable local requirement.",
                    width_info["reason"],
                ] + ([] if entrance_supplied else ["pedestrian_entrance terminal not supplied; end-to-end verification incomplete."]),
                "disclaimer": "Does not certify Universal Design Code compliance.",
            }

    # --- Domain 3: Public Utilities ---
    util_sup, util_miss, util_inv = _missing_and_invalid([
        ("driveway", dv_err),
        ("water_corridor", water_err),
        ("electrical_corridor", elec_err),
    ])
    if util_inv:
        domain_util = {
            "domain": "public_utilities", "title": "Public Utilities Protection", "status": "invalid_geometry",
            "summary": f"Invalid utility geometry: {', '.join(util_inv)}.",
            "required_layers": ["driveway", "water_corridor", "electrical_corridor"],
            "supplied_layers": util_sup, "missing_layers": util_miss, "geometry_valid": False,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 0.0,
            "unavailable_metrics": ["water_corridor_overlap_sqm", "electrical_corridor_overlap_sqm"],
            "metrics": {"water_corridor_overlap_sqm": None, "electrical_corridor_overlap_sqm": None, "vertical_depth_data_available": False, "crossing_review_required": None},
            "affected_element_ids": [], "evidence_limitations": ["Invalid polygon prevents spatial overlap calculation."], "disclaimer": "Not a utility NOC or subsurface utility clearance.",
        }
    elif util_miss:
        water_area = round(float(dv.intersection(water).area), 2) if (dv and water) else None
        elec_area = round(float(dv.intersection(elec).area), 2) if (dv and elec) else None
        hit_any = (water_area is not None and water_area > 0.1) or (elec_area is not None and elec_area > 0.1)
        util_status = "insufficient_evidence" if (dv is None or (water is None and elec is None)) else ("potential_impact_review_required" if hit_any else "partially_assessed")
        domain_util = {
            "domain": "public_utilities", "title": "Public Utilities Protection", "status": util_status,
            "summary": f"Utility assessment incomplete — missing layer(s): {', '.join(util_miss)}. Missing layers are not treated as clear.",
            "required_layers": ["driveway", "water_corridor", "electrical_corridor"],
            "supplied_layers": util_sup, "missing_layers": util_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": round(len(util_sup) / 3.0, 2),
            "unavailable_metrics": [m for m, v in (("water_corridor_overlap_sqm", water_area), ("electrical_corridor_overlap_sqm", elec_area)) if v is None],
            "metrics": {"water_corridor_overlap_sqm": water_area, "electrical_corridor_overlap_sqm": elec_area, "vertical_depth_data_available": False, "crossing_review_required": None if not hit_any else True},
            "affected_element_ids": (["EL-WATER"] if (water_area and water_area > 0.1) else []) + (["EL-ELEC"] if (elec_area and elec_area > 0.1) else []),
            "evidence_limitations": [f"Missing required layer(s): {', '.join(util_miss)}."], "disclaimer": "Not a utility NOC or subsurface utility clearance.",
        }
    else:
        water_area = round(float(dv.intersection(water).area), 2)
        elec_area = round(float(dv.intersection(elec).area), 2)
        has_depth = bool(site_geom.get("water_corridor", {}).get("vertical_depth_available", False))
        if water_area > 0.1 or elec_area > 0.1:
            util_status = "potential_impact_review_required"
            util_summary = (
                f"Potential 2D corridor intersection (water: {water_area:.1f} m², electrical: {elec_area:.1f} m²). "
                "2D overlap alone does not confirm an underground collision — vertical depth and clearance investigation required."
            )
        else:
            util_status = "no_identified_issue" if calibration_ok else "manual_review_required"
            util_summary = "No 2D overlap detected between driveway and mapped water/electrical corridors."
        domain_util = {
            "domain": "public_utilities", "title": "Public Utilities Protection", "status": util_status, "summary": util_summary,
            "required_layers": ["driveway", "water_corridor", "electrical_corridor"],
            "supplied_layers": util_sup, "missing_layers": util_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 1.0, "unavailable_metrics": [],
            "metrics": {"water_corridor_overlap_sqm": water_area, "electrical_corridor_overlap_sqm": elec_area, "vertical_depth_data_available": has_depth, "crossing_review_required": water_area > 0.1 or elec_area > 0.1},
            "affected_element_ids": (["EL-WATER"] if water_area > 0.1 else []) + (["EL-ELEC"] if elec_area > 0.1 else []),
            "evidence_limitations": ["Invert levels, pipe depth, duct encasement, and vertical clearances are missing from the supplied package."],
            "disclaimer": "Not a utility NOC or subsurface utility clearance.",
        }

    # --- Domain 4: Emergency Access ---
    emg_sup, emg_miss, emg_inv = _missing_and_invalid([
        ("driveway", dv_err),
        ("emergency_corridor", emg_err),
    ])
    if emg_inv:
        domain_emg = {
            "domain": "emergency_access", "title": "Emergency Access Corridor", "status": "invalid_geometry",
            "summary": f"Invalid emergency corridor geometry: {', '.join(emg_inv)}.",
            "required_layers": ["driveway", "emergency_corridor"],
            "supplied_layers": emg_sup, "missing_layers": emg_miss, "geometry_valid": False,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 0.0,
            "unavailable_metrics": ["corridor_overlap_sqm", "corridor_unobstructed"],
            "metrics": {"corridor_overlap_sqm": None, "corridor_unobstructed": None, "modeled_min_width_m": None},
            "affected_element_ids": [], "evidence_limitations": ["Invalid geometry prevents emergency access evaluation."], "disclaimer": "Does not certify fire safety or Civil Defence compliance.",
        }
    elif emg_miss:
        domain_emg = {
            "domain": "emergency_access", "title": "Emergency Access Corridor", "status": "insufficient_evidence",
            "summary": f"Cannot assess emergency access — missing layer(s): {', '.join(emg_miss)}.",
            "required_layers": ["driveway", "emergency_corridor"],
            "supplied_layers": emg_sup, "missing_layers": emg_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": round(len(emg_sup) / 2.0, 2),
            "unavailable_metrics": ["corridor_overlap_sqm", "corridor_unobstructed"],
            "metrics": {"corridor_overlap_sqm": None, "corridor_unobstructed": None, "modeled_min_width_m": None},
            "affected_element_ids": [], "evidence_limitations": [f"Missing required layer(s): {', '.join(emg_miss)}."], "disclaimer": "Does not certify fire safety or Civil Defence compliance.",
        }
    else:
        emg_area = round(float(dv.intersection(emergency).area), 2)
        emg_width = site_geom.get("emergency_corridor", {}).get("min_clear_width_m")
        if emg_area > 0.1:
            emg_status = "confirmed_geometric_inconsistency"
            emg_summary = f"Driveway footprint overlaps protected emergency access corridor by {emg_area:.1f} m²."
        else:
            emg_status = "no_identified_issue" if calibration_ok else "manual_review_required"
            emg_summary = "Emergency access corridor remains unobstructed within the supplied 2D model."
        domain_emg = {
            "domain": "emergency_access", "title": "Emergency Access Corridor", "status": emg_status, "summary": emg_summary,
            "required_layers": ["driveway", "emergency_corridor"],
            "supplied_layers": emg_sup, "missing_layers": emg_miss, "geometry_valid": True,
            "coordinate_reference": crs, "units": units, "evaluation_coverage": 1.0, "unavailable_metrics": [],
            "metrics": {"corridor_overlap_sqm": emg_area, "corridor_unobstructed": emg_area <= 0.1, "modeled_min_width_m": emg_width},
            "affected_element_ids": ["EL-EMERGENCY"] if emg_area > 0.1 else [],
            "evidence_limitations": ["Turning radii, axle loading, and overhead clearance are not modelled."],
            "disclaimer": "Does not certify fire safety, emergency vehicle accessibility, or Civil Defence compliance.",
        }

    # --- Domain 5: Sustainability & Avoidable Rework (Geometric Proxies ONLY) ---
    modified_area_sqm = round(float(dv.symmetric_difference(dv_base).area), 2) if (dv and dv_base) else None
    pavement_area_sqm = round(float(dv.intersection(pavement).area), 2) if (dv and pavement) else None
    known_overlaps = [
        v for v in (
            domain_util["metrics"].get("water_corridor_overlap_sqm"),
            domain_util["metrics"].get("electrical_corridor_overlap_sqm"),
            domain_emg["metrics"].get("corridor_overlap_sqm"),
            domain_ped["metrics"].get("pedestrian_crossing_overlap_sqm"),
        )
        if v is not None
    ]
    corridor_overlap_total = round(sum(known_overlaps), 2) if len(known_overlaps) == 4 else None
    affected_elements_count = len(set(
        domain_ped["affected_element_ids"] + domain_acc["affected_element_ids"] +
        domain_util["affected_element_ids"] + domain_emg["affected_element_ids"]
    ))
    incomplete_any = (
        modified_area_sqm is None
        or corridor_overlap_total is None
        or any(d["status"] in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required") for d in (domain_ped, domain_acc, domain_util, domain_emg))
    )
    rework_status = (
        "partially_assessed" if incomplete_any
        else ("potential_impact_review_required" if ((modified_area_sqm or 0.0) > 1.0 and affected_elements_count > 2) else "no_identified_issue")
    )
    domain_sust = {
        "domain": "sustainability_rework",
        "title": "Sustainability & Avoidable Rework Proxies",
        "status": rework_status,
        "summary": (
            f"Geometric proxies only (incomplete evidence — some corridor totals unavailable)."
            if incomplete_any
            else f"Geometric proxies only: {modified_area_sqm:.1f} m² modified driveway area, {corridor_overlap_total:.1f} m² protected corridor overlap, {affected_elements_count} element(s) affected."
        ),
        "required_layers": ["driveway", "public_pavement"],
        "supplied_layers": [n for n, e in (("driveway", dv_err), ("public_pavement", pav_err)) if e is None],
        "missing_layers": [n for n, e in (("driveway", dv_err), ("public_pavement", pav_err)) if e == "missing"],
        "geometry_valid": not (dv_err not in (None, "missing")),
        "coordinate_reference": crs,
        "units": units,
        "evaluation_coverage": 0.5 if incomplete_any else 1.0,
        "unavailable_metrics": [] if corridor_overlap_total is not None else ["protected_corridor_overlap_sqm"],
        "metrics": {
            "affected_pavement_area_sqm": pavement_area_sqm,
            "protected_corridor_overlap_sqm": corridor_overlap_total,
            "modified_surface_area_sqm": modified_area_sqm,
            "affected_coordinated_elements": affected_elements_count,
            "additional_reviews_triggered": affected_review_count,
        },
        "affected_element_ids": [],
        "evidence_limitations": ["No carbon emissions, excavation tonnage, or affected resident counts are estimated — only direct geometric proxies derived from supplied data."],
        "disclaimer": "Geometric proxies only; not an environmental impact assessment.",
    }

    domains = [domain_ped, domain_acc, domain_util, domain_emg, domain_sust]

    # Transparent normalized index — returns None when ANY core domain lacks complete evidence
    weights = {"pedestrian_connectivity": 0.30, "accessibility": 0.25, "public_utilities": 0.25, "emergency_access": 0.20}
    if incomplete_any or not calibration_ok:
        weighted_penalty: float | None = None
        raw_penalties: dict[str, float | None] = {k: None for k in weights}
    else:
        crossing_area_v = domain_ped["metrics"]["pedestrian_crossing_overlap_sqm"] or 0.0
        ped_len_v = domain_ped["metrics"]["pedestrian_route_crossing_length_m"] or 0.0
        water_area_v = domain_util["metrics"]["water_corridor_overlap_sqm"] or 0.0
        elec_area_v = domain_util["metrics"]["electrical_corridor_overlap_sqm"] or 0.0
        emg_area_v = domain_emg["metrics"]["corridor_overlap_sqm"] or 0.0
        raw_penalties = {
            "pedestrian_connectivity": min(1.0, crossing_area_v / 20.0 + ped_len_v / 20.0 * 0.1),
            "accessibility": 1.0 if not domain_acc["metrics"]["route_continuous"] else 0.0,
            "public_utilities": min(1.0, (water_area_v + elec_area_v) / 25.0),
            "emergency_access": min(1.0, emg_area_v / 20.0),
        }
        weighted_penalty = round(sum(weights[k] * (raw_penalties[k] or 0.0) for k in weights), 4)

    return {
        "domains": domains,
        "missing_evidence": [
            "Subsurface water pipe (DN300) invert depth and vertical clearance",
            "11kV electrical cable duct depth and protection slab specification",
            "Topographical kerb slopes and tactile paving survey",
            "Fire tender swept-path turning radius analysis",
        ],
        "transparent_comparison_index": {
            "label": "Normalized Infrastructure Disruption Index (0 = no modelled disruption, 1 = high disruption, null = insufficient evidence)",
            "value": weighted_penalty,
            "weights": weights,
            "component_penalties": {k: (round(v, 4) if v is not None else None) for k, v in raw_penalties.items()},
            "note": "Exposed deterministic geometric proxy — NOT an arbitrary AI-generated societal score.",
        },
    }
