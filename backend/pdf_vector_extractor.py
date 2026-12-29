"""Supported Vector Engineering PDF Geometry Extractor (Plotline M14 / M14.1).

Extracts calibrated 2D engineering site geometry directly from vector PDF drawing paths,
text labels, scale bars, and geometric topology using PyMuPDF and Shapely.

Design invariants:
  - NEVER infers geometry from filenames, project IDs, revision names, or hardcoded demo coordinates.
  - NEVER fabricates fallback geometry or unmeasured physical widths (e.g. pedestrian line width stays None/unknown).
  - Clearly distinguishes:
      extracted_vector_geometry
      engineer_confirmed_geometry
      unsupported_manual_review
  - Colour is supporting evidence only — never the sole identification signal.
"""
from __future__ import annotations

import math
import re
from typing import Any

import pymupdf
from shapely.geometry import LineString, Polygon

SUPPORTED_ROLES = (
    "plot_boundary",
    "building_footprint",
    "driveway",
    "public_road_frontage",
    "public_pavement",
    "pedestrian_crossing",
    "accessible_route_branch",
    "pedestrian_route_main",
    "water_corridor",
    "electrical_corridor",
    "emergency_corridor",
    "parking_ramp",
)

SINGLETON_ROLES = frozenset({
    "plot_boundary",
    "driveway",
    "building_footprint",
    "public_road_frontage",
    "public_pavement",
    "pedestrian_route_main",
})

CRITICAL_ROLES = frozenset({"plot_boundary", "driveway"})

ROLE_LABEL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "driveway": ("driveway", "vehicular access", "vehicle entrance", "car entrance", "access ramp"),
    "building_footprint": ("proposed building", "building footprint", "apartment", "tower", "g+"),
    "public_road_frontage": ("public road", "road frontage", "carriageway", "street"),
    "pedestrian_crossing": ("pedestrian crossing", "zebra", "crosswalk", "crossing"),
    "accessible_route_branch": ("accessible", "wheelchair", "step-free", "ped. route"),
    "water_corridor": ("water", "dn300", "potable", "water main"),
    "electrical_corridor": ("electrical", "11kv", "hv cable", "power corridor", "elec"),
    "emergency_corridor": ("emergency", "fire tender", "fire access", "civil defence"),
    "public_pavement": ("pavement", "sidewalk", "footway"),
    "parking_ramp": ("parking ramp", "basement ramp"),
}

_BUILDING_KEYWORDS = ("proposed building", "building footprint", "apartment", "tower", "g+12", "basement")


def _extract_text_items(page: pymupdf.Page) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    td = page.get_text("dict")
    for block in td.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            txt = "".join(sp.get("text", "") for sp in line.get("spans", [])).strip()
            if not txt:
                continue
            bbox = [round(float(v), 2) for v in line.get("bbox", (0, 0, 0, 0))]
            cx = (bbox[0] + bbox[2]) / 2.0
            cy = (bbox[1] + bbox[3]) / 2.0
            items.append({"text": txt, "bbox": bbox, "cx": cx, "cy": cy})
    return items


def _extract_metadata(full_text: str) -> dict[str, Any]:
    m_drw = re.search(r"\bDrawing\s+([A-Z]+-\d+)\s+(?:revision|rev\.?)\s+([A-Z0-9-]+)\b", full_text, re.I)
    m_drw_id = re.search(r"\bDrawing\s*ID:\s*([A-Z]+-\d+)\b", full_text, re.I)
    m_rev_id = re.search(r"\bRevision:\s*([A-Z0-9-]+)\b", full_text, re.I)
    m_note = re.search(r"Revision\s+note:\s*([^\n]+)", full_text, re.I)
    m_scale = re.search(r"\bScale:\s*(1\s*:\s*\d+)\b", full_text, re.I)
    m_plot = re.search(r"\b(\d+(?:\.\d+)?)\s*m\s*[x×]\s*(\d+(?:\.\d+)?)\s*m\b", full_text, re.I)
    return {
        "drawing_id": (m_drw.group(1) if m_drw else (m_drw_id.group(1) if m_drw_id else None)),
        "revision_code": (m_drw.group(2) if m_drw else (m_rev_id.group(1) if m_rev_id else None)),
        "stated_description": m_note.group(1).strip() if m_note else None,
        "scale_text": m_scale.group(1).replace(" ", "") if m_scale else None,
        "plot_dimensions_m": (float(m_plot.group(1)), float(m_plot.group(2))) if m_plot else None,
    }


def _rgb_tuple(col: Any) -> list[float] | None:
    if isinstance(col, (tuple, list)) and len(col) >= 3:
        return [round(float(col[0]), 3), round(float(col[1]), 3), round(float(col[2]), 3)]
    return None


def _color_matches_hint(role: str, stroke: list[float] | None, fill: list[float] | None) -> bool:
    """Supporting hint ONLY — never used as the sole identification method."""
    cols = [c for c in (stroke, fill) if c]
    for r, g, b in cols:
        if role == "water_corridor" and b > r + 0.15 and b > g + 0.05:
            return True
        if role == "electrical_corridor" and r > 0.7 and g > 0.35 and b < 0.35:
            return True
        if role == "emergency_corridor" and r > 0.65 and g < 0.35 and b < 0.35:
            return True
        if role == "driveway" and r > 0.3 and b > 0.45 and g < min(r, b) - 0.05:
            return True
        if role in ("accessible_route_branch", "pedestrian_route_main") and g > r + 0.15 and b > r + 0.1:
            return True
    return False


def _is_non_geometry_box(
    bbox: list[float],
    fill: list[float] | None,
    page_w: float,
    page_h: float,
    text_items: list[dict[str, Any]],
) -> bool:
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    if w <= 1.0 and h <= 1.0:
        return True
    # Outer PDF sheet border
    if w > page_w * 0.90 and h > page_h * 0.90:
        return True
    # Top title/disclaimer banner strip
    if w > page_w * 0.80 and h < 50.0 and y0 < 55.0:
        return True
    inside_txt = " ".join(
        t["text"].lower() for t in text_items
        if x0 - 4 <= t["cx"] <= x1 + 4 and y0 - 4 <= t["cy"] <= y1 + 4
    )
    # Title block or legend frame
    if ("title block" in inside_txt or "legend" in inside_txt) and (w > 120 and h > 120):
        return True
    # Tiny legend swatches inside right-side title block
    if x0 > page_w * 0.72 and w < 30 and h < 18:
        return True
    # Light-filled diagram viewport/backdrop enclosing multiple distinct engineering layers.
    # NEVER discard an unfilled stroke-only boundary polygon (fill is None)!
    if fill is not None and min(fill) > 0.90 and w > page_w * 0.50 and h > page_h * 0.40:
        matched_cats = sum(1 for k in ("driveway", "water", "building", "emergency", "electrical", "accessible", "public road") if k in inside_txt)
        if matched_cats >= 3:
            return True
    return False


def _extract_vector_objects(page: pymupdf.Page, text_items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Convert raw PyMuPDF drawings into normalized vector objects."""
    pw, ph = float(page.rect.width), float(page.rect.height)
    raw_drawings = page.get_drawings() or []
    objects: list[dict[str, Any]] = []
    idx = 0

    for d in raw_drawings:
        rect = d.get("rect")
        if rect is None:
            continue
        bbox = [round(float(rect.x0), 2), round(float(rect.y0), 2), round(float(rect.x1), 2), round(float(rect.y1), 2)]
        stroke = _rgb_tuple(d.get("color"))
        fill = _rgb_tuple(d.get("fill"))
        if _is_non_geometry_box(bbox, fill, pw, ph, text_items):
            continue
        items = d.get("items") or []

        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        is_line = len(items) == 1 and items[0][0] == "l"
        is_rect = (len(items) == 1 and items[0][0] == "re") or (w > 2.0 and h > 2.0 and (fill is not None or stroke is not None))

        if is_line:
            p1, p2 = items[0][1], items[0][2]
            pdf_coords = [[round(float(p1.x), 2), round(float(p1.y), 2)], [round(float(p2.x), 2), round(float(p2.y), 2)]]
            geom_type = "LineString"
        elif is_rect:
            x0, y0, x1, y1 = bbox
            pdf_coords = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
            geom_type = "Polygon"
        else:
            pts: list[list[float]] = []
            for it in items:
                if it[0] == "l":
                    pts.append([round(float(it[1].x), 2), round(float(it[1].y), 2)])
                    pts.append([round(float(it[2].x), 2), round(float(it[2].y), 2)])
                elif it[0] == "re":
                    rr = it[1]
                    pts = [
                        [round(float(rr.x0), 2), round(float(rr.y0), 2)],
                        [round(float(rr.x1), 2), round(float(rr.y0), 2)],
                        [round(float(rr.x1), 2), round(float(rr.y1), 2)],
                        [round(float(rr.x0), 2), round(float(rr.y1), 2)],
                        [round(float(rr.x0), 2), round(float(rr.y0), 2)],
                    ]
            if len(pts) < 2:
                continue
            pdf_coords = pts
            geom_type = "Polygon" if (len(pts) >= 4 and pts[0] == pts[-1]) else "LineString"

        idx += 1
        x0, y0, x1, y1 = bbox
        # Separate strict interior containment (text center inside box) from edge/nearby labels.
        strict_contained: list[str] = []
        edge_contained: list[str] = []
        for t in text_items:
            if x0 + 1.0 <= t["cx"] <= x1 - 1.0 and y0 + 1.0 <= t["cy"] <= y1 - 1.0:
                # Ignore boilerplate disclaimer/footer text overlapping south-of-plot road boxes
                tl = t["text"].lower()
                if "fictional demonstration document" in tl or "not an official approval" in tl:
                    continue
                strict_contained.append(t["text"])
            elif x0 - 2.0 <= t["cx"] <= x1 + 2.0 and y0 - 2.0 <= t["cy"] <= y1 + 2.0:
                edge_contained.append(t["text"])

        nearby = [
            t["text"] for t in text_items
            if (x0 - 28.0 <= t["cx"] <= x1 + 28.0 and y0 - 22.0 <= t["cy"] <= y1 + 22.0)
            and t["text"] not in strict_contained
            and t["text"] not in edge_contained
        ]
        # Skip tiny dark zebra stripes inside crossing (outer crossing box carries geometry)
        if geom_type == "Polygon" and w < 6.0 and h > 30.0 and fill and max(fill) < 0.35 and not strict_contained:
            continue
        # Skip tiny north-arrow segments
        if x0 > pw * 0.65 and w < 20.0 and h < 35.0 and not strict_contained:
            continue

        objects.append({
            "object_id": f"VEC-{idx:03d}",
            "geom_type": geom_type,
            "pdf_bbox": bbox,
            "pdf_coords": pdf_coords,
            "width_pt": round(w, 2),
            "height_pt": round(h, 2),
            "area_pt2": round(w * h, 2) if geom_type == "Polygon" else 0.0,
            "stroke_rgb": stroke,
            "fill_rgb": fill,
            "contained_labels": strict_contained + edge_contained,
            "strict_labels": strict_contained,
            "nearby_labels": nearby[:6],
        })

    return objects, len(raw_drawings)


def _detect_scale_bar(objects: list[dict[str, Any]], text_items: list[dict[str, Any]]) -> tuple[float, str] | None:
    """Detect a horizontal vector scale bar paired with '0 ... <N> m' text."""
    for t in text_items:
        m = re.search(r"\b0\s+(\d+(?:\.\d+)?)\s*m\b", t["text"], re.I)
        if not m:
            continue
        ref_m = float(m.group(1))
        if ref_m <= 0:
            continue
        best: tuple[float, float] | None = None
        for obj in objects:
            if obj["geom_type"] != "LineString":
                continue
            w = obj["width_pt"]
            h = obj["height_pt"]
            if w < 20.0 or h > 3.0:
                continue
            bx0, by0, bx1, by1 = obj["pdf_bbox"]
            dy = abs(by0 - t["cy"])
            if dy <= 28.0 and (bx0 - 40.0 <= t["cx"] <= bx1 + 40.0):
                if best is None or dy < best[0]:
                    best = (dy, w)
        if best is not None:
            return best[1] / ref_m, f"scale_bar_{ref_m:g}m"
    return None


def _identify_plot_boundary_candidate(
    objects: list[dict[str, Any]],
    *,
    plot_dimensions_m: tuple[float, float] | None = None,
    pt_per_m: float | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Identify the primary site plot boundary polygon using containment, annotations, aspect ratio, and exclusions.

    NEVER selects a labelled building footprint, road frontage strip, or filled backdrop frame as plot_boundary.
    Returns (candidate_or_none, is_ambiguous).
    """
    polys = [o for o in objects if o["geom_type"] == "Polygon" and o["width_pt"] >= 90 and o["height_pt"] >= 70]
    if not polys:
        return None, False

    # 1. Explicit plot/site boundary label always wins if unique.
    explicit = [
        o for o in polys
        if "plot boundary" in " ".join(o["contained_labels"] + o["nearby_labels"]).lower()
        or "site boundary" in " ".join(o["contained_labels"] + o["nearby_labels"]).lower()
    ]
    if len(explicit) == 1:
        return explicit[0], False
    if len(explicit) > 1:
        explicit.sort(key=lambda o: o["area_pt2"], reverse=True)
        return explicit[0], True

    # 2. Multi-signal scoring for unlabelled plot boundaries.
    scored: list[tuple[float, dict[str, Any]]] = []
    for o in polys:
        x0, y0, x1, y1 = o["pdf_bbox"]
        w, h = o["width_pt"], o["height_pt"]
        strict_txt = " ".join(o.get("strict_labels") or o["contained_labels"]).lower()

        # Count distinct interior vector objects mostly contained inside this polygon.
        enclosed = 0
        for other in objects:
            if other["object_id"] == o["object_id"]:
                continue
            ox0, oy0, ox1, oy1 = other["pdf_bbox"]
            ocx, ocy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
            if x0 - 3.0 <= ocx <= x1 + 3.0 and y0 - 3.0 <= ocy <= y1 + 3.0:
                enclosed += 1

        # Exclude polygons that are single labelled buildings, roads, or corridors (not enclosing multiple site elements).
        if any(bk in strict_txt for bk in _BUILDING_KEYWORDS) and (o["fill_rgb"] is not None or enclosed < 2):
            continue
        if "public road" in strict_txt and enclosed < 3:
            continue
        if any(k in strict_txt for k in ("water dn", "11kv", "emergency", "crossing")) and (o["fill_rgb"] is not None or enclosed < 2):
            continue

        score = 0.0
        # Unfilled stroke boundary rectangle is strongly characteristic of a plot boundary.
        if o["fill_rgb"] is None:
            score += 20.0
        score += enclosed * 6.0

        # Agreement with annotated plot dimensions (e.g. "60 m x 45 m") when available.
        if plot_dimensions_m:
            mw, md = plot_dimensions_m
            if md > 0 and h > 0:
                ratio_txt = mw / md
                ratio_pdf = w / h
                rel_err = abs(ratio_pdf - ratio_txt) / ratio_txt
                if rel_err <= 0.10:
                    score += 25.0
                elif rel_err <= 0.20:
                    score += 10.0
            if pt_per_m and pt_per_m > 0:
                est_w = w / pt_per_m
                est_d = h / pt_per_m
                if abs(est_w - mw) <= max(2.0, mw * 0.08) and abs(est_d - md) <= max(2.0, md * 0.08):
                    score += 35.0

        # Slight preference for larger enclosing area as tiebreaker.
        score += min(o["area_pt2"] / 50000.0, 5.0)
        scored.append((score, o))

    if not scored:
        return None, False
    scored.sort(key=lambda t: t[0], reverse=True)
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 2.0:
        return scored[0][1], True
    return scored[0][1], False


def _pdf_to_eng(
    x_pt: float,
    y_pt: float,
    origin_pt: tuple[float, float],
    pt_per_m: float,
    rotation_deg: float = 0.0,
) -> tuple[float, float]:
    """Convert PDF points (Y-down) to engineering metres (origin SW corner, Y-up)."""
    dx = (x_pt - origin_pt[0]) / pt_per_m
    dy = (origin_pt[1] - y_pt) / pt_per_m
    if abs(rotation_deg) > 1e-6:
        rad = math.radians(-rotation_deg)
        rx = dx * math.cos(rad) - dy * math.sin(rad)
        ry = dx * math.sin(rad) + dy * math.cos(rad)
        dx, dy = rx, ry
    return round(dx, 3), round(dy, 3)


def _classify_object(obj: dict[str, Any], plot_obj_id: str | None, plot_bbox_m: list[float] | None, plot_ambiguous: bool = False) -> tuple[str | None, str, list[str]]:
    """Multi-signal classification: strict interior labels + containment + geometric position/topology (+ colour tiebreaker)."""
    if obj["object_id"] == plot_obj_id:
        return "plot_boundary", ("ambiguous" if plot_ambiguous else "high"), ["enclosing_boundary_polygon"]

    strict_l = " ".join(obj.get("strict_labels") or obj["contained_labels"]).lower()
    nearby_l = " ".join(obj["nearby_labels"]).lower()
    evidence: list[str] = []
    scores: dict[str, int] = {}

    # If a large non-frontage container polygon encloses 3+ distinct engineering labels (e.g. a diagram backdrop),
    # it must NOT be misclassified as a driveway/building/corridor element.
    distinct_contained_roles = [r for r in ROLE_LABEL_KEYWORDS if any(kw in strict_l for kw in ROLE_LABEL_KEYWORDS[r])]
    is_frontage_strip = bool(
        obj.get("eng_bbox")
        and plot_bbox_m
        and (obj["eng_bbox"][2] - obj["eng_bbox"][0]) >= (plot_bbox_m[2] - plot_bbox_m[0]) * 0.75
        and (obj["eng_bbox"][3] <= 0.5 or (-0.5 <= obj["eng_bbox"][1] <= 0.5 and (obj["eng_bbox"][3] - obj["eng_bbox"][1]) <= 5.5))
    )
    if len(distinct_contained_roles) >= 3 and obj["geom_type"] == "Polygon" and not is_frontage_strip:
        return None, "unassigned", ["multi_layer_container_frame"]

    for role, kws in ROLE_LABEL_KEYWORDS.items():
        if obj["geom_type"] == "LineString" and role != "pedestrian_route_main":
            continue
        if any(kw in strict_l for kw in kws):
            scores[role] = scores.get(role, 0) + 6
            evidence.append(f"contained_label:{role}")
        elif any(kw in nearby_l for kw in kws):
            scores[role] = scores.get(role, 0) + 2
            evidence.append(f"nearby_label:{role}")

    # Geometric topology & position signals in metres when calibrated
    if obj.get("eng_bbox") and plot_bbox_m:
        mx0, my0, mx1, my1 = obj["eng_bbox"]
        mw, mh = mx1 - mx0, my1 - my0
        pw, pd = plot_bbox_m[2] - plot_bbox_m[0], plot_bbox_m[3] - plot_bbox_m[1]
        if obj["geom_type"] == "Polygon":
            # Full-width road strip south of plot (y <= 0)
            if my1 <= 0.5 and mw >= pw * 0.75 and mh >= 4.0:
                scores["public_road_frontage"] = scores.get("public_road_frontage", 0) + 5
                evidence.append("geometry:south_road_strip")
            # Full-width pavement strip along south plot edge (y ~ 0..4m)
            elif -0.5 <= my0 <= 0.5 and 1.5 <= mh <= 5.5 and mw >= pw * 0.75:
                scores["public_pavement"] = scores.get("public_pavement", 0) + 5
                evidence.append("geometry:frontage_pavement_strip")
            # Crossing rectangle inside road zone south of plot (y < 0)
            elif my1 <= 0.5 and my0 < -4.0 and 2.5 <= mw <= 10.0 and 4.0 <= mh <= 14.0:
                scores["pedestrian_crossing"] = scores.get("pedestrian_crossing", 0) + 5
                evidence.append("geometry:road_crossing_box")
            # Narrow vertical accessible branch connecting frontage pavement to building
            elif 1.0 <= mw <= 3.5 and 4.0 <= mh <= 15.0 and my0 >= 0.0 and my0 <= 3.5 and "driveway" not in strict_l and "water" not in strict_l:
                scores["accessible_route_branch"] = scores.get("accessible_route_branch", 0) + 4
                evidence.append("geometry:accessible_branch_connector")
            # Large interior building rectangle
            elif my0 >= 4.0 and mw >= pw * 0.35 and mh >= pd * 0.30 and my1 <= pd + 0.5:
                scores["building_footprint"] = scores.get("building_footprint", 0) + 4
                evidence.append("geometry:interior_building_footprint")
        elif obj["geom_type"] == "LineString":
            # Main pedestrian route spanning pavement horizontally
            if abs(my1 - my0) <= 0.5 and mw >= pw * 0.75 and 0.2 <= (my0 + my1) / 2.0 <= 3.5:
                scores["pedestrian_route_main"] = scores.get("pedestrian_route_main", 0) + 5
                evidence.append("geometry:frontage_pedestrian_spine")

    # Supporting colour signal (NEVER standalone — only adds +1 to break ties / reinforce)
    if scores:
        for role in list(scores.keys()):
            if _color_matches_hint(role, obj["stroke_rgb"], obj["fill_rgb"]):
                scores[role] += 1
                evidence.append(f"color_support:{role}")

    if not scores:
        return None, "unassigned", ["no_label_or_topology_match"]

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_role, top_score = ranked[0]
    if len(ranked) > 1 and ranked[1][1] == top_score:
        return top_role, "ambiguous", evidence + [f"tie_with:{ranked[1][0]}"]
    if top_score >= 4:
        return top_role, "high", evidence
    if top_score >= 2:
        return top_role, "medium", evidence
    return top_role, "ambiguous", evidence


def extract_vector_pdf_geometry(
    pdf_bytes: bytes,
    *,
    page_number: int = 1,
    calibration_override: dict[str, Any] | None = None,
    role_overrides: dict[str, str] | None = None,
    coordinate_reference: str = "LOCAL_PLOT_METRES",
) -> dict[str, Any]:
    """Extract calibrated vector geometry and element mappings from a supported engineering PDF."""
    if not pdf_bytes or len(pdf_bytes) < 64:
        return {
            "status": "invalid_pdf",
            "input_mode": "unsupported_manual_review",
            "calibration_confirmed": False,
            "page_count": 0,
            "has_text": False,
            "extracted_pages_text": [],
            "text_blocks": [],
            "critical_ambiguities": [],
            "warnings": ["Uploaded file is empty or too small to be a valid PDF."],
            "errors": ["Invalid PDF payload."],
            "site_geometry": None,
            "vector_objects": [],
        }
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        return {
            "status": "invalid_pdf",
            "input_mode": "unsupported_manual_review",
            "calibration_confirmed": False,
            "page_count": 0,
            "has_text": False,
            "extracted_pages_text": [],
            "text_blocks": [],
            "critical_ambiguities": [],
            "warnings": ["Could not parse PDF stream."],
            "errors": [f"Malformed PDF: {type(exc).__name__}"],
            "site_geometry": None,
            "vector_objects": [],
        }

    try:
        actual_page_count = doc.page_count
        if actual_page_count < 1 or page_number < 1 or page_number > actual_page_count:
            return {
                "status": "invalid_pdf",
                "input_mode": "unsupported_manual_review",
                "calibration_confirmed": False,
                "page_count": actual_page_count,
                "has_text": False,
                "extracted_pages_text": [],
                "text_blocks": [],
                "critical_ambiguities": [],
                "warnings": [],
                "errors": [f"Requested page {page_number} out of range (1..{actual_page_count})."],
                "site_geometry": None,
                "vector_objects": [],
            }
        extracted_pages_text = [(doc[i].get_text("text") or "").strip() for i in range(actual_page_count)]
        has_text = any(bool(t) for t in extracted_pages_text)
        page = doc[page_number - 1]
        pw, ph = float(page.rect.width), float(page.rect.height)
        text_items = _extract_text_items(page)
        full_text = extracted_pages_text[page_number - 1]
        meta = _extract_metadata(full_text)
        image_count = len(page.get_images() or [])
        objects, raw_drawing_count = _extract_vector_objects(page, text_items)
    finally:
        doc.close()

    if len(objects) < 3:
        msg = (
            "PDF appears to be raster-only/scanned or contains insufficient vector geometry for extraction. "
            "No synthetic fallback geometry was generated."
        )
        return {
            "status": "unsupported_raster_or_empty",
            "input_mode": "unsupported_manual_review",
            "calibration_confirmed": False,
            "metadata": meta,
            "page_number": page_number,
            "page_count": actual_page_count,
            "has_text": has_text,
            "extracted_pages_text": extracted_pages_text,
            "text_blocks": [{"text": t["text"], "bbox": t["bbox"]} for t in text_items[:120]],
            "page_size_pt": [round(pw, 2), round(ph, 2)],
            "raw_drawing_count": raw_drawing_count,
            "image_count": image_count,
            "critical_ambiguities": [],
            "warnings": [msg],
            "errors": [msg],
            "site_geometry": None,
            "vector_objects": objects,
        }

    warnings: list[str] = []

    # First detect explicit scale bar if present (helps plot boundary scoring too)
    sb_detected = _detect_scale_bar(objects, text_items)
    sb_pt_per_m = sb_detected[0] if sb_detected is not None else None

    cal_ovr = calibration_override or {}
    pre_pt_per_m = sb_pt_per_m
    if cal_ovr.get("pt_per_m") and float(cal_ovr["pt_per_m"]) > 0:
        pre_pt_per_m = float(cal_ovr["pt_per_m"])

    plot_obj, plot_ambiguous = _identify_plot_boundary_candidate(
        objects,
        plot_dimensions_m=meta.get("plot_dimensions_m"),
        pt_per_m=pre_pt_per_m,
    )

    # Calibration hierarchy (never silently invent scale!)
    pt_per_m: float | None = None
    calibration_method = "uncalibrated"
    calibration_confirmed = False
    rotation_deg = 0.0
    origin_pt: tuple[float, float] | None = None
    used_manual_calibration = False

    if cal_ovr.get("point_a_pt") and cal_ovr.get("point_b_pt") and cal_ovr.get("known_distance_m"):
        pa, pb = cal_ovr["point_a_pt"], cal_ovr["point_b_pt"]
        dist_pt = math.hypot(float(pb[0]) - float(pa[0]), float(pb[1]) - float(pa[1]))
        known_m = float(cal_ovr["known_distance_m"])
        if dist_pt > 1.0 and known_m > 0:
            pt_per_m = dist_pt / known_m
            calibration_method = "engineer_two_point_reference"
            calibration_confirmed = True
            used_manual_calibration = True
            rotation_deg = float(cal_ovr.get("rotation_deg") or 0.0)
            if cal_ovr.get("origin_pt"):
                origin_pt = (float(cal_ovr["origin_pt"][0]), float(cal_ovr["origin_pt"][1]))
    elif cal_ovr.get("pt_per_m") and float(cal_ovr["pt_per_m"]) > 0:
        pt_per_m = float(cal_ovr["pt_per_m"])
        calibration_method = "engineer_confirmed_scale"
        calibration_confirmed = True
        used_manual_calibration = True
        rotation_deg = float(cal_ovr.get("rotation_deg") or 0.0)
        if cal_ovr.get("origin_pt"):
            origin_pt = (float(cal_ovr["origin_pt"][0]), float(cal_ovr["origin_pt"][1]))
    elif cal_ovr.get("plot_width_m") and plot_obj is not None and float(cal_ovr["plot_width_m"]) > 0:
        pt_per_m = plot_obj["width_pt"] / float(cal_ovr["plot_width_m"])
        calibration_method = "engineer_confirmed_plot_width"
        calibration_confirmed = True
        used_manual_calibration = True
    elif sb_detected is not None:
        pt_per_m, sb_lbl = sb_detected
        calibration_method = f"detected_{sb_lbl}"
        calibration_confirmed = True
    elif meta.get("plot_dimensions_m") and plot_obj is not None:
        mw_txt, md_txt = meta["plot_dimensions_m"]
        ratio_txt = mw_txt / md_txt if md_txt > 0 else 0
        ratio_pdf = plot_obj["width_pt"] / plot_obj["height_pt"] if plot_obj["height_pt"] > 0 else 0
        if ratio_txt > 0 and abs(ratio_pdf - ratio_txt) / ratio_txt <= 0.12:
            pt_per_m = plot_obj["width_pt"] / mw_txt
            calibration_method = "detected_plot_dimensions"
            calibration_confirmed = True
        else:
            warnings.append("Detected plot boundary aspect ratio disagrees with annotated plot dimensions; manual scale confirmation required.")

    if not calibration_confirmed or pt_per_m is None or pt_per_m <= 0:
        warnings.append("Spatial scale could not be verified automatically. Confirm scale or provide a two-point reference length before using measurements.")
        return {
            "status": "calibration_required",
            "input_mode": "unsupported_manual_review",
            "calibration_confirmed": False,
            "metadata": meta,
            "page_number": page_number,
            "page_count": actual_page_count,
            "has_text": has_text,
            "extracted_pages_text": extracted_pages_text,
            "text_blocks": [{"text": t["text"], "bbox": t["bbox"]} for t in text_items[:120]],
            "page_size_pt": [round(pw, 2), round(ph, 2)],
            "raw_drawing_count": raw_drawing_count,
            "image_count": image_count,
            "calibration": {
                "units": "metres",
                "coordinate_reference": coordinate_reference,
                "pt_per_m": None,
                "origin_pt": None,
                "calibration_method": calibration_method,
                "calibration_confirmed": False,
                "rotation_deg": rotation_deg,
                "page_number": page_number,
                "page_size_pt": [round(pw, 2), round(ph, 2)],
            },
            "critical_ambiguities": ["plot_boundary"] if plot_ambiguous else [],
            "warnings": warnings,
            "errors": [],
            "site_geometry": None,
            "vector_objects": objects,
            "ambiguous_objects": [o["object_id"] for o in objects],
        }

    # Check if engineer explicitly overrode plot_boundary
    ovr_map = role_overrides or {}
    for oid, r_name in ovr_map.items():
        if r_name == "plot_boundary":
            matched = next((o for o in objects if o["object_id"] == oid), None)
            if matched is not None:
                plot_obj = matched
                plot_ambiguous = False

    # Anchor engineering origin (0, 0) to SW corner of plot_boundary (PDF bottom-left: x0, y1)
    if origin_pt is None:
        if plot_obj is not None:
            origin_pt = (plot_obj["pdf_bbox"][0], plot_obj["pdf_bbox"][3])
        else:
            min_x = min(o["pdf_bbox"][0] for o in objects)
            max_y = max(o["pdf_bbox"][3] for o in objects)
            origin_pt = (min_x, max_y)
            warnings.append("Plot boundary not unambiguously detected; origin anchored to drawing extents SW corner.")

    # Transform all vector objects into calibrated engineering metres
    for obj in objects:
        eng_pts = [list(_pdf_to_eng(p[0], p[1], origin_pt, pt_per_m, rotation_deg)) for p in obj["pdf_coords"]]
        xs = [p[0] for p in eng_pts]
        ys = [p[1] for p in eng_pts]
        obj["eng_coords"] = eng_pts
        obj["eng_bbox"] = [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)]

    plot_bbox_m = plot_obj["eng_bbox"] if plot_obj is not None else None
    used_role_overrides = bool(ovr_map)
    ambiguous_objects: list[str] = []
    critical_ambiguities: list[str] = []

    for obj in objects:
        oid = obj["object_id"]
        if oid in ovr_map:
            role = ovr_map[oid]
            if role in SUPPORTED_ROLES:
                obj["assigned_role"] = role
                obj["confidence"] = "engineer_confirmed"
                obj["classification_evidence"] = ["engineer_role_override"]
                continue
            elif role == "" or role == "unassigned":
                obj["assigned_role"] = None
                obj["confidence"] = "unassigned"
                obj["classification_evidence"] = ["engineer_removed_mapping"]
                continue
        role, conf, ev = _classify_object(obj, plot_obj["object_id"] if plot_obj else None, plot_bbox_m, plot_ambiguous=plot_ambiguous)
        obj["assigned_role"] = role
        obj["confidence"] = conf
        obj["classification_evidence"] = ev
        if conf == "ambiguous":
            ambiguous_objects.append(oid)
            if role in CRITICAL_ROLES:
                critical_ambiguities.append(role)

    # Assemble calibrated site_geometry (pick highest-confidence/largest object per role)
    role_best: dict[str, dict[str, Any]] = {}
    conf_rank = {"engineer_confirmed": 4, "high": 3, "medium": 2, "ambiguous": 1, "unassigned": 0}
    for obj in objects:
        role = obj.get("assigned_role")
        if not role or role not in SUPPORTED_ROLES:
            continue
        cur = role_best.get(role)
        if cur is None or (conf_rank.get(obj["confidence"], 0), obj["area_pt2"]) > (conf_rank.get(cur["confidence"], 0), cur["area_pt2"]):
            role_best[role] = obj

    input_mode = "engineer_confirmed_geometry" if (used_manual_calibration or used_role_overrides) else "extracted_vector_geometry"
    calibration_info = {
        "units": "metres",
        "coordinate_reference": coordinate_reference,
        "pt_per_m": round(pt_per_m, 4),
        "origin_pt": [round(origin_pt[0], 2), round(origin_pt[1], 2)],
        "rotation_deg": rotation_deg,
        "calibration_method": calibration_method,
        "calibration_confirmed": True,
        "page_number": page_number,
        "page_count": actual_page_count,
        "page_size_pt": [round(pw, 2), round(ph, 2)],
        "transform": f"x_m=(x_pt-{origin_pt[0]:.2f})/{pt_per_m:.4f}, y_m=({origin_pt[1]:.2f}-y_pt)/{pt_per_m:.4f}",
    }

    site_geom: dict[str, Any] = {
        "coordinate_reference": coordinate_reference,
        "units": "metres",
        "synthetic": False,
        "input_mode": input_mode,
        "calibration": calibration_info,
    }

    for role, obj in role_best.items():
        if obj["confidence"] == "ambiguous" and role != "plot_boundary":
            warnings.append(f"Element '{role}' ({obj['object_id']}) is ambiguous; please confirm its mapping.")
        ex0, ey0, ex1, ey1 = obj["eng_bbox"]
        ew, eh = round(ex1 - ex0, 3), round(ey1 - ey0, 3)
        if obj["geom_type"] == "LineString":
            line_entry: dict[str, Any] = {
                "type": "LineString",
                "coordinates": obj["eng_coords"],
                "length_m": round(LineString(obj["eng_coords"]).length, 3),
                "source_object_id": obj["object_id"],
                "extraction_confidence": obj["confidence"],
                # NEVER fabricate an unmeasured physical width from a 1D line!
                "width_m": None,
                "width_evidence_source": "unknown",
            }
            site_geom[role] = line_entry
        else:
            poly_coords = obj["eng_coords"]
            if poly_coords[0] != poly_coords[-1]:
                poly_coords = poly_coords + [poly_coords[0]]
            poly_entry: dict[str, Any] = {
                "type": "Polygon",
                "coordinates": [poly_coords],
                "bbox": [ex0, ey0, ex1, ey1],
                "area_sqm": round(Polygon(poly_coords).area, 2),
                "source_object_id": obj["object_id"],
                "extraction_confidence": obj["confidence"],
                "evidence_source": "geometrically_measured",
            }
            if role == "driveway":
                poly_entry["center_x_m"] = round((ex0 + ex1) / 2.0, 3)
                poly_entry["width_m"] = ew
                poly_entry["width_evidence_source"] = "geometrically_measured"
            elif role == "accessible_route_branch":
                poly_entry["width_m"] = min(ew, eh)
                poly_entry["length_m"] = max(ew, eh)
                poly_entry["width_evidence_source"] = "geometrically_measured"
            elif role == "emergency_corridor":
                poly_entry["min_clear_width_m"] = min(ew, eh)
                poly_entry["width_evidence_source"] = "geometrically_measured"
            site_geom[role] = poly_entry

    # Derived entrance point is explicitly labelled as derived — NEVER silently treated as documented evidence.
    if "accessible_route_branch" in site_geom and "pedestrian_entrance" not in site_geom:
        bx0, by0, bx1, by1 = site_geom["accessible_route_branch"]["bbox"]
        site_geom["pedestrian_entrance"] = {
            "type": "Point",
            "coordinates": [round((bx0 + bx1) / 2.0, 3), round(by1, 3)],
            "derived_from": "accessible_route_branch",
            "evidence_source": "derived_from_accessible_route_branch",
            "documented": False,
        }

    plot_boundary_conf = role_best["plot_boundary"]["confidence"] if "plot_boundary" in role_best else "missing"
    if "plot_boundary" not in site_geom:
        warnings.append("No plot_boundary polygon confirmed. Assign a plot_boundary element before committing revision.")
    if "plot_boundary" in critical_ambiguities:
        warnings.append("Plot boundary mapping is ambiguous; explicit engineer role assignment is required before activation.")
    if "driveway" in critical_ambiguities:
        warnings.append("Driveway mapping is ambiguous; explicit engineer role assignment is required before activation.")

    status = "extracted" if (site_geom.get("plot_boundary") and not ambiguous_objects and not critical_ambiguities) else "extracted_with_warnings"
    return {
        "status": status,
        "input_mode": input_mode,
        "calibration_confirmed": True,
        "calibration": calibration_info,
        "metadata": meta,
        "page_number": page_number,
        "page_count": actual_page_count,
        "has_text": has_text,
        "extracted_pages_text": extracted_pages_text,
        "text_blocks": [{"text": t["text"], "bbox": t["bbox"]} for t in text_items[:120]],
        "page_size_pt": [round(pw, 2), round(ph, 2)],
        "raw_drawing_count": raw_drawing_count,
        "image_count": image_count,
        "extracted_roles": sorted(role_best.keys()),
        "plot_boundary_confidence": plot_boundary_conf,
        "critical_ambiguities": sorted(set(critical_ambiguities)),
        "ambiguous_objects": ambiguous_objects,
        "warnings": warnings,
        "errors": [],
        "vector_objects": objects,
        "site_geometry": site_geom,
    }
