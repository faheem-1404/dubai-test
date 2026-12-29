"""Shared evidence-aware geometry validation, intersection, bounds, and fingerprinting layer.

Core invariants:
  - Missing geometry -> intersection_confirmed = None, overlap_area_m2 = None
  - Invalid / empty / non-finite geometry -> intersection_confirmed = None, overlap_area_m2 = None
  - Valid geometry, no intersection -> intersection_confirmed = False, overlap_area_m2 = 0.0
  - Valid geometry, confirmed intersection -> intersection_confirmed = True, overlap_area_m2 = measured value
  - Never falls back to hardcoded 60 m plot width or 0.0 driveway centre when required geometry is missing.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from shapely.geometry import LineString, MultiPolygon, Polygon, shape
from shapely.ops import unary_union
import shapely

SUPPORTED_GEOM_TYPES = {"Polygon", "MultiPolygon", "LineString", "MultiLineString", "Point"}

ENGINEERING_LAYER_SCHEMA: dict[str, dict[str, Any]] = {
    "plot_boundary": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "building_footprint": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "public_road_frontage": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "road_frontage": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "road_corridor": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "public_pavement": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "accessible_route_branch": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "pedestrian_crossing": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "water_corridor": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "electrical_corridor": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "emergency_corridor": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "driveway": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "parking_ramp": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True},
    "internal_exclusions": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True, "is_list": True},
    "blocked_zones": {"allowed_types": ("Polygon", "MultiPolygon"), "dimensions": 2, "require_positive_area": True, "is_list": True},
    "pedestrian_route_main": {"allowed_types": ("LineString", "MultiLineString"), "dimensions": 2, "require_positive_length": True},
    "permitted_frontages": {"allowed_types": ("LineString", "MultiLineString"), "dimensions": 2, "require_positive_length": True, "is_list": True},
    "pedestrian_entrance": {"allowed_types": ("Point",), "dimensions": 2},
}


def _all_coords_finite_2d(coords: Any, depth: int = 0) -> tuple[bool, str | None]:
    """Validate that GeoJSON coordinates are finite 2D numeric [x, y] pairs."""
    if not isinstance(coords, (list, tuple)):
        return False, "non_sequence_coordinates"
    if len(coords) == 0:
        return False, "empty_coordinates"
    # Base case: leaf coordinate tuple/list (first item is number or bool)
    first = coords[0]
    if isinstance(first, bool):
        return False, "boolean_coordinate"
    if isinstance(first, (int, float)):
        if len(coords) != 2:
            return False, f"unsupported_dimensionality:{len(coords)}d"
        for c in coords:
            if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(float(c)):
                return False, "non_finite_coordinates"
        return True, None
    for item in coords:
        ok, err = _all_coords_finite_2d(item, depth + 1)
        if not ok:
            return False, err
    return True, None


def validate_geometry(geom_dict: Any) -> dict[str, Any]:
    """Validate a GeoJSON-like 2D geometry dictionary without silently repairing it."""
    if geom_dict is None:
        return {"status": "missing", "shape": None, "error": "missing", "bbox": None, "received_geometry_type": None}
    if not isinstance(geom_dict, dict):
        return {"status": "invalid_geometry", "shape": None, "error": "not_a_dict", "bbox": None, "received_geometry_type": type(geom_dict).__name__}
    gtype = geom_dict.get("type")
    coords = geom_dict.get("coordinates")
    if gtype not in SUPPORTED_GEOM_TYPES:
        return {
            "status": "unsupported_geometry",
            "shape": None,
            "error": f"unsupported_type:{gtype}",
            "bbox": None,
            "received_geometry_type": str(gtype) if gtype is not None else None,
        }
    if coords is None or (isinstance(coords, list) and len(coords) == 0):
        return {
            "status": "empty_geometry",
            "shape": None,
            "error": "empty_coordinates",
            "bbox": None,
            "received_geometry_type": gtype,
        }
    coords_ok, coords_err = _all_coords_finite_2d(coords)
    if not coords_ok:
        status = "unsupported_dimensionality" if (coords_err or "").startswith("unsupported_dimensionality") else "invalid_geometry"
        return {
            "status": status,
            "shape": None,
            "error": coords_err,
            "bbox": None,
            "received_geometry_type": gtype,
        }
    try:
        s = shape({"type": gtype, "coordinates": coords})
    except Exception as exc:
        return {"status": "invalid_geometry", "shape": None, "error": f"parse_error:{type(exc).__name__}", "bbox": None, "received_geometry_type": gtype}
    if s.is_empty:
        return {"status": "empty_geometry", "shape": None, "error": "empty_shape", "bbox": None, "received_geometry_type": gtype}
    if not s.is_valid:
        return {"status": "invalid_geometry", "shape": None, "error": "invalid_topology", "bbox": None, "received_geometry_type": gtype}
    if gtype in ("Polygon", "MultiPolygon") and s.area <= 0.0:
        return {"status": "invalid_geometry", "shape": None, "error": "degenerate_zero_area_polygon", "bbox": None, "received_geometry_type": gtype}
    if gtype in ("LineString", "MultiLineString") and s.length <= 0.0:
        return {"status": "invalid_geometry", "shape": None, "error": "degenerate_zero_length_line", "bbox": None, "received_geometry_type": gtype}
    return {"status": "valid", "shape": s, "error": None, "bbox": [round(float(v), 4) for v in s.bounds], "received_geometry_type": gtype}


def validate_layer_geometry(layer_name: str, geom_obj: Any) -> dict[str, Any]:
    """Validate a named engineering layer against ENGINEERING_LAYER_SCHEMA (type + 2D + topology)."""
    spec = ENGINEERING_LAYER_SCHEMA.get(layer_name)
    allowed_types = list(spec["allowed_types"]) if spec else sorted(SUPPORTED_GEOM_TYPES)
    if geom_obj is None:
        return {
            "valid": False,
            "status": "missing",
            "layer": layer_name,
            "expected_geometry_types": allowed_types,
            "received_geometry_type": None,
            "shape": None,
            "bbox": None,
            "error": "missing",
            "remediation": f"Supply a 2D {' or '.join(allowed_types)} geometry for '{layer_name}'.",
        }
    v = validate_geometry(geom_obj)
    received = v.get("received_geometry_type")
    if v["status"] != "valid":
        return {
            "valid": False,
            "status": v["status"],
            "layer": layer_name,
            "expected_geometry_types": allowed_types,
            "received_geometry_type": received,
            "shape": None,
            "bbox": None,
            "error": v["error"],
            "remediation": f"Provide a valid 2D {' or '.join(allowed_types)} geometry in metres for '{layer_name}'.",
        }
    if spec and received not in spec["allowed_types"]:
        return {
            "valid": False,
            "status": "unsupported_geometry",
            "layer": layer_name,
            "expected_geometry_types": allowed_types,
            "received_geometry_type": received,
            "shape": None,
            "bbox": v["bbox"],
            "error": f"layer_type_mismatch:expected_{'_or_'.join(allowed_types)}:received_{received}",
            "remediation": f"Layer '{layer_name}' requires {' or '.join(allowed_types)}, but received '{received}'. Replace with a valid 2D {' or '.join(allowed_types)}.",
        }
    return {
        "valid": True,
        "status": "valid",
        "layer": layer_name,
        "expected_geometry_types": allowed_types,
        "received_geometry_type": received,
        "shape": v["shape"],
        "bbox": v["bbox"],
        "error": None,
        "remediation": None,
    }


def evaluate_intersection(
    geom_a: Any,
    geom_b: Any,
    name_a: str,
    name_b: str,
    units: str | None = "metres",
    crs: str | None = "LOCAL_PLOT_METRES",
) -> dict[str, Any]:
    """Compute an evidence-aware 2D spatial intersection between two layers."""
    va = validate_geometry(geom_a)
    vb = validate_geometry(geom_b)
    supplied = [n for n, v in ((name_a, va), (name_b, vb)) if v["status"] == "valid"]
    missing = [n for n, v in ((name_a, va), (name_b, vb)) if v["status"] == "missing"]
    invalid = [f"{n}:{v['error']}" for n, v in ((name_a, va), (name_b, vb)) if v["status"] not in ("valid", "missing")]

    if not units or not crs:
        return {
            "evaluation_status": "uncalibrated",
            "intersection_confirmed": None,
            "overlap_area_m2": None,
            "overlap_length_m": None,
            "required_layers": [name_a, name_b],
            "supplied_layers": supplied,
            "missing_layers": missing,
            "invalid_layers": invalid,
            "coordinate_reference": crs,
            "units": units,
            "measurement_method": "shapely_2d",
            "reason": "Missing coordinate reference or measurement units.",
        }
    if invalid:
        return {
            "evaluation_status": "invalid_geometry",
            "intersection_confirmed": None,
            "overlap_area_m2": None,
            "overlap_length_m": None,
            "required_layers": [name_a, name_b],
            "supplied_layers": supplied,
            "missing_layers": missing,
            "invalid_layers": invalid,
            "coordinate_reference": crs,
            "units": units,
            "measurement_method": "shapely_2d",
            "reason": f"Invalid geometry: {', '.join(invalid)}.",
        }
    if missing:
        return {
            "evaluation_status": "missing",
            "intersection_confirmed": None,
            "overlap_area_m2": None,
            "overlap_length_m": None,
            "required_layers": [name_a, name_b],
            "supplied_layers": supplied,
            "missing_layers": missing,
            "invalid_layers": invalid,
            "coordinate_reference": crs,
            "units": units,
            "measurement_method": "shapely_2d",
            "reason": f"Missing required layer(s): {', '.join(missing)}.",
        }

    inter = va["shape"].intersection(vb["shape"])
    area = round(float(inter.area), 4) if not inter.is_empty else 0.0
    length = round(float(inter.length), 4) if not inter.is_empty else 0.0
    confirmed = (area > 0.05) or (length > 0.05 and area == 0.0)
    return {
        "evaluation_status": "valid",
        "intersection_confirmed": confirmed,
        "overlap_area_m2": area,
        "overlap_length_m": length,
        "required_layers": [name_a, name_b],
        "supplied_layers": supplied,
        "missing_layers": [],
        "invalid_layers": [],
        "coordinate_reference": crs,
        "units": units,
        "measurement_method": "shapely_2d",
        "reason": "Intersection computed from valid 2D geometry.",
    }


def extract_plot_bounds(site_geom: dict[str, Any]) -> tuple[float, float, float, float, Any] | None:
    """Extract (min_x, min_y, max_x, max_y, shapely_polygon) from plot_boundary or None if invalid/missing."""
    vp = validate_layer_geometry("plot_boundary", site_geom.get("plot_boundary"))
    if not vp["valid"] or vp["shape"] is None or not isinstance(vp["shape"], (Polygon, MultiPolygon)):
        return None
    min_x, min_y, max_x, max_y = vp["shape"].bounds
    return float(min_x), float(min_y), float(max_x), float(max_y), vp["shape"]


def make_frontage_driveway(
    center_x: float,
    width_m: float,
    min_y: float = 0.0,
    depth_in: float = 14.0,
    depth_out: float = 2.0,
) -> dict[str, Any]:
    """Construct a rectangular driveway footprint anchored to actual plot frontage y = min_y."""
    half = width_m / 2.0
    x1 = round(center_x - half, 3)
    x2 = round(center_x + half, 3)
    y1 = round(min_y - depth_out, 3)
    y2 = round(min_y + depth_in, 3)
    return {
        "type": "Polygon",
        "coordinates": [[[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]]],
        "bbox": [x1, y1, x2, y2],
        "area_sqm": round(width_m * (depth_in + depth_out), 2),
        "center_x_m": round(center_x, 3),
        "width_m": round(width_m, 3),
    }


def compute_evidence_fingerprint(payload: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest for canonical JSON engineering evidence."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def validate_calibration(site_geom: dict[str, Any]) -> dict[str, Any]:
    """Authoritative calibration validator: requires supported SI length unit and coordinate_reference."""
    from .engineering_units import parse_unit

    units = site_geom.get("units") if isinstance(site_geom, dict) else None
    crs = site_geom.get("coordinate_reference") if isinstance(site_geom, dict) else None
    missing: list[str] = []
    if not isinstance(units, str) or not units.strip():
        missing.append("units")
    if not isinstance(crs, str) or not crs.strip():
        missing.append("coordinate_reference")
    if missing:
        return {
            "status": "uncalibrated",
            "valid": False,
            "units": units,
            "unit_factor_to_m": None,
            "coordinate_reference": crs,
            "missing": missing,
            "reason": f"Missing calibration metadata: {', '.join(missing)}.",
        }
    parsed_u = parse_unit(units)
    if parsed_u is None or parsed_u["family"] != "length":
        return {
            "status": "unsupported_units",
            "valid": False,
            "units": units.strip(),
            "unit_factor_to_m": None,
            "coordinate_reference": crs.strip(),
            "missing": [],
            "reason": f"Unsupported measurement unit '{units.strip()}'; cannot interpret coordinates in metres.",
        }
    return {
        "status": "valid",
        "valid": True,
        "units": units.strip(),
        "unit_factor_to_m": float(parsed_u["factor"]),
        "coordinate_reference": crs.strip(),
        "missing": [],
        "reason": "Calibration metadata present and unit supported.",
    }


def normalize_geometry_for_fingerprint(geom_dict: Any) -> dict[str, Any]:
    """Produce a vertex-sensitive canonical representation so distinct shapes with equal bbox differ."""
    v = validate_geometry(geom_dict)
    if v["status"] != "valid" or v["shape"] is None:
        return {"status": v["status"], "error": v["error"]}
    norm = shapely.normalize(v["shape"])
    return {
        "status": "valid",
        "wkt": shapely.to_wkt(norm, rounding_precision=3),
        "area": round(float(norm.area), 3),
        "length": round(float(norm.length), 3),
        "bbox": v["bbox"],
    }


def _inward_normal_for_edge(p0: tuple[float, float], p1: tuple[float, float], plot_poly: Any) -> tuple[tuple[float, float], tuple[float, float], float]:
    """Return (unit_tangent, unit_inward_normal, edge_length) for a boundary edge relative to plot_poly."""
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return (1.0, 0.0), (0.0, 1.0), 0.0
    tx, ty = dx / length, dy / length
    # Two candidate unit normals
    n1 = (-ty, tx)
    n2 = (ty, -tx)
    mx, my = (p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5
    eps = min(0.5, max(0.05, length * 0.02))
    from shapely.geometry import Point

    if plot_poly.buffer(1e-6).contains(Point(mx + n1[0] * eps, my + n1[1] * eps)):
        return (tx, ty), n1, length
    if plot_poly.buffer(1e-6).contains(Point(mx + n2[0] * eps, my + n2[1] * eps)):
        return (tx, ty), n2, length
    return (tx, ty), n1, length


def extract_permitted_frontages(site_geom: dict[str, Any]) -> dict[str, Any]:
    """Extract explicit or road-adjacent permitted frontage line segments with local tangent & inward normal.

    Never guesses a frontage from the bounding box min_y alone.
    If no explicit frontage exists and no boundary segment abuts `public_pavement` / `road_frontage`,
    returns `status="manual_frontage_selection_required"`.
    """
    vp = validate_layer_geometry("plot_boundary", site_geom.get("plot_boundary"))
    if not vp["valid"] or vp["shape"] is None or not isinstance(vp["shape"], (Polygon, MultiPolygon)):
        return {
            "status": "invalid_geometry" if vp["status"] != "missing" else "missing",
            "frontages": [],
            "reason": f"plot_boundary is {vp['status']}: {vp['error']}.",
        }
    plot_poly = vp["shape"]
    if isinstance(plot_poly, MultiPolygon):
        plot_poly = max(plot_poly.geoms, key=lambda g: g.area)

    frontages: list[dict[str, Any]] = []
    explicit_list = site_geom.get("permitted_frontages")
    if isinstance(explicit_list, list) and explicit_list:
        for idx, item in enumerate(explicit_list):
            if not isinstance(item, dict):
                continue
            vf = validate_geometry(item.get("geometry", item))
            if vf["status"] != "valid" or vf["shape"] is None or vf["shape"].geom_type != "LineString":
                continue
            coords = list(vf["shape"].coords)
            for si in range(len(coords) - 1):
                p0 = (float(coords[si][0]), float(coords[si][1]))
                p1 = (float(coords[si + 1][0]), float(coords[si + 1][1]))
                t_vec, n_vec, length = _inward_normal_for_edge(p0, p1, plot_poly)
                if length < 0.5:
                    continue
                frontages.append({
                    "id": item.get("id") or f"FRT-EXP-{idx + 1}-{si + 1}",
                    "source": "explicit_permitted_frontage",
                    "start": [round(p0[0], 4), round(p0[1], 4)],
                    "end": [round(p1[0], 4), round(p1[1], 4)],
                    "length_m": round(length, 4),
                    "tangent": [round(t_vec[0], 6), round(t_vec[1], 6)],
                    "inward_normal": [round(n_vec[0], 6), round(n_vec[1], 6)],
                    "associated_road": item.get("associated_road", "public_road"),
                    "setback_m": float(item.get("setback_m", 0.0)),
                })
        if frontages:
            return {"status": "valid", "frontages": frontages, "reason": "Loaded explicit permitted frontage segment(s)."}

    # Infer only from actual shared boundary with valid road / public pavement geometry
    road_shapes = []
    for rk in ("public_pavement", "public_road_frontage", "road_frontage", "road_corridor"):
        vr = validate_geometry(site_geom.get(rk))
        if vr["status"] == "valid" and vr["shape"] is not None:
            road_shapes.append(vr["shape"])
    if not road_shapes:
        return {
            "status": "manual_frontage_selection_required",
            "frontages": [],
            "reason": "No explicit permitted_frontages or valid public_pavement/road_frontage supplied to identify permitted access boundary.",
        }

    road_union = unary_union(road_shapes).buffer(0.25)
    ring_coords = list(plot_poly.exterior.coords)
    for idx in range(len(ring_coords) - 1):
        p0 = (float(ring_coords[idx][0]), float(ring_coords[idx][1]))
        p1 = (float(ring_coords[idx + 1][0]), float(ring_coords[idx + 1][1]))
        seg = LineString([p0, p1])
        shared = seg.intersection(road_union)
        if shared.is_empty or shared.length < 2.0:
            continue
        t_vec, n_vec, length = _inward_normal_for_edge(p0, p1, plot_poly)
        if length < 2.0:
            continue
        frontages.append({
            "id": f"FRT-ROAD-{idx + 1}",
            "source": "shared_road_boundary",
            "start": [round(p0[0], 4), round(p0[1], 4)],
            "end": [round(p1[0], 4), round(p1[1], 4)],
            "length_m": round(length, 4),
            "tangent": [round(t_vec[0], 6), round(t_vec[1], 6)],
            "inward_normal": [round(n_vec[0], 6), round(n_vec[1], 6)],
            "associated_road": "public_pavement",
            "setback_m": 0.0,
        })

    if not frontages:
        return {
            "status": "manual_frontage_selection_required",
            "frontages": [],
            "reason": "Plot boundary does not share a valid access edge (>=2 m) with the supplied public pavement or road geometry.",
        }
    return {"status": "valid", "frontages": frontages, "reason": "Extracted road-adjacent plot frontage segment(s)."}


def construct_frontage_driveway(
    frontage: dict[str, Any],
    distance_along_m: float,
    width_m: float,
    depth_in: float = 14.0,
    depth_out: float = 2.0,
) -> dict[str, Any]:
    """Construct an oriented driveway aligned to the frontage tangent & inward normal.

    Separates `internal_footprint`, `external_footprint`, and `boundary_connection`.
    """
    sx, sy = float(frontage["start"][0]), float(frontage["start"][1])
    tx, ty = float(frontage["tangent"][0]), float(frontage["tangent"][1])
    nx, ny = float(frontage["inward_normal"][0]), float(frontage["inward_normal"][1])
    half = width_m / 2.0

    def pt(s: float, d: float) -> list[float]:
        return [round(sx + tx * s + nx * d, 3), round(sy + ty * s + ny * d, 3)]

    s0 = distance_along_m - half
    s1 = distance_along_m + half

    internal_ring = [pt(s0, 0.0), pt(s1, 0.0), pt(s1, depth_in), pt(s0, depth_in), pt(s0, 0.0)]
    external_ring = [pt(s0, -depth_out), pt(s1, -depth_out), pt(s1, 0.0), pt(s0, 0.0), pt(s0, -depth_out)]
    full_ring = [pt(s0, -depth_out), pt(s1, -depth_out), pt(s1, depth_in), pt(s0, depth_in), pt(s0, -depth_out)]
    conn_line = [pt(s0, 0.0), pt(s1, 0.0)]

    full_poly = Polygon(full_ring)
    minx, miny, maxx, maxy = full_poly.bounds
    cxy = pt(distance_along_m, 0.0)
    orient_deg = round(math.degrees(math.atan2(ty, tx)), 2)

    return {
        "type": "Polygon",
        "coordinates": [full_ring],
        "bbox": [round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3)],
        "area_sqm": round(width_m * (depth_in + depth_out), 2),
        "center_x_m": round(cxy[0], 3),
        "center_y_m": round(cxy[1], 3),
        "center_xy": cxy,
        "width_m": round(width_m, 3),
        "orientation_deg": orient_deg,
        "frontage_id": frontage.get("id", "FRT-1"),
        "distance_along_m": round(distance_along_m, 3),
        "internal_footprint": {
            "type": "Polygon",
            "coordinates": [internal_ring],
            "area_sqm": round(width_m * depth_in, 2),
        },
        "external_footprint": {
            "type": "Polygon",
            "coordinates": [external_ring],
            "area_sqm": round(width_m * depth_out, 2),
        },
        "boundary_connection": {
            "type": "LineString",
            "coordinates": conn_line,
            "length_m": round(width_m, 3),
        },
    }


def parse_numeric_metadata(raw_val: Any) -> dict[str, Any]:
    """Safely parse a positive finite numeric engineering metadata field without raising ValueError."""
    if raw_val is None:
        return {"status": "missing", "value": None, "error": None}
    if isinstance(raw_val, bool):
        return {"status": "invalid_metadata", "value": None, "error": "boolean_value_not_numeric"}
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        return {"status": "invalid_metadata", "value": None, "error": f"non_numeric_value:{raw_val!r}"}
    if not math.isfinite(val):
        return {"status": "invalid_metadata", "value": None, "error": "non_finite_value"}
    if val <= 0.0:
        return {"status": "invalid_metadata", "value": None, "error": f"non_positive_value:{val}"}
    return {"status": "valid", "value": round(val, 4), "error": None}


def measure_corridor_width(
    geom_shape: Any,
    metadata_width_raw: Any = None,
    contradiction_tol_m: float = 0.25,
) -> dict[str, Any]:
    """Orientation-independent geometric corridor clear-width measurement with vertex-event bottleneck detection.

    - Exact rectangle check: only uses minimum_rotated_rectangle short side when polygon has no holes
      AND symmetric_difference(mrr).area <= max(1e-4, 0.002 * mrr.area).
    - Non-rectangular / notched / holed polygons: projects ALL exterior + interior-hole vertices onto the
      MRR principal axis and evaluates perpendicular cross-sections at every vertex-interval midpoint.
    - Never sums disconnected cross-section components across a hole; takes the widest single connected
      traversable span per slice, then the minimum across slices.
    - Never defaults to a fabricated width (e.g. 2.2 m).
    """
    meta = parse_numeric_metadata(metadata_width_raw)
    doc_w = meta["value"] if meta["status"] == "valid" else None
    meta_err = meta["error"] if meta["status"] == "invalid_metadata" else None

    measured_w: float | None = None
    method = "unavailable"
    solidity: float | None = None
    bottleneck_location: list[float] | None = None

    if geom_shape is not None and isinstance(geom_shape, (Polygon, MultiPolygon)) and geom_shape.is_valid and not geom_shape.is_empty and geom_shape.area > 0.0:
        poly = max(geom_shape.geoms, key=lambda g: g.area) if isinstance(geom_shape, MultiPolygon) else geom_shape
        mrr = poly.minimum_rotated_rectangle
        if isinstance(mrr, Polygon) and len(mrr.exterior.coords) >= 4:
            rc = list(mrr.exterior.coords)
            e0 = math.hypot(rc[1][0] - rc[0][0], rc[1][1] - rc[0][1])
            e1 = math.hypot(rc[2][0] - rc[1][0], rc[2][1] - rc[1][1])
            short_side = min(e0, e1)
            long_side = max(e0, e1)
            mrr_area = max(mrr.area, 1e-9)
            solidity = round(float(poly.area / mrr_area), 4)
            is_exact_rect = (len(poly.interiors) == 0) and (poly.symmetric_difference(mrr).area <= max(1e-4, 0.002 * mrr_area))
            if is_exact_rect:
                measured_w = round(float(short_side), 4)
                method = "exact_rectangle_mrr"
            else:
                # Principal axis along the longer edge of MRR
                if e0 >= e1:
                    p_start, p_end = rc[0], rc[1]
                    p_perp = (rc[2][0] - rc[1][0], rc[2][1] - rc[1][1])
                else:
                    p_start, p_end = rc[1], rc[2]
                    p_perp = (rc[1][0] - rc[0][0], rc[1][1] - rc[0][1])
                ux = (p_end[0] - p_start[0]) / max(long_side, 1e-9)
                uy = (p_end[1] - p_start[1]) / max(long_side, 1e-9)
                plen = math.hypot(p_perp[0], p_perp[1])
                nx, ny = (p_perp[0] / max(plen, 1e-9)), (p_perp[1] / max(plen, 1e-9))
                cx0 = (rc[0][0] + rc[2][0]) * 0.5
                cy0 = (rc[0][1] + rc[2][1]) * 0.5
                span = short_side * 1.5 + 1.0

                # Collect ALL exterior & interior-hole vertex projections onto principal axis
                all_pts = list(poly.exterior.coords)
                for ring in poly.interiors:
                    all_pts.extend(list(ring.coords))
                t_vals = sorted({round((px - cx0) * ux + (py - cy0) * uy, 6) for px, py in all_pts})
                # Build sample stations at midpoints of every consecutive vertex interval + uniform grid
                stations: list[float] = []
                for idx_t in range(len(t_vals) - 1):
                    if t_vals[idx_t + 1] - t_vals[idx_t] > 1e-4:
                        stations.append(0.5 * (t_vals[idx_t] + t_vals[idx_t + 1]))
                for step in range(1, 16):
                    stations.append(-0.5 * long_side + (step / 16.0) * long_side)

                min_slice_w: float | None = None
                min_loc: list[float] | None = None
                t_lo = t_vals[0] if t_vals else -0.5 * long_side
                t_hi = t_vals[-1] if t_vals else 0.5 * long_side
                margin = min(0.02, 0.01 * long_side)

                for t in stations:
                    if t <= t_lo + margin or t >= t_hi - margin:
                        continue
                    mx = cx0 + ux * t
                    my = cy0 + uy * t
                    probe = LineString([(mx - nx * span, my - ny * span), (mx + nx * span, my + ny * span)])
                    inter = poly.intersection(probe)
                    if inter.is_empty:
                        continue
                    # Never sum disconnected segments across holes — take max single traversable span
                    gtype = inter.geom_type
                    if gtype == "LineString":
                        span_w = float(inter.length)
                    elif gtype in ("MultiLineString", "GeometryCollection"):
                        seg_lens = [float(g.length) for g in inter.geoms if g.geom_type == "LineString" and g.length > 1e-5]
                        span_w = max(seg_lens) if seg_lens else 0.0
                    else:
                        continue
                    if span_w > 1e-4 and (min_slice_w is None or span_w < min_slice_w):
                        min_slice_w = span_w
                        min_loc = [round(mx, 3), round(my, 3)]

                if min_slice_w is not None:
                    measured_w = round(min_slice_w, 4)
                    bottleneck_location = min_loc
                    method = "vertex_event_cross_section"
                else:
                    measured_w = round(float(short_side), 4)
                    method = "minimum_rotated_rectangle_fallback"

    if meta_err is not None:
        return {
            "available_width_m": measured_w,
            "measured_width_m": measured_w,
            "documented_width_m": None,
            "width_evidence_source": "invalid_evidence",
            "method": method,
            "solidity": solidity,
            "bottleneck_location": bottleneck_location,
            "contradiction": False,
            "metadata_error": meta_err,
            "reason": f"Invalid width metadata ({meta_err}); geometric measurement is {measured_w} m.",
        }

    if measured_w is None and doc_w is None:
        return {
            "available_width_m": None,
            "measured_width_m": None,
            "documented_width_m": None,
            "width_evidence_source": "insufficient_evidence",
            "method": method,
            "solidity": solidity,
            "bottleneck_location": None,
            "contradiction": False,
            "metadata_error": None,
            "reason": "Neither valid corridor polygon geometry nor valid width metadata is available.",
        }

    if measured_w is not None and doc_w is not None:
        tol = max(contradiction_tol_m, 0.15 * max(measured_w, doc_w))
        if abs(measured_w - doc_w) > tol:
            return {
                "available_width_m": round(min(measured_w, doc_w), 4),
                "measured_width_m": measured_w,
                "documented_width_m": doc_w,
                "width_evidence_source": "contradictory_evidence",
                "method": method,
                "solidity": solidity,
                "bottleneck_location": bottleneck_location,
                "contradiction": True,
                "metadata_error": None,
                "reason": f"Documented width ({doc_w:.2f} m) contradicts geometrically measured width ({measured_w:.2f} m).",
            }
        return {
            "available_width_m": measured_w,
            "measured_width_m": measured_w,
            "documented_width_m": doc_w,
            "width_evidence_source": "geometrically_measured",
            "method": method,
            "solidity": solidity,
            "bottleneck_location": bottleneck_location,
            "contradiction": False,
            "metadata_error": None,
            "reason": f"Geometrically measured ({measured_w:.2f} m) consistent with documented metadata ({doc_w:.2f} m).",
        }

    if measured_w is not None:
        return {
            "available_width_m": measured_w,
            "measured_width_m": measured_w,
            "documented_width_m": None,
            "width_evidence_source": "geometrically_measured",
            "method": method,
            "solidity": solidity,
            "bottleneck_location": bottleneck_location,
            "contradiction": False,
            "metadata_error": None,
            "reason": f"Geometrically measured ({measured_w:.2f} m) via {method}; width metadata not supplied.",
        }

    return {
        "available_width_m": doc_w,
        "measured_width_m": None,
        "documented_width_m": doc_w,
        "width_evidence_source": "documented_metadata",
        "method": method,
        "solidity": solidity,
        "bottleneck_location": None,
        "contradiction": False,
        "metadata_error": None,
        "reason": f"Using documented metadata ({doc_w:.2f} m); corridor polygon unavailable for independent check.",
    }


def _validate_point_2d(pt: Any, field_path: str) -> tuple[tuple[float, float] | None, str | None]:
    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
        return None, f"{field_path}: expected 2D numeric coordinate [x, y], got {pt!r}."
    x, y = pt[0], pt[1]
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None, f"{field_path}: coordinates must be finite numbers, got {pt!r}."
    fx, fy = float(x), float(y)
    if not (math.isfinite(fx) and math.isfinite(fy)):
        return None, f"{field_path}: coordinates must be finite numbers."
    return (fx, fy), None


def validate_pedestrian_network(net: Any) -> dict[str, Any]:
    """Validate nested pedestrian_network structures with field-level error paths before calling Shapely/NetworkX."""
    if net is None:
        return {"valid": False, "status": "missing", "errors": [], "segments": [], "origin": None, "destination": None}
    if not isinstance(net, dict):
        return {"valid": False, "status": "invalid_geometry", "errors": ["pedestrian_network: expected a JSON object."], "segments": [], "origin": None, "destination": None}
    if not net:
        return {"valid": False, "status": "empty_network", "errors": ["pedestrian_network is empty; provide segments, origin, and destination."], "segments": [], "origin": None, "destination": None}

    errors: list[str] = []
    origin_pt: tuple[float, float] | None = None
    dest_pt: tuple[float, float] | None = None

    if "origin" in net and net.get("origin") is not None:
        origin_pt, o_err = _validate_point_2d(net.get("origin"), "pedestrian_network.origin")
        if o_err:
            errors.append(o_err)
    if "destination" in net and net.get("destination") is not None:
        dest_pt, d_err = _validate_point_2d(net.get("destination"), "pedestrian_network.destination")
        if d_err:
            errors.append(d_err)

    raw_segs = net.get("segments")
    if not isinstance(raw_segs, list) or len(raw_segs) == 0:
        errors.append("pedestrian_network.segments: must be a non-empty array of segment objects.")
        return {"valid": False, "status": "invalid_geometry", "errors": errors, "segments": [], "origin": origin_pt, "destination": dest_pt}

    valid_segs: list[dict[str, Any]] = []
    for si, seg in enumerate(raw_segs):
        seg_path = f"pedestrian_network.segments[{si}]"
        if not isinstance(seg, dict):
            errors.append(f"{seg_path}: expected a JSON object.")
            continue
        coords = seg.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2:
            errors.append(f"{seg_path}.coordinates: must contain at least 2 coordinate pairs.")
            continue
        parsed_pts: list[tuple[float, float]] = []
        seg_bad = False
        for ci, c in enumerate(coords):
            pt, c_err = _validate_point_2d(c, f"{seg_path}.coordinates[{ci}]")
            if c_err:
                errors.append(c_err)
                seg_bad = True
            elif pt is not None:
                parsed_pts.append(pt)
        if seg_bad:
            continue
        ls = LineString(parsed_pts)
        if ls.is_empty or ls.length <= 1e-4:
            errors.append(f"{seg_path}.coordinates: degenerate zero-length segment.")
            continue
        valid_segs.append({"id": seg.get("id") or f"seg_{si}", "coordinates": [[p[0], p[1]] for p in parsed_pts], "shape": ls})

    if errors:
        return {"valid": False, "status": "invalid_geometry", "errors": errors, "segments": valid_segs, "origin": origin_pt, "destination": dest_pt}
    return {"valid": True, "status": "valid", "errors": [], "segments": valid_segs, "origin": origin_pt, "destination": dest_pt}


def validate_blocked_zones(zones: Any) -> dict[str, Any]:
    """Validate nested blocked_zones array with field-level error paths."""
    if zones is None:
        return {"valid": True, "status": "missing", "errors": [], "shapes": []}
    if not isinstance(zones, list):
        return {"valid": False, "status": "invalid_geometry", "errors": ["blocked_zones: expected an array of Polygon/MultiPolygon objects."], "shapes": []}
    errors: list[str] = []
    shapes: list[Any] = []
    for i, z in enumerate(zones):
        vz = validate_layer_geometry("blocked_zones", z)
        if not vz["valid"] or vz["shape"] is None:
            errors.append(f"blocked_zones[{i}]: {vz['error'] or vz['status']}. {vz['remediation']}")
        else:
            shapes.append(vz["shape"])
    if errors:
        return {"valid": False, "status": "invalid_geometry", "errors": errors, "shapes": shapes}
    return {"valid": True, "status": "valid", "errors": [], "shapes": shapes}


def _split_atomic_geoms(geom: Any, min_area: float = 1e-4, min_length: float = 1e-4) -> list[Any]:
    """Split MultiPolygon / MultiLineString / GeometryCollection into separate connected atomic components."""
    if geom is None or geom.is_empty:
        return []
    gtype = geom.geom_type
    if gtype == "Polygon":
        return [geom] if geom.area >= min_area else []
    if gtype == "LineString":
        return [geom] if geom.length >= min_length else []
    if gtype == "Point":
        return [geom]
    if gtype in ("MultiPolygon", "MultiLineString", "GeometryCollection"):
        parts: list[Any] = []
        for g in geom.geoms:
            parts.extend(_split_atomic_geoms(g, min_area=min_area, min_length=min_length))
        return parts
    return []


def effective_branch_geometry_after_barriers(branch_shape: Any, blocked_zones_raw: Any) -> dict[str, Any]:
    """Return effective traversable branch geometry after subtracting valid blocked_zones."""
    from shapely.ops import unary_union

    if branch_shape is None or branch_shape.is_empty:
        return {"shape": None, "parts": [], "obstructed": False, "blocked": True}
    bz_val = validate_blocked_zones(blocked_zones_raw)
    if not bz_val["shapes"]:
        return {"shape": branch_shape, "parts": _split_atomic_geoms(branch_shape), "obstructed": False, "blocked": False}
    barrier_union = unary_union(bz_val["shapes"])
    try:
        rem = branch_shape.difference(barrier_union)
    except Exception:
        return {"shape": branch_shape, "parts": _split_atomic_geoms(branch_shape), "obstructed": False, "blocked": False}
    obstructed = bool(branch_shape.intersects(barrier_union) and (branch_shape.intersection(barrier_union).area > 1e-6))
    parts = _split_atomic_geoms(rem)
    if not parts or rem.is_empty:
        return {"shape": None, "parts": [], "obstructed": True, "blocked": True}
    return {"shape": rem, "parts": parts, "obstructed": obstructed, "blocked": False}


def verify_walkable_accessibility_graph(
    site_geom: dict[str, Any],
    connectivity_tol_m: float = 0.25,
    min_accessible_width_m: float = 2.0,
) -> dict[str, Any]:
    """Shared deterministic barrier-subtracted, component-split, clearance-aware accessibility evaluator.

    - Subtracts valid blocked_zones from every walkable geometry and splits resulting MultiGeometries.
    - NEVER reconnects separated geometries across a known blocked_zone interior, regardless of
      how thin the barrier is (even 0.01 m).
    - When explicit pedestrian_network is supplied, validates it strictly and NEVER uses public_pavement
      to bridge an explicitly disconnected network.
    - When blocked_zones are present, verifies wheelchair clearance via configuration-space
      obstacle expansion (radius = min_accessible_width_m / 2 - 0.01 m).
    - Requires valid pedestrian_entrance for end_to_end_verified=True.
    """
    from shapely.ops import nearest_points, unary_union
    import networkx as nx

    cal = validate_calibration(site_geom)
    bz_val = validate_blocked_zones(site_geom.get("blocked_zones"))
    barrier_union = unary_union(bz_val["shapes"]) if bz_val["shapes"] else None

    v_br = validate_layer_geometry("accessible_route_branch", site_geom.get("accessible_route_branch"))
    v_cr = validate_layer_geometry("pedestrian_crossing", site_geom.get("pedestrian_crossing"))
    v_pav = validate_layer_geometry("public_pavement", site_geom.get("public_pavement"))
    v_ent = validate_layer_geometry("pedestrian_entrance", site_geom.get("pedestrian_entrance"))
    has_explicit_net = "pedestrian_network" in site_geom and site_geom.get("pedestrian_network") is not None

    if has_explicit_net:
        net_val = validate_pedestrian_network(site_geom.get("pedestrian_network"))
        if not net_val["valid"]:
            return {
                "ok": False,
                "status": "insufficient_evidence" if net_val["status"] == "empty_network" else "invalid_geometry",
                "route_continuous": None,
                "local_connectivity_ok": False,
                "clearance_ok": None,
                "min_opening_width_m": None,
                "end_to_end_verified": False,
                "entrance_supplied": v_ent["valid"],
                "network_gap_m": None,
                "reason": "; ".join(net_val["errors"]),
                "errors": net_val["errors"],
            }
    else:
        net_val = None

    if not cal["valid"]:
        return {
            "ok": False,
            "status": "manual_review_required",
            "route_continuous": None,
            "local_connectivity_ok": None,
            "clearance_ok": None,
            "min_opening_width_m": None,
            "end_to_end_verified": False,
            "entrance_supplied": v_ent["valid"],
            "network_gap_m": None,
            "reason": cal["reason"],
            "errors": [cal["reason"]],
        }

    def _subtract_geom(g: Any, obs: Any) -> list[Any]:
        if g is None or g.is_empty:
            return []
        if obs is not None:
            try:
                g = g.difference(obs)
            except Exception:
                return []
        return _split_atomic_geoms(g)

    def _segment_blocked(g_a: Any, g_b: Any, obs: Any) -> bool:
        if obs is None:
            return False
        try:
            pa, pb = nearest_points(g_a, g_b)
            if pa.distance(pb) <= 1e-9:
                return False
            seg = LineString([pa, pb])
            if seg.intersects(obs):
                return True
            mid = seg.interpolate(0.5, normalized=True)
            return bool(obs.contains(mid))
        except Exception:
            return False

    def _build_and_check_graph(obs: Any, tol: float) -> tuple[bool, bool, bool, bool | None, dict[str, int], float, float]:
        branch_parts = _subtract_geom(v_br["shape"], obs) if v_br["valid"] else []
        crossing_parts = _subtract_geom(v_cr["shape"], obs) if v_cr["valid"] else []
        if not branch_parts or not crossing_parts:
            return False, False, False, False, {"branch": len(branch_parts), "crossing": len(crossing_parts), "network": 0}, 0.0, 0.0

        g = nx.Graph()
        nodes: dict[str, Any] = {}
        branch_ids: list[str] = []
        crossing_ids: list[str] = []
        net_ids: list[str] = []

        for i, bp in enumerate(branch_parts):
            nid = f"branch_{i}"
            nodes[nid] = bp
            branch_ids.append(nid)
            g.add_node(nid)
        for i, cp in enumerate(crossing_parts):
            nid = f"crossing_{i}"
            nodes[nid] = cp
            crossing_ids.append(nid)
            g.add_node(nid)

        if has_explicit_net and net_val is not None:
            for s in net_val["segments"]:
                for j, sp in enumerate(_subtract_geom(s["shape"], obs)):
                    nid = f"net_{s['id']}_{j}"
                    nodes[nid] = sp
                    net_ids.append(nid)
                    g.add_node(nid)
        else:
            v_ped = validate_layer_geometry("pedestrian_route_main", site_geom.get("pedestrian_route_main"))
            if v_ped["valid"] and v_ped["shape"] is not None:
                for j, sp in enumerate(_subtract_geom(v_ped["shape"], obs)):
                    nid = f"ped_{j}"
                    nodes[nid] = sp
                    net_ids.append(nid)
                    g.add_node(nid)
            if v_pav["valid"] and v_pav["shape"] is not None:
                for j, pp in enumerate(_subtract_geom(v_pav["shape"], obs)):
                    nid = f"pav_{j}"
                    nodes[nid] = pp
                    g.add_node(nid)

        node_keys = list(nodes.keys())
        for ia in range(len(node_keys)):
            for ib in range(ia + 1, len(node_keys)):
                ka, kb = node_keys[ia], node_keys[ib]
                ga, gb = nodes[ka], nodes[kb]
                if float(ga.distance(gb)) <= tol and not _segment_blocked(ga, gb, obs):
                    g.add_edge(ka, kb)

        net_od_ok = True
        if has_explicit_net and net_val is not None and net_val.get("origin") and net_val.get("destination"):
            from shapely.geometry import Point as _Pt

            orig_pt = _Pt(net_val["origin"])
            dest_pt = _Pt(net_val["destination"])
            orig_nodes = [nid for nid in net_ids if float(nodes[nid].distance(orig_pt)) <= 1.5 and not _segment_blocked(orig_pt, nodes[nid], obs)]
            dest_nodes = [nid for nid in net_ids if float(nodes[nid].distance(dest_pt)) <= 1.5 and not _segment_blocked(dest_pt, nodes[nid], obs)]
            net_od_ok = any(nx.has_path(g, on, dn) for on in orig_nodes for dn in dest_nodes)

        branch_to_crossing = any(nx.has_path(g, bi, ci) for bi in branch_ids for ci in crossing_ids)
        branch_touches_net = any(g.has_edge(bi, ni) for bi in branch_ids for ni in net_ids) if net_ids else False

        ent_ok: bool | None = None
        d_ent = 0.0
        if v_ent["valid"] and v_ent["shape"] is not None:
            ent_pt = v_ent["shape"]
            if obs is not None and ent_pt.intersects(obs):
                ent_ok = False
            else:
                d_ent = min(float(nodes[bi].distance(ent_pt)) for bi in branch_ids)
                ent_branch_nodes = [
                    bi for bi in branch_ids
                    if float(nodes[bi].distance(ent_pt)) <= tol and not _segment_blocked(ent_pt, nodes[bi], obs)
                ]
                ent_ok = any(nx.has_path(g, eb, ci) for eb in ent_branch_nodes for ci in crossing_ids)

        d_net = min((float(nodes[bi].distance(nodes[ni])) for bi in branch_ids for ni in net_ids), default=0.0) if net_ids else 0.0
        return branch_to_crossing, branch_touches_net, net_od_ok, ent_ok, {"branch": len(branch_parts), "crossing": len(crossing_parts), "network": len(net_ids)}, d_net, d_ent

    branch_to_crossing, branch_touches_net, net_od_ok, entrance_connected, comp_counts, dist_to_net, dist_entrance = _build_and_check_graph(barrier_union, connectivity_tol_m)
    entrance_supplied = v_ent["valid"] and v_ent["shape"] is not None

    if comp_counts["branch"] == 0:
        return {
            "ok": False, "status": "confirmed_geometric_inconsistency", "route_continuous": False,
            "local_connectivity_ok": False, "clearance_ok": False, "min_opening_width_m": 0.0,
            "end_to_end_verified": False, "entrance_supplied": entrance_supplied, "network_gap_m": None,
            "reason": "Accessible route branch is completely blocked by modelled barrier.", "errors": [],
        }
    if comp_counts["crossing"] == 0:
        return {
            "ok": False, "status": "confirmed_geometric_inconsistency", "route_continuous": False,
            "local_connectivity_ok": False, "clearance_ok": False, "min_opening_width_m": 0.0,
            "end_to_end_verified": False, "entrance_supplied": entrance_supplied, "network_gap_m": None,
            "reason": "Pedestrian crossing is completely blocked by modelled barrier.", "errors": [],
        }

    physically_connected = branch_to_crossing and net_od_ok and (entrance_connected is not False)
    clearance_ok: bool | None = True if physically_connected else False
    min_opening_width_m: float | None = None

    if physically_connected and barrier_union is not None and bz_val["shapes"]:
        cspace_r = max(0.0, (float(min_accessible_width_m) / 2.0) - 0.01)
        opening_dists: list[float] = []
        b_shapes = bz_val["shapes"]
        for i in range(len(b_shapes)):
            for j in range(i + 1, len(b_shapes)):
                d_ij = float(b_shapes[i].distance(b_shapes[j]))
                if d_ij > 1e-6:
                    opening_dists.append(d_ij)
        if opening_dists:
            min_opening_width_m = round(min(opening_dists), 3)

        if cspace_r > 0.0:
            cspace_obs = barrier_union.buffer(cspace_r, cap_style=1, join_style=2)
            cs_b2c, _cs_bnet, cs_od, cs_ent, _cs_counts, _cs_dnet, _cs_dent = _build_and_check_graph(cspace_obs, max(connectivity_tol_m, 0.35))
            if not (cs_b2c and cs_od and (cs_ent is not False)):
                clearance_ok = False
                physically_connected = False
            else:
                clearance_ok = True

    gap_m = round(max(0.0, dist_to_net if not branch_touches_net else 0.0, dist_entrance if (entrance_supplied and not entrance_connected) else 0.0), 3)

    if physically_connected:
        status = "connected"
        reason = "Connected barrier-free route verified across graph components."
    elif clearance_ok is False and branch_to_crossing and net_od_ok and (entrance_connected is not False):
        status = "insufficient_clearance"
        if min_opening_width_m is not None:
            reason = f"Barrier opening/clearance ({min_opening_width_m:.2f} m) is below required synthetic wheelchair width ({min_accessible_width_m:.1f} m)."
        else:
            reason = f"Modelled obstruction restricts traversable wheelchair clearance below required synthetic width ({min_accessible_width_m:.1f} m)."
    elif not net_od_ok:
        status = "disconnected"
        reason = "Explicit pedestrian network origin and destination are disconnected."
    elif entrance_supplied and not entrance_connected:
        status = "disconnected"
        reason = f"pedestrian_entrance is disconnected or blocked (gap {dist_entrance:.2f} m)."
    else:
        status = "disconnected"
        reason = "No barrier-free connected path between accessible route branch and pedestrian crossing."

    return {
        "ok": physically_connected,
        "status": status,
        "route_continuous": physically_connected,
        "local_connectivity_ok": branch_to_crossing,
        "network_od_connected": net_od_ok,
        "clearance_ok": clearance_ok,
        "min_opening_width_m": min_opening_width_m,
        "entrance_supplied": entrance_supplied,
        "entrance_connected": entrance_connected,
        "branch_touches_net": branch_touches_net,
        "network_gap_m": gap_m,
        "component_counts": comp_counts,
        "reason": reason,
        "errors": [],
    }
