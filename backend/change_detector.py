"""Invisible Change Detection Engine.

Combines:
  - PyMuPDF text & drawing identifier extraction
  - OpenCV (cv2) alignment check (phase correlation) & pixel diff
  - Shapely element-to-element geometric comparison
  - Declared vs. undeclared modification classification

Color codes:
  - red: removed geometry
  - green: added geometry
  - orange: potential community or infrastructure impact
  - purple: undeclared modification
"""
from __future__ import annotations

import re
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore[assignment]
import numpy as np
import pymupdf
from PIL import Image

from .evidence_geometry import validate_calibration, validate_layer_geometry

DRIVEWAY_KEYWORDS = ("driveway", "entrance", "access", "ramp", "kerb", "frontage", "ingress", "egress", "parking")
PEDESTRIAN_KEYWORDS = ("pedestrian", "accessible", "wheelchair", "pavement", "crossing", "sidewalk", "ramp")
UTILITY_KEYWORDS = ("water", "dewa", "electrical", "11kv", "pipe", "utility", "corridor", "drainage")
EMERGENCY_KEYWORDS = ("emergency", "fire", "hydrant", "civil defence", "rescue")

DECLARED_SCOPE_PATTERNS = {
    "driveway": re.compile(r"\b(driveway|vehicle\s+entrance|access\s+reloc|parking\s+ramp|ingress|egress|entrance\s+location)\b", re.I),
    "parking_ramp": re.compile(r"\b(parking\s+ramp|driveway|vehicle\s+entrance|entrance\s+location|ingress|egress|ramp)\b", re.I),
    "accessible_route": re.compile(r"\b(accessible|wheelchair|pedestrian\s+route|crossing|pavement|sidewalk)\b", re.I),
    "water_corridor": re.compile(r"\b(water|dn300|potable|utility\s+corridor)\b", re.I),
    "electrical_corridor": re.compile(r"\b(electrical|11kv|substation|feeder)\b", re.I),
    "emergency_corridor": re.compile(r"\b(emergency|fire\s+tender|fire\s+access)\b", re.I),
    "building_footprint": re.compile(r"\b(footprint|tower\s+shift|setback|envelope)\b", re.I),
}


def is_change_declared(stated_revision_note: str, element_type: str) -> bool:
    """Return True if the stated revision description explicitly covers this element type."""
    note = (stated_revision_note or "").strip()
    if not note:
        return False
    pattern = DECLARED_SCOPE_PATTERNS.get(element_type)
    if not pattern:
        return bool(re.search(re.escape(element_type.replace("_", " ")), note, re.I))
    return bool(pattern.search(note))


def extract_drawing_info(text: str) -> dict[str, str | None]:
    m = re.search(r"\bDrawing\s+([A-Z]+-\d+)\s+(?:revision|rev\.?)\s+([A-Z0-9-]+)\b", text, re.I)
    return {
        "drawing_id": m.group(1).upper() if m else None,
        "revision_code": m.group(2).upper() if m else None,
    }


def compare_site_geometries(
    project_id: str,
    from_rev_id: str,
    to_rev_id: str,
    from_geom: dict[str, Any],
    to_geom: dict[str, Any],
    stated_revision_note: str,
) -> dict[str, Any]:
    """Deterministically compare two structured 2D site geometries using Shapely & layer schema checks."""
    if not from_rev_id or not to_rev_id or not isinstance(from_geom, dict) or not from_geom or not isinstance(to_geom, dict) or not to_geom:
        missing_parts = []
        if not from_rev_id:
            missing_parts.append("baseline_revision")
        if not to_rev_id:
            missing_parts.append("target_revision")
        if not from_geom:
            missing_parts.append("baseline_geometry")
        if not to_geom:
            missing_parts.append("target_geometry")
        return {
            "from_revision_id": from_rev_id,
            "to_revision_id": to_rev_id,
            "stated_revision_note": stated_revision_note,
            "comparison_status": "setup_required",
            "total_changes": None,
            "declared_count": None,
            "undeclared_count": None,
            "has_undeclared_changes": None,
            "changes": [],
            "geometry_errors": [],
            "missing_prerequisites": missing_parts,
            "reason": f"Cannot compare revisions: missing {', '.join(missing_parts)}.",
        }

    cal_a = validate_calibration(from_geom)
    cal_b = validate_calibration(to_geom)
    if not cal_a["valid"] or not cal_b["valid"]:
        return {
            "from_revision_id": from_rev_id,
            "to_revision_id": to_rev_id,
            "stated_revision_note": stated_revision_note,
            "comparison_status": "incompatible_calibration",
            "total_changes": None,
            "declared_count": None,
            "undeclared_count": None,
            "has_undeclared_changes": None,
            "changes": [],
            "geometry_errors": [r for r in (cal_a.get("reason") if not cal_a["valid"] else None, cal_b.get("reason") if not cal_b["valid"] else None) if r],
            "missing_prerequisites": [],
            "reason": "Missing calibration metadata (units or coordinate_reference) on baseline or target revision.",
        }
    if cal_a["units"].lower() != cal_b["units"].lower() or cal_a["coordinate_reference"].lower() != cal_b["coordinate_reference"].lower():
        return {
            "from_revision_id": from_rev_id,
            "to_revision_id": to_rev_id,
            "stated_revision_note": stated_revision_note,
            "comparison_status": "incompatible_calibration",
            "total_changes": None,
            "declared_count": None,
            "undeclared_count": None,
            "has_undeclared_changes": None,
            "changes": [],
            "geometry_errors": [f"Unit/CRS mismatch: {cal_a['units']}/{cal_a['coordinate_reference']} vs {cal_b['units']}/{cal_b['coordinate_reference']}"],
            "missing_prerequisites": [],
            "reason": "Baseline and target revisions use incompatible measurement units or coordinate references.",
        }

    changes: list[dict[str, Any]] = []
    geometry_errors: list[dict[str, Any]] = []
    comparable_keys = [
        ("driveway", "EL-DRIVEWAY", "Main Vehicle Driveway", "roads"),
        ("parking_ramp", "EL-RAMP", "Basement Parking Ramp", "parking"),
        ("building_footprint", "EL-BUILDING", "Building Footprint", "architecture"),
        ("accessible_route_branch", "EL-ACC-BRANCH", "Accessible Pedestrian Branch", "accessibility"),
        ("pedestrian_crossing", "EL-CROSSING", "Mid-Block Pedestrian Crossing", "roads"),
        ("water_corridor", "EL-WATER", "Water Corridor (DN300)", "utilities_water"),
        ("electrical_corridor", "EL-ELEC", "11kV Electrical Corridor", "utilities_electrical"),
        ("emergency_corridor", "EL-EMERGENCY", "Emergency Access Corridor", "emergency_access"),
    ]

    for key, el_id, el_name, discipline in comparable_keys:
        g1_raw = from_geom.get(key)
        g2_raw = to_geom.get(key)
        if g1_raw is None and g2_raw is None:
            continue

        if g1_raw is None and g2_raw is not None:
            declared = is_change_declared(stated_revision_note, key)
            changes.append({
                "id": f"CHG-{uuid.uuid4().hex[:8]}",
                "project_id": project_id,
                "from_revision_id": from_rev_id,
                "to_revision_id": to_rev_id,
                "element_id": el_id,
                "element_type": key,
                "element_name": el_name,
                "discipline": discipline,
                "change_type": "added",
                "declared": declared,
                "declaration_status": "declared" if declared else ("unable_to_establish" if not (stated_revision_note or "").strip() else "undeclared"),
                "stated_revision_note": stated_revision_note,
                "previous_value": {},
                "current_value": {"bbox": g2_raw.get("bbox"), "center_x_m": g2_raw.get("center_x_m"), "width_m": g2_raw.get("width_m")} if isinstance(g2_raw, dict) else {},
                "delta_m": None,
                "affected_geometry": g2_raw,
                "color_code": "green" if declared else "purple",
                "explanation": f"{el_name} was added in {to_rev_id}." + ("" if declared else " Not disclosed in stated revision note."),
                "detection_method": "geometry_comparison",
            })
            continue

        if g1_raw is not None and g2_raw is None:
            declared = is_change_declared(stated_revision_note, key)
            changes.append({
                "id": f"CHG-{uuid.uuid4().hex[:8]}",
                "project_id": project_id,
                "from_revision_id": from_rev_id,
                "to_revision_id": to_rev_id,
                "element_id": el_id,
                "element_type": key,
                "element_name": el_name,
                "discipline": discipline,
                "change_type": "removed",
                "declared": declared,
                "declaration_status": "declared" if declared else ("unable_to_establish" if not (stated_revision_note or "").strip() else "undeclared"),
                "stated_revision_note": stated_revision_note,
                "previous_value": {"bbox": g1_raw.get("bbox"), "center_x_m": g1_raw.get("center_x_m"), "width_m": g1_raw.get("width_m")} if isinstance(g1_raw, dict) else {},
                "current_value": {},
                "delta_m": None,
                "affected_geometry": g1_raw,
                "color_code": "red",
                "explanation": f"{el_name} was removed in {to_rev_id}." + ("" if declared else " Not disclosed in stated revision note."),
                "detection_method": "geometry_comparison",
            })
            continue

        v1 = validate_layer_geometry(key, g1_raw)
        v2 = validate_layer_geometry(key, g2_raw)
        if not v1["valid"] or not v2["valid"]:
            geometry_errors.append({
                "layer": key,
                "from_error": v1["error"],
                "to_error": v2["error"],
                "expected_geometry_types": v1["expected_geometry_types"],
            })
            continue

        s1 = v1["shape"]
        s2 = v2["shape"]
        sym_diff = s1.symmetric_difference(s2).area
        if sym_diff < 0.05:
            continue

        c1 = s1.centroid
        c2 = s2.centroid
        shift_m = round(c1.distance(c2), 2)
        w1 = g1_raw.get("width_m")
        w2 = g2_raw.get("width_m")
        width_changed = w1 is not None and w2 is not None and abs(w1 - w2) >= 0.05

        if shift_m >= 0.2:
            change_type = "relocated"
        elif width_changed:
            change_type = "resized"
        else:
            change_type = "resized"

        declared = is_change_declared(stated_revision_note, key)
        color_code = "purple" if not declared else "orange"
        direction = ""
        if abs(c2.x - c1.x) >= 0.2:
            direction = f"{abs(c2.x - c1.x):.1f} m {'east' if c2.x > c1.x else 'west'}"
        elif shift_m >= 0.2:
            direction = f"{shift_m:.1f} m"

        expl_parts = [f"{el_name} {change_type}"]
        if direction:
            expl_parts.append(f"by {direction} (centre x: {c1.x:.1f} m → {c2.x:.1f} m)")
        if width_changed:
            expl_parts.append(f"width {w1:.1f} m → {w2:.1f} m")
        explanation = " ".join(expl_parts) + "."
        if not declared:
            explanation += f" UNDECLARED: stated revision note ('{stated_revision_note}') does not disclose this modification."

        changes.append({
            "id": f"CHG-{uuid.uuid4().hex[:8]}",
            "project_id": project_id,
            "from_revision_id": from_rev_id,
            "to_revision_id": to_rev_id,
            "element_id": el_id,
            "element_type": key,
            "element_name": el_name,
            "discipline": discipline,
            "change_type": change_type,
            "declared": declared,
            "declaration_status": "declared" if declared else ("unable_to_establish" if not (stated_revision_note or "").strip() else "undeclared"),
            "stated_revision_note": stated_revision_note,
            "previous_value": {"center_x_m": round(c1.x, 2), "center_y_m": round(c1.y, 2), "width_m": w1, "bbox": g1_raw.get("bbox"), "area_sqm": round(s1.area, 2)},
            "current_value": {"center_x_m": round(c2.x, 2), "center_y_m": round(c2.y, 2), "width_m": w2, "bbox": g2_raw.get("bbox"), "area_sqm": round(s2.area, 2)},
            "delta_m": shift_m,
            "affected_geometry": g2_raw,
            "color_code": color_code,
            "explanation": explanation,
            "detection_method": "geometry_comparison",
        })

    undeclared = [c for c in changes if not c["declared"]]
    declared_list = [c for c in changes if c["declared"]]
    if geometry_errors and not changes:
        comp_status = "invalid_geometry"
    elif from_rev_id == to_rev_id:
        comp_status = "baseline_self_comparison"
    elif not changes:
        comp_status = "identical_committed_revisions"
    else:
        comp_status = "changes_detected"
    return {
        "from_revision_id": from_rev_id,
        "to_revision_id": to_rev_id,
        "stated_revision_note": stated_revision_note,
        "comparison_status": comp_status,
        "total_changes": len(changes),
        "declared_count": len(declared_list),
        "undeclared_count": len(undeclared),
        "has_undeclared_changes": len(undeclared) > 0,
        "geometry_errors": geometry_errors,
        "changes": changes,
    }


def render_pdf_change_overlay(old_pdf_path: Path, new_pdf_path: Path, page_number: int = 1, revised_page: int | None = None, hide_text: bool = False) -> tuple[bytes, dict[str, Any]]:
    """Render color-coded visual diff PNG using PyMuPDF + OpenCV alignment check.

    Colors:
      - Red: removed content (present in baseline, absent in revised)
      - Green: added content (absent in baseline, present in revised)
      - Purple: high-displacement / potentially undeclared changed region
    Returns (png_bytes, alignment_metadata).
    """
    with pymupdf.open(old_pdf_path) as old_doc, pymupdf.open(new_pdf_path) as new_doc:
        revised_page = page_number if revised_page is None else revised_page
        if not (1 <= page_number <= len(old_doc) and 1 <= revised_page <= len(new_doc)):
            raise ValueError("Selected page is not present in both PDFs.")
        p_old, p_new = old_doc[page_number - 1], new_doc[revised_page - 1]
        if abs(p_old.rect.width - p_new.rect.width) > 2 or abs(p_old.rect.height - p_new.rect.height) > 2:
            raise ValueError("Page dimensions differ — alignment unreliable; inspect sheets side by side.")

        scale = min(1.6, 1200 / max(p_old.rect.width, p_old.rect.height, 1))
        pix_old = p_old.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
        pix_new = p_new.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
        arr_old = np.frombuffer(pix_old.samples, dtype=np.uint8).reshape(pix_old.height, pix_old.width)
        arr_new = np.frombuffer(pix_new.samples, dtype=np.uint8).reshape(pix_new.height, pix_new.width)

        text_masks = []
        for page, pixels in ((p_old,arr_old),(p_new,arr_new)):
            mask = np.zeros_like(pixels)
            for word in page.get_text("words"):
                box = pymupdf.Rect(word[:4]) * page.rotation_matrix * pymupdf.Matrix(scale, scale)
                x0 = max(0, int(box.x0) - 1)
                y0 = max(0, int(box.y0) - 1)
                x1 = min(pixels.shape[1], int(box.x1) + 2)
                y1 = min(pixels.shape[0], int(box.y1) + 2)
                mask[y0:y1, x0:x1] = 255
            text_masks.append(mask)
    if arr_old.shape != arr_new.shape:
        raise ValueError("Raster dimensions differ. Inspect the source pages side by side.")
    dx, dy, response = 0.0, 0.0, 1.0
    alignment_ok = True
    corrected = False
    if cv2 is not None:
        (dx, dy), response = cv2.phaseCorrelate(np.float32(255-arr_old),np.float32(255-arr_new))
        alignment_ok = abs(dx)<8 and abs(dy)<8 and response>0.15
        if response>0.5 and 1 <= max(abs(dx),abs(dy)) <= 40:
            transform=np.float32([[1,0,-round(dx)],[0,1,-round(dy)]])
            candidate=cv2.warpAffine(arr_new,transform,(arr_old.shape[1],arr_old.shape[0]),borderValue=255)
            if cv2.norm(candidate,arr_old,cv2.NORM_L1)<0.65*cv2.norm(arr_new,arr_old,cv2.NORM_L1):
                arr_new=candidate
                text_masks[1]=cv2.warpAffine(text_masks[1],transform,(arr_old.shape[1],arr_old.shape[0]))
                corrected=True
                alignment_ok=True

    # Compute pixel masks (darker ink = lower grayscale value)
    removed_mask = (arr_old < 210) & (arr_new > 230)
    added_mask = (arr_new < 210) & (arr_old > 230)

    # Build RGB composite over muted background of revised sheet
    if hide_text:
        keep = (text_masks[0] | text_masks[1]) == 0
        removed_mask &= keep
        added_mask &= keep
    base = np.stack([arr_new, arr_new, arr_new], axis=-1).astype(np.float32)
    base = np.clip(base * 0.88 + 30.0, 0, 255).astype(np.uint8)
    base[removed_mask] = [214, 48, 49]   # Red — removed geometry
    base[added_mask] = [16, 145, 98]     # Green — added geometry

    # Highlight connected changed regions larger than threshold with subtle purple bounding boxes
    diff_union = (removed_mask | added_mask).astype(np.uint8) * 255
    changed_regions = 0
    if cv2 is not None:
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        dilated = cv2.dilate(diff_union, kernel, iterations=1)
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h > 900:
                changed_regions += 1
                cv2.rectangle(base, (x, y), (x + w, y + h), (124, 58, 237), 2)

    img = Image.fromarray(base, mode="RGB")
    buf = BytesIO()
    img.save(buf, format="PNG")

    meta = {
        "alignment_status": "translation_adjusted_check_originals" if corrected else "aligned" if alignment_ok else "manual_review_required",
        "shift_dx_px": round(float(dx), 2),
        "shift_dy_px": round(float(dy), 2),
        "correlation_response": round(float(response), 3),
        "changed_pixel_count": int(diff_union.sum() // 255),
        "changed_regions_boxed": changed_regions,
        "warning": None if alignment_ok else "Alignment shift or low correlation detected. Do not rely on pixel measurements without manual inspection.",
    }
    return buf.getvalue(), meta
