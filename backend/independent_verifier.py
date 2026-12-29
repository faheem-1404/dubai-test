"""Independent coherent physical geometry verifier (Plotline V5).

Does NOT import from `backend.reverse_design` or reuse candidate construction helpers.
Independently validates:
  - Calibration metadata & all mandatory constraint layers + internal exclusions
  - Single connected candidate polygon & permitted frontage attachment
  - Subsystem coherence: declared `internal_footprint` / `external_footprint` MUST match
    actual `full_poly ∩ plot_boundary` and `full_poly \\ plot_boundary` (never circular!)
  - External off-site crossing envelope (<= 4.5 m from plot boundary & inside road/pavement)
  - Independently measured physical width, depth, and frontage contact length
    (never trusts `driveway_width_m` metadata alone!)
"""
from __future__ import annotations

from typing import Any

from shapely.geometry import LineString
from shapely.ops import unary_union

from .evidence_geometry import (
    effective_branch_geometry_after_barriers,
    extract_permitted_frontages,
    measure_corridor_width,
    validate_calibration,
    validate_geometry,
    verify_walkable_accessibility_graph,
)

REQUIRED_CONSTRAINT_LAYERS = (
    "plot_boundary",
    "emergency_corridor",
    "accessible_route_branch",
    "pedestrian_crossing",
    "water_corridor",
    "electrical_corridor",
)


def _match_frontage(full_poly: Any, frontages: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, float]:
    """Return the permitted frontage with greatest boundary contact length and that contact length."""
    best_frt: dict[str, Any] | None = None
    best_len = 0.0
    poly_band = full_poly.buffer(0.08)
    for frt in frontages:
        seg = LineString([frt["start"], frt["end"]])
        inter = seg.intersection(poly_band)
        ln = float(inter.length) if not inter.is_empty else 0.0
        if ln > best_len:
            best_len = ln
            best_frt = frt
    return best_frt, best_len


def _project_extents(poly: Any, origin: list[float], tangent: list[float], normal: list[float]) -> tuple[float, float, float, float]:
    sx, sy = float(origin[0]), float(origin[1])
    tx, ty = float(tangent[0]), float(tangent[1])
    nx, ny = float(normal[0]), float(normal[1])
    coords = list(poly.exterior.coords)
    ss = [(x - sx) * tx + (y - sy) * ty for x, y in coords]
    ds = [(x - sx) * nx + (y - sy) * ny for x, y in coords]
    return min(ss), max(ss), min(ds), max(ds)


def verify_candidate_geometry_independently(
    site_geom: dict[str, Any],
    candidate: dict[str, Any],
    min_width_m: float = 5.5,
    containment_ratio_threshold: float = 0.99,
    max_external_depth_m: float = 4.5,
    min_internal_depth_m: float = 4.0,
) -> dict[str, Any]:
    """Independently verify a candidate's physical polygon footprint & subsystem coherence."""
    cal = validate_calibration(site_geom)
    if not cal["valid"]:
        return {
            "verified_feasible": False,
            "verification_status": "invalid_geometry",
            "calibration": cal,
            "missing_layers": [],
            "invalid_layers": [],
            "internal_containment_ratio": None,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": [cal["reason"]],
        }

    missing_layers: list[str] = []
    invalid_layers: list[str] = []
    shapes: dict[str, Any] = {}
    has_ped_net = isinstance(site_geom.get("pedestrian_network"), dict) and bool(site_geom["pedestrian_network"].get("segments"))
    req_layers = list(REQUIRED_CONSTRAINT_LAYERS) + ([] if has_ped_net else ["pedestrian_route_main"])
    for lyr in req_layers:
        v = validate_geometry(site_geom.get(lyr))
        if v["status"] == "missing":
            missing_layers.append(lyr)
        elif v["status"] != "valid" or v["shape"] is None:
            invalid_layers.append(f"{lyr}:{v['status']}")
        else:
            shapes[lyr] = v["shape"]

    # Validate internal exclusions if supplied — invalid mandatory exclusion must NEVER be ignored
    exclusion_shapes: list[Any] = []
    exclusions = site_geom.get("internal_exclusions")
    if isinstance(exclusions, list):
        for idx, ex in enumerate(exclusions):
            ve = validate_geometry(ex.get("geometry", ex) if isinstance(ex, dict) else ex)
            if ve["status"] != "valid" or ve["shape"] is None:
                invalid_layers.append(f"internal_exclusions[{idx}]:{ve['status']}")
            else:
                exclusion_shapes.append(ve["shape"])

    if invalid_layers:
        return {
            "verified_feasible": False,
            "verification_status": "invalid_geometry",
            "calibration": cal,
            "missing_layers": missing_layers,
            "invalid_layers": invalid_layers,
            "internal_containment_ratio": None,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": [f"Invalid constraint/exclusion layer(s): {', '.join(invalid_layers)}"],
        }
    if missing_layers:
        return {
            "verified_feasible": False,
            "verification_status": "provisional_incomplete_evidence",
            "calibration": cal,
            "missing_layers": missing_layers,
            "invalid_layers": [],
            "internal_containment_ratio": None,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": [f"Missing constraint layer(s): {', '.join(missing_layers)}"],
        }

    frt_res = extract_permitted_frontages(site_geom)
    if frt_res["status"] != "valid" or not frt_res["frontages"]:
        return {
            "verified_feasible": False,
            "verification_status": "manual_review_required",
            "calibration": cal,
            "missing_layers": [],
            "invalid_layers": [],
            "internal_containment_ratio": None,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": [frt_res.get("reason") or "No permitted frontage established."],
        }

    raw_geom = candidate.get("geometry") or {}
    full_val = validate_geometry(raw_geom)
    if full_val["status"] != "valid" or full_val["shape"] is None or full_val["shape"].geom_type != "Polygon":
        return {
            "verified_feasible": False,
            "verification_status": "invalid_geometry",
            "calibration": cal,
            "missing_layers": [],
            "invalid_layers": [f"candidate_geometry:{full_val['status']}"],
            "internal_containment_ratio": None,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": ["Candidate geometry must be a single valid Polygon."],
        }

    full_poly = full_val["shape"]
    plot_poly = shapes["plot_boundary"]
    violations: list[str] = []

    actual_inside = full_poly.intersection(plot_poly)
    actual_outside = full_poly.difference(plot_poly)

    if actual_inside.is_empty or actual_inside.area <= 0.1:
        return {
            "verified_feasible": False,
            "verification_status": "infeasible",
            "calibration": cal,
            "missing_layers": [],
            "invalid_layers": [],
            "internal_containment_ratio": 0.0,
            "measured_width_m": None,
            "overlaps_m2": {},
            "violations": ["Candidate has no valid internal footprint area inside plot_boundary."],
        }
    if actual_inside.geom_type == "MultiPolygon":
        violations.append("Candidate splits into disconnected internal polygons inside plot_boundary.")

    # Verify declared internal_footprint subsystem coherence (NEVER trust unrelated polygons!)
    internal_raw = candidate.get("internal_footprint") or raw_geom.get("internal_footprint")
    external_raw = candidate.get("external_footprint") or raw_geom.get("external_footprint")
    int_poly = None
    if internal_raw is not None:
        int_val = validate_geometry(internal_raw)
        if int_val["status"] != "valid" or int_val["shape"] is None or int_val["shape"].geom_type != "Polygon":
            violations.append("Declared internal_footprint is invalid or not a single Polygon.")
        else:
            int_poly = int_val["shape"]
            outside_full = float(int_poly.difference(full_poly.buffer(0.05)).area)
            if outside_full > 0.1:
                violations.append(
                    f"Declared internal_footprint does not belong to candidate full geometry ({outside_full:.2f} m² outside full polygon)."
                )
            sym_diff_ratio = float(int_poly.symmetric_difference(actual_inside).area) / max(float(full_poly.area), 1e-6)
            if sym_diff_ratio > 0.03:
                violations.append(
                    f"Declared internal_footprint diverges from actual plot-clipped geometry (symmetric difference {sym_diff_ratio:.1%} > 3%)."
                )
            inside_area = float(int_poly.intersection(plot_poly.buffer(1e-2)).area)
            containment_ratio = round(inside_area / float(int_poly.area), 4)
            if containment_ratio < containment_ratio_threshold:
                violations.append(
                    f"Internal footprint only {containment_ratio:.1%} contained within plot_boundary (required >={containment_ratio_threshold:.0%})."
                )
    else:
        # Without explicit internal_footprint, report non-circular inside/total ratio
        containment_ratio = round(float(actual_inside.area) / max(float(full_poly.area), 1e-6), 4)

    # Verify external_footprint union coherence when provided
    if external_raw is not None and int_poly is not None:
        ext_val = validate_geometry(external_raw)
        if ext_val["status"] != "valid" or ext_val["shape"] is None or ext_val["shape"].geom_type != "Polygon":
            violations.append("Declared external_footprint is invalid or not a single Polygon.")
        else:
            union_diff_ratio = float(int_poly.union(ext_val["shape"]).symmetric_difference(full_poly).area) / max(float(full_poly.area), 1e-6)
            if union_diff_ratio > 0.03:
                violations.append(
                    f"Union of internal and external footprints does not reconstruct full driveway (diff {union_diff_ratio:.1%} > 3%)."
                )

    # Enforce strict external crossing envelope (blocks 80m off-site extensions!)
    excess_outside = float(actual_outside.difference(plot_poly.buffer(max_external_depth_m)).area)
    if excess_outside > 0.1:
        violations.append(
            f"Candidate extends beyond permitted external crossing envelope ({max_external_depth_m:.1f} m off-site; {excess_outside:.1f} m² excess)."
        )

    # Check external road/pavement coverage
    road_shapes = []
    for rk in ("public_pavement", "public_road_frontage", "road_frontage", "road_corridor"):
        vr = validate_geometry(site_geom.get(rk))
        if vr["status"] == "valid" and vr["shape"] is not None:
            road_shapes.append(vr["shape"])
    road_contact = None
    if road_shapes:
        road_union = unary_union(road_shapes).buffer(0.35)
        road_contact = round(float(full_poly.intersection(road_union).area), 4)
        if road_contact <= 0.05:
            violations.append("Candidate does not connect to valid public_pavement/road_frontage.")
        elif actual_outside.area > 0.1:
            outside_on_road = float(actual_outside.intersection(road_union).area) / float(actual_outside.area)
            if outside_on_road < 0.95:
                violations.append(
                    f"Only {outside_on_road:.1%} of off-site crossing lies inside permitted road/pavement envelope (required >=95%)."
                )

    # Match permitted frontage & independently measure physical dimensions
    matched_frt, contact_len = _match_frontage(full_poly, frt_res["frontages"])
    measured_width_m: float | None = None
    measured_depth_in_m: float | None = None
    measured_depth_out_m: float | None = None
    if matched_frt is None or contact_len < 0.5:
        violations.append("Candidate does not attach along any permitted frontage segment.")
    else:
        s_min, s_max, d_min, d_max = _project_extents(
            full_poly, matched_frt["start"], matched_frt["tangent"], matched_frt["inward_normal"]
        )
        tangent_span = max(0.0, s_max - s_min)
        total_depth = max(0.0, d_max - d_min)
        area_width = float(full_poly.area) / total_depth if total_depth > 1e-4 else 0.0
        measured_width_m = round(min(tangent_span, area_width * 1.02), 3)
        measured_depth_in_m = round(max(0.0, d_max), 3)
        measured_depth_out_m = round(max(0.0, -d_min), 3)

        if contact_len < min_width_m - 0.15:
            violations.append(f"Measured frontage contact length ({contact_len:.2f} m) < minimum {min_width_m:.2f} m.")
        if measured_width_m < min_width_m - 0.05:
            violations.append(f"Measured physical width ({measured_width_m:.2f} m) < minimum {min_width_m:.2f} m.")
        declared_w = candidate.get("driveway_width_m") or raw_geom.get("width_m")
        if declared_w is not None and abs(measured_width_m - float(declared_w)) > 0.25:
            violations.append(
                f"Declared width ({float(declared_w):.2f} m) contradicts measured physical width ({measured_width_m:.2f} m)."
            )
        if measured_depth_in_m < min_internal_depth_m:
            violations.append(f"Measured internal depth ({measured_depth_in_m:.2f} m) < minimum {min_internal_depth_m:.2f} m.")
        if measured_depth_out_m > max_external_depth_m + 0.05:
            violations.append(f"Measured external crossing depth ({measured_depth_out_m:.2f} m) exceeds limit {max_external_depth_m:.2f} m.")

    # Check internal exclusions against actual_inside
    for idx, ex_shape in enumerate(exclusion_shapes):
        ex_area = float(actual_inside.intersection(ex_shape).area)
        if ex_area > 0.1:
            violations.append(f"Internal footprint overlaps internal exclusion #{idx + 1} ({ex_area:.2f} m²).")

    # Check protected corridors against full footprint
    overlaps: dict[str, float] = {}
    for lyr in ("emergency_corridor", "accessible_route_branch", "pedestrian_crossing", "water_corridor", "electrical_corridor"):
        ov = round(float(full_poly.intersection(shapes[lyr]).area), 4)
        overlaps[lyr] = ov
        if ov > 0.1:
            violations.append(f"Overlaps {lyr} ({ov:.2f} m²).")

    # Independently verify site accessibility (obstacle-subtracted width, entrance terminal, thin-barrier & C-space graph)
    acc_branch_meta = site_geom.get("accessible_route_branch") if isinstance(site_geom.get("accessible_route_branch"), dict) else {}
    eff_branch = effective_branch_geometry_after_barriers(shapes["accessible_route_branch"], site_geom.get("blocked_zones"))
    if eff_branch["blocked"]:
        violations.append("Accessible route branch is completely blocked by modelled barrier.")
    else:
        acc_width_info = measure_corridor_width(eff_branch["shape"], acc_branch_meta.get("width_m"))
        if acc_width_info.get("contradiction"):
            violations.append(f"Accessible route width contradiction: {acc_width_info['reason']}")
        elif acc_width_info.get("metadata_error"):
            violations.append(f"Accessible route invalid width metadata: {acc_width_info['metadata_error']}")
        elif acc_width_info.get("available_width_m") is None:
            violations.append("Accessible route clear width could not be established.")
        elif float(acc_width_info["available_width_m"]) < 2.0:
            violations.append(
                f"Accessible route clear width ({float(acc_width_info['available_width_m']):.2f} m) is below synthetic minimum (2.0 m)."
            )

    acc_graph = verify_walkable_accessibility_graph(site_geom, connectivity_tol_m=0.25, min_accessible_width_m=2.0)
    if not acc_graph.get("entrance_supplied"):
        violations.append("Missing pedestrian_entrance terminal — end-to-end accessibility cannot be verified.")
    elif not acc_graph.get("ok"):
        violations.append(f"Accessibility route disconnected or blocked: {acc_graph['reason']}")

    ok = len(violations) == 0
    return {
        "verified_feasible": ok,
        "verification_status": "feasible" if ok else "infeasible",
        "calibration": cal,
        "missing_layers": [],
        "invalid_layers": [],
        "internal_containment_ratio": containment_ratio,
        "measured_width_m": measured_width_m,
        "measured_depth_in_m": measured_depth_in_m,
        "measured_depth_out_m": measured_depth_out_m,
        "frontage_contact_length_m": round(contact_len, 3),
        "matched_frontage_id": matched_frt.get("id") if matched_frt else None,
        "road_contact_area_m2": road_contact,
        "overlaps_m2": overlaps,
        "violations": violations,
    }
