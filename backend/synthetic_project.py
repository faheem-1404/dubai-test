"""Synthetic engineering project generator for Al Safa Residences (PLT-DXB-ASR-001).

All coordinates are synthetic local plot metres:
  - Origin (0, 0): south-west plot corner
  - +X: East (road frontage 0..60m)
  - +Y: North (plot depth 0..45m)

Generates 28 actual vector PDF documents across revisions REV-06 (baseline),
REV-07 (undeclared driveway relocation), REV-08 (corrected alternative),
and REV-08B (regression variant).

Every simulated authority/NOC/correspondence PDF visibly states:
  "FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL."
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf

_PDF_RENDER_CACHE: dict[str, tuple[bytes, list[str]]] = {}

PROJECT_ID = "PLT-DXB-ASR-001"
PROJECT_NAME = "Al Safa Residences"
FICTIONAL_BANNER = "FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL."
COORDINATE_NOTE = "Synthetic 2D coordinate system in metres (origin SW corner 0,0; +X East, +Y North). Not to real-world survey."

# Base site geometry shared across revisions (metres)
PLOT_WIDTH_M = 60.0
PLOT_DEPTH_M = 45.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rect_poly(x1: float, y1: float, x2: float, y2: float) -> list[list[list[float]]]:
    return [[[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]]]


def make_driveway_geometry(center_x: float, width_m: float = 6.0) -> dict[str, Any]:
    half = width_m / 2.0
    x1 = round(center_x - half, 3)
    x2 = round(center_x + half, 3)
    return {
        "type": "Polygon",
        "coordinates": _rect_poly(x1, -2.0, x2, 14.0),
        "bbox": [x1, -2.0, x2, 14.0],
        "area_sqm": round(width_m * 16.0, 2),
        "center_x_m": round(center_x, 3),
        "width_m": round(width_m, 3),
    }


def make_base_site_geometry(driveway_center_x: float, driveway_width_m: float = 6.0) -> dict[str, Any]:
    """Return structured 2D site geometry in local metres for a given driveway configuration."""
    return {
        "coordinate_reference": "LOCAL_PLOT_METRES",
        "units": "metres",
        "synthetic": True,
        "plot_boundary": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 60, 45), "bbox": [0, 0, 60, 45], "area_sqm": 2700.0},
        "building_footprint": {"type": "Polygon", "coordinates": _rect_poly(12, 10, 48, 38), "bbox": [12, 10, 48, 38], "area_sqm": 1008.0},
        "public_road_frontage": {"type": "Polygon", "coordinates": _rect_poly(0, -10, 60, 0), "bbox": [0, -10, 60, 0], "area_sqm": 600.0},
        "public_pavement": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 60, 3.5), "bbox": [0, 0, 60, 3.5], "area_sqm": 210.0},
        "pedestrian_route_main": {"type": "LineString", "coordinates": [[0, 1.75], [60, 1.75]], "width_m": 2.2, "length_m": 60.0},
        "accessible_route_branch": {"type": "Polygon", "coordinates": _rect_poly(24.9, 1.75, 27.1, 10.0), "bbox": [24.9, 1.75, 27.1, 10.0], "width_m": 2.2, "length_m": 8.25},
        "pedestrian_entrance": {"type": "Point", "coordinates": [26.0, 10.0]},
        "pedestrian_crossing": {"type": "Polygon", "coordinates": _rect_poly(28.0, -10.0, 33.0, 0.0), "bbox": [28.0, -10.0, 33.0, 0.0], "area_sqm": 50.0},
        "water_corridor": {"type": "Polygon", "coordinates": _rect_poly(34.0, -8.0, 39.0, 12.0), "bbox": [34.0, -8.0, 39.0, 12.0], "area_sqm": 100.0, "diameter_mm": 300},
        "electrical_corridor": {"type": "Polygon", "coordinates": _rect_poly(46.0, -8.0, 50.0, 12.0), "bbox": [46.0, -8.0, 50.0, 12.0], "area_sqm": 80.0, "voltage_kv": 11},
        "emergency_corridor": {"type": "Polygon", "coordinates": _rect_poly(51.0, 0.0, 58.0, 42.0), "bbox": [51.0, 0.0, 58.0, 42.0], "area_sqm": 294.0, "min_clear_width_m": 6.0},
        "driveway": make_driveway_geometry(driveway_center_x, driveway_width_m),
        "parking_ramp": {
            "type": "Polygon",
            "coordinates": _rect_poly(driveway_center_x - driveway_width_m / 2.0, 6.0, driveway_center_x + driveway_width_m / 2.0, 14.0),
            "bbox": [round(driveway_center_x - driveway_width_m / 2.0, 3), 6.0, round(driveway_center_x + driveway_width_m / 2.0, 3), 14.0],
        },
        "internal_bedroom_layout": {"label": "G+12 Apartment Wing B", "modified_in_rev07": True},
    }


REVISIONS_DEF: list[dict[str, Any]] = [
    {
        "id": "REV-06",
        "revision_code": "REV-06",
        "label": "Revision 06 — Baseline Coordinated Design",
        "stated_description": "Coordinated baseline submission for G+12 apartment development with 2 basement levels (120 parking spaces). Western vehicle driveway at x=9.0m.",
        "parent_revision_id": None,
        "is_baseline": True,
        "driveway_center_x": 9.0,
        "driveway_width_m": 6.0,
    },
    {
        "id": "REV-07",
        "revision_code": "REV-07",
        "label": "Revision 07 — Undeclared Access Change",
        "stated_description": "Minor internal bedroom modification.",
        "parent_revision_id": "REV-06",
        "is_baseline": False,
        "driveway_center_x": 35.0,
        "driveway_width_m": 6.0,
    },
    {
        "id": "REV-08",
        "revision_code": "REV-08",
        "label": "Revision 08 — Corrected Alternative Design",
        "stated_description": "Relocated vehicle entrance to western-central frontage (x=17.0m) preserving accessible pedestrian route, crossing, water, electrical, and emergency corridors.",
        "parent_revision_id": "REV-07",
        "is_baseline": False,
        "driveway_center_x": 17.0,
        "driveway_width_m": 6.0,
    },
    {
        "id": "REV-08B",
        "revision_code": "REV-08B",
        "label": "Revision 08B — Regression Variant (Re-introduces Conflict)",
        "stated_description": "Minor landscaping update along southern frontage.",
        "parent_revision_id": "REV-08",
        "is_baseline": False,
        "driveway_center_x": 36.0,
        "driveway_width_m": 6.0,
    },
]


def _render_vector_pdf(
    path: Path,
    title: str,
    drawing_id: str,
    revision_code: str,
    discipline: str,
    body_lines: list[str],
    site_geom: dict[str, Any] | None = None,
    is_authority_doc: bool = False,
) -> bytes:
    """Create a realistic vector PDF with title block, legend, scale bar, north arrow, and site geometry."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)  # A3/A4 landscape proportion

    navy = (0.06, 0.11, 0.14)
    teal = (0.05, 0.43, 0.36)
    slate = (0.35, 0.42, 0.45)
    light_bg = (0.97, 0.98, 0.97)
    amber = (0.82, 0.48, 0.08)
    blue = (0.12, 0.42, 0.72)
    red = (0.76, 0.18, 0.18)

    # Outer border
    page.draw_rect(pymupdf.Rect(18, 18, 824, 577), color=navy, width=1.4)

    # Top banner for fictional disclaimer
    if is_authority_doc:
        page.draw_rect(pymupdf.Rect(18, 18, 824, 42), color=amber, fill=(1.0, 0.96, 0.88), width=1.0)
        page.insert_text((32, 34), FICTIONAL_BANNER, fontsize=10, color=(0.55, 0.25, 0.0), fontname="hebo")
    else:
        page.draw_rect(pymupdf.Rect(18, 18, 824, 38), color=navy, fill=navy, width=0.5)
        page.insert_text((32, 31), f"PLOTLINE / {PROJECT_ID} / {PROJECT_NAME.upper()} — SYNTHETIC DEMONSTRATION DRAWING", fontsize=8.5, color=(1, 1, 1), fontname="hebo")

    # Header text
    top_y = 64
    page.insert_text((32, top_y), title, fontsize=15, color=navy, fontname="hebo")
    page.insert_text((32, top_y + 16), f"Drawing {drawing_id} revision {revision_code}  |  Discipline: {discipline}  |  Scale: 1:200 (Synthetic)", fontsize=9, color=slate)

    # Body text lines
    text_y = top_y + 38
    for line in body_lines[:14]:
        page.insert_text((32, text_y), line, fontsize=8.8, color=navy)
        text_y += 13

    # Vector site diagram if site geometry is supplied
    if site_geom:
        origin_x, origin_y = 70, 495  # bottom-left of plot (0,0) in PDF points
        scale = 8.2  # pt per metre (60m * 8.2 = 492pt)

        def to_pt(x: float, y: float) -> tuple[float, float]:
            return origin_x + x * scale, origin_y - y * scale

        def to_rect(bbox: list[float]) -> pymupdf.Rect:
            x1, y1, x2, y2 = bbox
            p1 = to_pt(x1, y2)
            p2 = to_pt(x2, y1)
            return pymupdf.Rect(p1[0], p1[1], p2[0], p2[1])

        # Diagram backdrop
        page.draw_rect(pymupdf.Rect(42, 225, 598, 540), color=slate, fill=light_bg, width=0.6)

        # Road
        page.draw_rect(to_rect(site_geom["public_road_frontage"]["bbox"]), color=(0.55, 0.58, 0.60), fill=(0.88, 0.89, 0.90), width=0.6)
        page.insert_text(to_pt(2, -6.5), "PUBLIC ROAD FRONTAGE (SYNTHETIC)", fontsize=7, color=slate)

        # Pedestrian crossing
        page.draw_rect(to_rect(site_geom["pedestrian_crossing"]["bbox"]), color=(0.25, 0.25, 0.25), fill=(0.98, 0.98, 0.98), width=0.7)
        cx1, cy1, cx2, cy2 = site_geom["pedestrian_crossing"]["bbox"]
        for i in range(5):
            sx = cx1 + 0.4 + i * 0.95
            page.draw_rect(to_rect([sx, cy1 + 0.6, sx + 0.5, cy2 - 0.6]), fill=(0.25, 0.25, 0.25), width=0)

        # Pavement
        page.draw_rect(to_rect(site_geom["public_pavement"]["bbox"]), color=(0.45, 0.55, 0.52), fill=(0.92, 0.95, 0.93), width=0.6)

        # Water corridor
        page.draw_rect(to_rect(site_geom["water_corridor"]["bbox"]), color=blue, fill=(0.86, 0.93, 0.99), width=0.9)
        page.insert_text(to_pt(34.2, -2.5), "WATER DN300", fontsize=5.8, color=blue)

        # Electrical corridor
        page.draw_rect(to_rect(site_geom["electrical_corridor"]["bbox"]), color=amber, fill=(1.0, 0.95, 0.85), width=0.9)
        page.insert_text(to_pt(46.2, -2.5), "11kV ELEC", fontsize=5.8, color=amber)

        # Emergency corridor
        page.draw_rect(to_rect(site_geom["emergency_corridor"]["bbox"]), color=red, fill=(0.99, 0.90, 0.90), width=0.9)
        page.insert_text(to_pt(51.4, 24), "EMERGENCY", fontsize=6, color=red)
        page.insert_text(to_pt(51.4, 21), "CORRIDOR", fontsize=6, color=red)

        # Plot boundary
        page.draw_rect(to_rect(site_geom["plot_boundary"]["bbox"]), color=navy, width=1.4)

        # Building footprint
        page.draw_rect(to_rect(site_geom["building_footprint"]["bbox"]), color=navy, fill=(0.86, 0.90, 0.91), width=1.0)
        page.insert_text(to_pt(21, 24), "PROPOSED BUILDING G+12", fontsize=8.5, color=navy, fontname="hebo")
        page.insert_text(to_pt(21.5, 20.5), "2 Basements · 120 Parking Spaces", fontsize=7, color=slate)

        # Accessible pedestrian route
        p_start = to_pt(0, 1.75)
        p_end = to_pt(60, 1.75)
        page.draw_line(p_start, p_end, color=teal, width=2.0)
        page.draw_rect(to_rect(site_geom["accessible_route_branch"]["bbox"]), color=teal, fill=(0.76, 0.92, 0.88), width=0.9)
        page.insert_text(to_pt(21, 5.5), "ACCESSIBLE", fontsize=5.5, color=teal)

        # Driveway
        dv = site_geom["driveway"]
        page.draw_rect(to_rect(dv["bbox"]), color=(0.45, 0.20, 0.65), fill=(0.91, 0.84, 0.97), width=1.3)
        page.insert_text(to_pt(dv["bbox"][0] + 0.3, 6.5), f"DRIVEWAY", fontsize=6, color=(0.35, 0.12, 0.52), fontname="hebo")
        page.insert_text(to_pt(dv["bbox"][0] + 0.3, 4.4), f"x={dv['center_x_m']:.1f}m", fontsize=5.8, color=(0.35, 0.12, 0.52))
        page.insert_text((32, text_y + 2), f"Driveway centre X: {dv['center_x_m']:.1f} m | Width: {dv['width_m']:.1f} m", fontsize=8.5, color=(0.35, 0.12, 0.52), fontname="hebo")

        # North arrow
        na_x, na_y = 576, 250
        page.draw_line((na_x, na_y + 20), (na_x, na_y - 10), color=navy, width=1.4)
        page.draw_line((na_x - 5, na_y - 2), (na_x, na_y - 10), color=navy, width=1.4)
        page.draw_line((na_x + 5, na_y - 2), (na_x, na_y - 10), color=navy, width=1.4)
        page.insert_text((na_x - 4, na_y - 14), "N", fontsize=8, color=navy, fontname="hebo")

        # Scale bar (10m)
        sb_x, sb_y = 55, 530
        page.draw_line((sb_x, sb_y), (sb_x + 10 * scale, sb_y), color=navy, width=1.5)
        page.draw_line((sb_x, sb_y - 4), (sb_x, sb_y + 4), color=navy, width=1.0)
        page.draw_line((sb_x + 10 * scale, sb_y - 4), (sb_x + 10 * scale, sb_y + 4), color=navy, width=1.0)
        page.insert_text((sb_x + 22, sb_y - 5), "0        10 m (synthetic)", fontsize=6.5, color=navy)

    # Right-side Title Block & Legend
    tb_x = 612
    page.draw_rect(pymupdf.Rect(tb_x, 225, 814, 540), color=navy, fill=(0.98, 0.99, 0.99), width=0.9)
    page.insert_text((tb_x + 10, 242), "TITLE BLOCK", fontsize=8, color=teal, fontname="hebo")
    page.draw_line((tb_x, 248), (814, 248), color=navy, width=0.6)
    tb_rows = [
        ("Project:", PROJECT_NAME),
        ("Project ID:", PROJECT_ID),
        ("Plot Size:", "60 m x 45 m (synthetic)"),
        ("Building:", "G+12, 2B, 120 spaces"),
        ("Drawing ID:", drawing_id),
        ("Revision:", revision_code),
        ("Discipline:", discipline),
        ("CRS:", "LOCAL_PLOT_METRES"),
        ("Status:", "Fictional Demo"),
    ]
    ry = 264
    for label, val in tb_rows:
        page.insert_text((tb_x + 10, ry), label, fontsize=7.2, color=slate)
        page.insert_text((tb_x + 70, ry), val, fontsize=7.2, color=navy, fontname="hebo")
        ry += 15

    page.draw_line((tb_x, ry + 4), (814, ry + 4), color=navy, width=0.6)
    page.insert_text((tb_x + 10, ry + 18), "LEGEND", fontsize=8, color=teal, fontname="hebo")
    legend_items = [
        ((0.45, 0.20, 0.65), "Vehicle Driveway"),
        (teal, "Accessible Ped. Route"),
        (blue, "Water Corridor DN300"),
        (amber, "Electrical Corridor 11kV"),
        (red, "Emergency Access"),
    ]
    ly = ry + 34
    for col, lbl in legend_items:
        page.draw_rect(pymupdf.Rect(tb_x + 10, ly - 7, tb_x + 22, ly + 1), color=col, fill=col, width=0.5)
        page.insert_text((tb_x + 28, ly), lbl, fontsize=7, color=navy)
        ly += 14

    # Footer
    page.draw_line((18, 550), (824, 550), color=slate, width=0.5)
    page.insert_text((32, 565), f"{FICTIONAL_BANNER}  |  {COORDINATE_NOTE}", fontsize=7, color=slate)
    page.insert_text((775, 565), "Page 1 of 1", fontsize=7.5, color=navy)

    raw = doc.tobytes()
    doc.close()
    path.write_bytes(raw)
    return raw


def _build_document_specs() -> list[dict[str, Any]]:
    """Return 28 connected synthetic documents across REV-06, REV-07, REV-08, REV-08B."""
    rev06 = make_base_site_geometry(9.0, 6.0)
    rev07 = make_base_site_geometry(35.0, 6.0)
    rev08 = make_base_site_geometry(17.0, 6.0)
    rev08b = make_base_site_geometry(36.0, 6.0)

    specs: list[dict[str, Any]] = [
        # --- Architectural Site Plans (4) ---
        {
            "id": "DOC-A101-R06", "revision_id": "REV-06", "drawing_id": "A-101", "revision_label": "REV-06",
            "title": "Architectural Site Plan — Revision 06 (Baseline)",
            "discipline": "architecture", "role": "baseline", "geom": rev06, "authority": False,
            "lines": [
                "Drawing A-101 revision REV-06",
                "Revision note: Coordinated baseline layout with western driveway (x=9.0m, width 6.0m).",
                "Driveway location: western frontage x=6.0m to x=12.0m.",
                "Accessible pedestrian route continuous along southern pavement and north branch (x=26.0m).",
                "No conflict with modelled water DN300, 11kV electrical, or emergency access corridors.",
            ],
        },
        {
            "id": "DOC-A101-R07", "revision_id": "REV-07", "drawing_id": "A-101", "revision_label": "REV-07",
            "title": "Architectural Site Plan — Revision 07",
            "discipline": "architecture", "role": "revised", "geom": rev07, "authority": False,
            "supersedes": "DOC-A101-R06",
            "lines": [
                "Drawing A-101 revision REV-07",
                "Revision note: Minor internal bedroom modification.",
                "Driveway location: relocated to x=32.0m to x=38.0m (UNDECLARED IN REVISION NOTE).",
                "Note: Plot boundary, building footprint, and 120 basement parking spaces unchanged.",
            ],
        },
        {
            "id": "DOC-A101-R08", "revision_id": "REV-08", "drawing_id": "A-101", "revision_label": "REV-08",
            "title": "Architectural Site Plan — Revision 08 (Alternative)",
            "discipline": "architecture", "role": "revised", "geom": rev08, "authority": False,
            "supersedes": "DOC-A101-R07",
            "lines": [
                "Drawing A-101 revision REV-08",
                "Revision note: Relocated vehicle entrance to x=17.0m (width 6.0m) minimizing community impact.",
                "Accessible pedestrian route remains continuous. Pedestrian crossing and utilities avoided.",
            ],
        },
        {
            "id": "DOC-A101-R08B", "revision_id": "REV-08B", "drawing_id": "A-101", "revision_label": "REV-08B",
            "title": "Architectural Site Plan — Revision 08B (Regression Variant)",
            "discipline": "architecture", "role": "revised", "geom": rev08b, "authority": False,
            "supersedes": "DOC-A101-R08",
            "lines": [
                "Drawing A-101 revision REV-08B",
                "Revision note: Minor landscaping update along southern frontage.",
                "Driveway location: shifted back to x=33.0m to x=39.0m (re-introduces crossing and water conflict).",
            ],
        },
        # --- Civil Road Layouts (3) ---
        {
            "id": "DOC-R201-R06", "revision_id": "REV-06", "drawing_id": "R-201", "revision_label": "REV-06",
            "title": "Civil Road & Driveway Interface Plan",
            "discipline": "roads", "role": "road", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing R-201 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Western driveway bellmouth coordinated with public road kerb line (x=6.0m to 12.0m).",
                "Minimum clear driveway width: 5.5 m (provided 6.0 m).",
            ],
        },
        {
            "id": "DOC-R202-R06", "revision_id": "REV-06", "drawing_id": "R-202", "revision_label": "REV-06",
            "title": "Kerb Drop & Pedestrian Crossing Detail",
            "discipline": "roads", "role": "road", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing R-202 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Mid-block pedestrian crossing located at x=28.0m to 33.0m, separated from vehicle access.",
            ],
        },
        {
            "id": "DOC-R201-R08", "revision_id": "REV-08", "drawing_id": "R-201", "revision_label": "REV-08",
            "title": "Updated Civil Road Interface Plan (Alternative)",
            "discipline": "roads", "role": "road", "geom": rev08, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-08", "supersedes": "DOC-R201-R06",
            "lines": [
                "Drawing R-201 revision REV-08",
                "References Drawing A-101 revision REV-08.",
                "Driveway interface relocated to x=14.0m to 20.0m, clear of crossing at x=28.0m.",
            ],
        },
        # --- Parking Plans (3) ---
        {
            "id": "DOC-P301-R06", "revision_id": "REV-06", "drawing_id": "P-301", "revision_label": "REV-06",
            "title": "Basement B1 Parking Layout (60 Spaces)",
            "discipline": "parking", "role": "supporting", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing P-301 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Basement B1 accommodates 60 spaces including 4 accessible bays near lift core.",
            ],
        },
        {
            "id": "DOC-P302-R06", "revision_id": "REV-06", "drawing_id": "P-302", "revision_label": "REV-06",
            "title": "Basement B2 Parking Layout (60 Spaces)",
            "discipline": "parking", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing P-302 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Basement B2 accommodates 60 standard residential bays. Total: 120 spaces.",
            ],
        },
        {
            "id": "DOC-P303-R06", "revision_id": "REV-06", "drawing_id": "P-303", "revision_label": "REV-06",
            "title": "Parking Ramp Longitudinal Section",
            "discipline": "parking", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing P-303 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Two-way ramp width 6.0 m, aligned with western driveway entry x=9.0m.",
            ],
        },
        # --- Water Infrastructure Drawings (3) ---
        {
            "id": "DOC-W401-R06", "revision_id": "REV-06", "drawing_id": "W-401", "revision_label": "REV-06",
            "title": "Potable Water Corridor Layout (DN300)",
            "discipline": "utilities_water", "role": "utility", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing W-401 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "DN300 potable water corridor runs x=34.0m to 39.0m. Depth/vertical clearance data NOT included.",
                "Under baseline REV-06, vehicle driveway at x=9.0m has zero 2D overlap with water corridor.",
            ],
        },
        {
            "id": "DOC-W402-R06", "revision_id": "REV-06", "drawing_id": "W-402", "revision_label": "REV-06",
            "title": "Water Valve Chamber Schedule",
            "discipline": "utilities_water", "role": "utility", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing W-402 revision REV-06",
                "Valve chamber VC-02 located near southern frontage x=36.5m, y=1.5m.",
                "Maintain surface access without heavy vehicle loading unless reinforced slab approved.",
            ],
        },
        {
            "id": "DOC-W401-R08", "revision_id": "REV-08", "drawing_id": "W-401", "revision_label": "REV-08",
            "title": "Updated Water Crossing Verification Sheet",
            "discipline": "utilities_water", "role": "utility", "geom": rev08, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-08", "supersedes": "DOC-W401-R06",
            "lines": [
                "Drawing W-401 revision REV-08",
                "References Drawing A-101 revision REV-08.",
                "Driveway at x=17.0m remains 14.0m clear of DN300 water corridor boundary.",
            ],
        },
        # --- Electrical Infrastructure Drawings (2) ---
        {
            "id": "DOC-E501-R06", "revision_id": "REV-06", "drawing_id": "E-501", "revision_label": "REV-06",
            "title": "11kV Electrical Corridor & Substation Feeder Plan",
            "discipline": "utilities_electrical", "role": "utility", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing E-501 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "11kV corridor runs along eastern-frontage x=46.0m to 50.0m.",
                "Unaffected by western or central driveway configurations.",
            ],
        },
        {
            "id": "DOC-E502-R06", "revision_id": "REV-06", "drawing_id": "E-502", "revision_label": "REV-06",
            "title": "LV Feeder & Street Lighting Plan",
            "discipline": "utilities_electrical", "role": "utility", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing E-502 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Southern pavement lighting poles spaced at 12 m intervals along y=0.5m.",
            ],
        },
        # --- Pedestrian Accessibility Layouts (2) ---
        {
            "id": "DOC-AC601-R06", "revision_id": "REV-06", "drawing_id": "AC-601", "revision_label": "REV-06",
            "title": "Accessible Pedestrian Route & Tactile Paving Layout",
            "discipline": "accessibility", "role": "supporting", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing AC-601 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Continuous step-free route width 2.2 m (synthetic threshold 2.0 m) from pavement to entrance (x=26.0m).",
            ],
        },
        {
            "id": "DOC-AC602-R06", "revision_id": "REV-06", "drawing_id": "AC-602", "revision_label": "REV-06",
            "title": "Wheelchair Ramp & Kerb Cut Detail",
            "discipline": "accessibility", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing AC-602 revision REV-06",
                "Tactile warning indicators provided at southern pavement crossing (x=28.0m to 33.0m).",
            ],
        },
        # --- Emergency Access Diagrams (2) ---
        {
            "id": "DOC-EM701-R06", "revision_id": "REV-06", "drawing_id": "EM-701", "revision_label": "REV-06",
            "title": "Emergency Vehicle Access Corridor Diagram",
            "discipline": "emergency_access", "role": "supporting", "geom": rev06, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing EM-701 revision REV-06",
                "References Drawing A-101 revision REV-06.",
                "Eastern emergency corridor x=51.0m to 58.0m (7.0 m clear width, synthetic min 6.0 m).",
                "Not a fire safety certification; subject to formal Civil Defence review.",
            ],
        },
        {
            "id": "DOC-EM702-R06", "revision_id": "REV-06", "drawing_id": "EM-702", "revision_label": "REV-06",
            "title": "Dry Riser & Hydrant Access Notes",
            "discipline": "emergency_access", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing EM-702 revision REV-06",
                "Hydrant connection point located along eastern frontage at x=54.5m, y=4.0m.",
            ],
        },
        # --- Revision Registers (2) ---
        {
            "id": "DOC-REG-R06", "revision_id": "REV-06", "drawing_id": "REG-01", "revision_label": "REV-06",
            "title": "Drawing Revision Register — Baseline Issue 06",
            "discipline": "coordination", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Drawing Register Issue REV-06.",
                "A-101: REV-06 (Site Plan Baseline)",
                "R-201: REV-06 (Road Interface)",
                "W-401: REV-06 (Water Corridor)",
                "E-501: REV-06 (Electrical Corridor)",
                "AC-601: REV-06 (Accessibility Route)",
                "EM-701: REV-06 (Emergency Corridor)",
            ],
        },
        {
            "id": "DOC-REG-R07", "revision_id": "REV-07", "drawing_id": "REG-01", "revision_label": "REV-07",
            "title": "Drawing Revision Register — Issue 07",
            "discipline": "coordination", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-07", "supersedes": "DOC-REG-R06",
            "lines": [
                "Drawing Register Issue REV-07.",
                "A-101: REV-07 — Stated change: 'Minor internal bedroom modification.'",
                "R-201: REV-06 (UNCHANGED — references earlier A-101 REV-06).",
                "W-401: REV-06 (UNCHANGED — references earlier A-101 REV-06).",
                "AC-601: REV-06 (UNCHANGED — references earlier A-101 REV-06).",
            ],
        },
        # --- Simulated Authority / NOC Letters (3) ---
        {
            "id": "DOC-NOC-RTA-06", "revision_id": "REV-06", "drawing_id": "NOC-RTA", "revision_label": "REV-06",
            "title": "Simulated Roads Access Pre-Coordination Note",
            "discipline": "roads", "role": "utility", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                FICTIONAL_BANNER,
                "Referenced drawing: Drawing A-101 revision REV-06.",
                "Condition C-RTA-01: Vehicle driveway centreline must remain west of x=18.0 m (driveway_center_x <= 18.0).",
                "Condition C-RTA-02: Minimum driveway clear width shall be 5.5 m (driveway_width >= 5.5).",
                "Condition C-RTA-03: Preserve continuous accessible pedestrian route without vehicle crossing disruption.",
            ],
        },
        {
            "id": "DOC-NOC-DEWA-06", "revision_id": "REV-06", "drawing_id": "NOC-DEWA", "revision_label": "REV-06",
            "title": "Simulated Water Utility Corridor Coordination Note",
            "discipline": "utilities_water", "role": "utility", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                FICTIONAL_BANNER,
                "Referenced drawing: Drawing A-101 revision REV-06.",
                "Condition C-UTIL-01: No uncoordinated 2D overlap between vehicle driveway and DN300 water corridor.",
                "Note: Underground vertical clearance / invert depth data not supplied in this package.",
            ],
        },
        {
            "id": "DOC-NOC-MUN-06", "revision_id": "REV-06", "drawing_id": "NOC-MUN", "revision_label": "REV-06",
            "title": "Simulated Accessibility & Pavement Safeguard Note",
            "discipline": "accessibility", "role": "supporting", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                FICTIONAL_BANNER,
                "Referenced drawing: Drawing A-101 revision REV-06.",
                "Condition C-ACC-01: Accessible pedestrian route width >= 2.0 m (synthetic demonstration threshold).",
                "Condition C-EMG-01: Emergency access corridor x=51.0m to 58.0m must remain unobstructed.",
            ],
        },
        # --- Consultant Correspondence & Simulated Authority Responses (4) ---
        {
            "id": "DOC-COR-01", "revision_id": "REV-06", "drawing_id": "COR-01", "revision_label": "REV-06",
            "title": "Consultant Kickoff Minutes — Access & Utilities",
            "discipline": "coordination", "role": "supporting", "geom": None, "authority": False,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                "Consultant coordination minutes referencing Drawing A-101 revision REV-06.",
                "Team agreed to keep heavy basement ramp entry on western side to protect mid-block crossing.",
            ],
        },
        {
            "id": "DOC-RESP-COND-07", "revision_id": "REV-07", "drawing_id": "RESP-B", "revision_label": "REV-07",
            "title": "Simulated Conditional Response — Utility Crossing",
            "discipline": "utilities_water", "role": "reply", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-07",
            "lines": [
                FICTIONAL_BANNER,
                "References Drawing A-101 revision REV-07.",
                "The revised access arrangement is acceptable subject to submission of the updated utility crossing drawing.",
                "Do not close this coordination item until the corrected crossing detail and depth verification are submitted.",
            ],
        },
        {
            "id": "DOC-RESP-IRREL-07", "revision_id": "REV-07", "drawing_id": "RESP-C", "revision_label": "REV-07",
            "title": "Simulated Irrelevant Roads Reply (Scope Mismatch)",
            "discipline": "roads", "role": "reply", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-07",
            "lines": [
                FICTIONAL_BANNER,
                "References Drawing R-201 road markings only.",
                "Kerb paint and lane arrow spacing reviewed. Utility corridor and water chamber VC-02 are not addressed.",
            ],
        },
        {
            "id": "DOC-RESP-SUPER-06", "revision_id": "REV-06", "drawing_id": "RESP-D", "revision_label": "REV-06",
            "title": "Simulated Superseded Response (References REV-06)",
            "discipline": "roads", "role": "reply", "geom": None, "authority": True,
            "ref_drawing": "A-101", "ref_rev": "REV-06",
            "lines": [
                FICTIONAL_BANNER,
                "References Drawing A-101 revision REV-06 only.",
                "Western driveway access confirmed acceptable as per earlier baseline Drawing A-101 revision REV-06.",
                "Does not address any subsequent revisions.",
            ],
        },
    ]
    return specs


def _elements_for_revision(project_id: str, revision_id: str, geom: dict[str, Any]) -> list[dict[str, Any]]:
    dv = geom["driveway"]
    return [
        {
            "id": f"EL-PLOT-{revision_id}", "discipline": "architecture", "element_type": "plot_boundary",
            "name": "Plot Boundary (60m x 45m)", "geometry": geom["plot_boundary"],
            "attributes": {"width_m": 60.0, "depth_m": 45.0, "synthetic": True}, "doc_refs": [f"DOC-A101-{revision_id[-3:] if revision_id != 'REV-08B' else 'R08B'}"],
        },
        {
            "id": "EL-BUILDING", "discipline": "architecture", "element_type": "building_footprint",
            "name": "G+12 Apartment Building Footprint", "geometry": geom["building_footprint"],
            "attributes": {"storeys": "G+12", "basements": 2, "parking_spaces": 120}, "doc_refs": ["DOC-A101-R06"],
        },
        {
            "id": "EL-DRIVEWAY", "discipline": "roads", "element_type": "driveway",
            "name": "Main Vehicle Driveway", "geometry": dv,
            "attributes": {"center_x_m": dv["center_x_m"], "width_m": dv["width_m"], "bbox": dv["bbox"]},
            "doc_refs": ["DOC-A101-R06", "DOC-R201-R06"],
        },
        {
            "id": "EL-PAVEMENT", "discipline": "public_realm", "element_type": "public_pavement",
            "name": "Southern Public Pavement", "geometry": geom["public_pavement"],
            "attributes": {"depth_m": 3.5, "protected": True}, "doc_refs": ["DOC-R202-R06"],
        },
        {
            "id": "EL-PED-ROUTE", "discipline": "accessibility", "element_type": "pedestrian_route",
            "name": "Main Pedestrian Pavement Route", "geometry": geom["pedestrian_route_main"],
            "attributes": {"width_m": 2.2, "protected": True}, "doc_refs": ["DOC-AC601-R06"],
        },
        {
            "id": "EL-ACC-BRANCH", "discipline": "accessibility", "element_type": "accessible_route",
            "name": "Accessible Pedestrian Entrance Branch", "geometry": geom["accessible_route_branch"],
            "attributes": {"width_m": 2.2, "synthetic_min_width_m": 2.0, "protected": True}, "doc_refs": ["DOC-AC601-R06"],
        },
        {
            "id": "EL-CROSSING", "discipline": "roads", "element_type": "pedestrian_crossing",
            "name": "Mid-Block Pedestrian Crossing", "geometry": geom["pedestrian_crossing"],
            "attributes": {"protected": True}, "doc_refs": ["DOC-R202-R06"],
        },
        {
            "id": "EL-WATER", "discipline": "utilities_water", "element_type": "water_corridor",
            "name": "Underground Water Corridor (DN300)", "geometry": geom["water_corridor"],
            "attributes": {"diameter_mm": 300, "vertical_depth_available": False, "protected": True}, "doc_refs": ["DOC-W401-R06"],
        },
        {
            "id": "EL-ELEC", "discipline": "utilities_electrical", "element_type": "electrical_corridor",
            "name": "11kV Electrical Utility Corridor", "geometry": geom["electrical_corridor"],
            "attributes": {"voltage_kv": 11, "vertical_depth_available": False, "protected": True}, "doc_refs": ["DOC-E501-R06"],
        },
        {
            "id": "EL-EMERGENCY", "discipline": "emergency_access", "element_type": "emergency_corridor",
            "name": "Emergency Vehicle Access Corridor", "geometry": geom["emergency_corridor"],
            "attributes": {"min_clear_width_m": 6.0, "provided_width_m": 7.0, "protected": True}, "doc_refs": ["DOC-EM701-R06"],
        },
    ]


def seed_al_safa_project(db: sqlite3.Connection, data_dir: Path, active_revision: str = "REV-06") -> str:
    """Seed Al Safa Residences (PLT-DXB-ASR-001) if not already present."""
    existing = db.execute("SELECT id FROM v2_projects WHERE id=?", (PROJECT_ID,)).fetchone()
    if existing:
        return PROJECT_ID

    pdf_dir = data_dir / "v2_pdfs" / PROJECT_ID
    pdf_dir.mkdir(parents=True, exist_ok=True)
    ts = _now()

    db.execute(
        """INSERT INTO v2_projects
           (id, name, location, description, active_revision_id, is_demo, is_synthetic,
            coordinate_reference, units, plot_width_m, plot_depth_m, metadata, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, 1, 1, 'LOCAL_PLOT_METRES', 'metres', ?, ?, ?, ?, ?)""",
        (
            PROJECT_ID,
            PROJECT_NAME,
            "Dubai, UAE (Fictional Demonstration)",
            "G+12 fictional apartment development with 2 basement levels, 120 parking spaces, accessible pedestrian route, public pavement, water DN300, 11kV electrical, and emergency corridors.",
            active_revision,
            PLOT_WIDTH_M,
            PLOT_DEPTH_M,
            json.dumps({"synthetic_disclaimer": COORDINATE_NOTE, "storeys": "G+12", "basements": 2, "parking_spaces": 120}),
            ts,
            ts,
        ),
    )

    rev_geom_map: dict[str, dict[str, Any]] = {}
    for rev in REVISIONS_DEF:
        geom = make_base_site_geometry(rev["driveway_center_x"], rev["driveway_width_m"])
        rev_geom_map[rev["id"]] = geom
        is_act = 1 if rev["id"] == active_revision else 0
        lc_state = "active" if is_act else "superseded"
        db.execute(
            """INSERT INTO v2_revisions
               (id, project_id, revision_code, label, stated_description, parent_revision_id,
                is_baseline, is_active, lifecycle_state, site_geometry, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rev["id"],
                PROJECT_ID,
                rev["revision_code"],
                rev["label"],
                rev["stated_description"],
                rev["parent_revision_id"],
                1 if rev["is_baseline"] else 0,
                is_act,
                lc_state,
                json.dumps(geom),
                ts,
            ),
        )
        for el in _elements_for_revision(PROJECT_ID, rev["id"], geom):
            db.execute(
                """INSERT OR REPLACE INTO v2_elements
                   (id, project_id, revision_id, discipline, element_type, name, geometry,
                    coordinate_reference, units, attributes, document_refs, source_page,
                    source_region, extraction_method, verification_status, info_category)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'LOCAL_PLOT_METRES', 'metres', ?, ?, 1, NULL, 'structured_geometry', 'observed', 'observed_property')""",
                (
                    el["id"],
                    PROJECT_ID,
                    rev["id"],
                    el["discipline"],
                    el["element_type"],
                    el["name"],
                    json.dumps(el["geometry"]),
                    json.dumps(el["attributes"]),
                    json.dumps(el["doc_refs"]),
                ),
            )

    specs = _build_document_specs()
    for spec in specs:
        filename = f"{spec['id']}.pdf"
        fpath = pdf_dir / filename
        cache_key = hashlib.sha256(
            json.dumps(
                {
                    "id": spec["id"],
                    "title": spec["title"],
                    "drawing_id": spec["drawing_id"],
                    "revision_label": spec["revision_label"],
                    "discipline": spec["discipline"],
                    "lines": spec["lines"],
                    "authority": spec.get("authority", False),
                    "geom": spec.get("geom"),
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        cached = _PDF_RENDER_CACHE.get(cache_key)
        if cached is not None:
            raw, pages = cached
            fpath.write_bytes(raw)
        else:
            raw = _render_vector_pdf(
                fpath,
                title=spec["title"],
                drawing_id=spec["drawing_id"],
                revision_code=spec["revision_label"],
                discipline=spec["discipline"],
                body_lines=spec["lines"],
                site_geom=spec.get("geom"),
                is_authority_doc=spec.get("authority", False),
            )
            with pymupdf.open(stream=raw, filetype="pdf") as pdf:
                pages = [p.get_text() for p in pdf]
            _PDF_RENDER_CACHE[cache_key] = (raw, pages)
        db.execute(
            """INSERT INTO v2_documents
               (id, project_id, revision_id, drawing_id, title, filename, discipline, role,
                revision_label, page_count, extraction_method, has_text, is_fictional_demo,
                supersedes_document_id, referenced_drawing, referenced_revision, file_path,
                extracted_text, metadata, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pdf', 1, 1, ?, ?, ?, ?, ?, ?, ?)""",
            (
                spec["id"],
                PROJECT_ID,
                spec["revision_id"],
                spec["drawing_id"],
                spec["title"],
                filename,
                spec["discipline"],
                spec["role"],
                spec["revision_label"],
                len(pages),
                spec.get("supersedes"),
                spec.get("ref_drawing"),
                spec.get("ref_rev"),
                str(fpath),
                json.dumps(pages),
                json.dumps({"fictional_banner": FICTIONAL_BANNER if spec.get("authority") else None}),
                ts,
            ),
        )

    # Seed documented Approval DNA conditions (explicitly documented in fictional demo notes)
    conditions = [
        {
            "id": "COND-RTA-01", "source_document_id": "DOC-NOC-RTA-06",
            "source_document_name": "Simulated Roads Access Pre-Coordination Note",
            "source_page": 1,
            "supporting_text": "Condition C-RTA-01: Vehicle driveway centreline must remain west of x=18.0 m (driveway_center_x <= 18.0).",
            "referenced_drawing": "A-101", "referenced_revision": "REV-06",
            "related_element_ids": ["EL-DRIVEWAY", "EL-CROSSING"],
            "condition_type": "numeric_max", "operator": "<=", "expected_value": 18.0,
            "observed_value": 9.0, "evidence_status": "supported_by_available_evidence",
            "subject_element_type": "driveway", "property_key": "driveway.center_x_m", "expected_unit": "metres",
        },
        {
            "id": "COND-RTA-02", "source_document_id": "DOC-NOC-RTA-06",
            "source_document_name": "Simulated Roads Access Pre-Coordination Note",
            "source_page": 1,
            "supporting_text": "Condition C-RTA-02: Minimum driveway clear width shall be 5.5 m (driveway_width >= 5.5).",
            "referenced_drawing": "A-101", "referenced_revision": "REV-06",
            "related_element_ids": ["EL-DRIVEWAY"],
            "condition_type": "numeric_min", "operator": ">=", "expected_value": 5.5,
            "observed_value": 6.0, "evidence_status": "supported_by_available_evidence",
            "subject_element_type": "driveway", "property_key": "driveway.clear_width_m", "expected_unit": "metres",
        },
        {
            "id": "COND-UTIL-01", "source_document_id": "DOC-NOC-DEWA-06",
            "source_document_name": "Simulated Water Utility Corridor Coordination Note",
            "source_page": 1,
            "supporting_text": "Condition C-UTIL-01: No uncoordinated 2D overlap between vehicle driveway and DN300 water corridor.",
            "referenced_drawing": "A-101", "referenced_revision": "REV-06",
            "related_element_ids": ["EL-DRIVEWAY", "EL-WATER"],
            "condition_type": "clearance", "operator": "intersects_none", "expected_value": "no_2d_overlap",
            "observed_value": "no_2d_overlap", "evidence_status": "supported_by_available_evidence",
            "subject_element_type": "water_corridor", "property_key": "water_corridor.non_overlap", "expected_unit": None,
        },
        {
            "id": "COND-ACC-01", "source_document_id": "DOC-NOC-MUN-06",
            "source_document_name": "Simulated Accessibility & Pavement Safeguard Note",
            "source_page": 1,
            "supporting_text": "Condition C-ACC-01: Accessible pedestrian route width >= 2.0 m (synthetic demonstration threshold).",
            "referenced_drawing": "A-101", "referenced_revision": "REV-06",
            "related_element_ids": ["EL-ACC-BRANCH", "EL-PED-ROUTE", "EL-DRIVEWAY"],
            "condition_type": "continuity", "operator": "==", "expected_value": True,
            "observed_value": True, "evidence_status": "supported_by_available_evidence",
            "subject_element_type": "accessible_route", "property_key": "accessible_route.continuity", "expected_unit": None,
        },
        {
            "id": "COND-EMG-01", "source_document_id": "DOC-NOC-MUN-06",
            "source_document_name": "Simulated Accessibility & Pavement Safeguard Note",
            "source_page": 1,
            "supporting_text": "Condition C-EMG-01: Emergency access corridor x=51.0m to 58.0m must remain unobstructed.",
            "referenced_drawing": "A-101", "referenced_revision": "REV-06",
            "related_element_ids": ["EL-EMERGENCY", "EL-DRIVEWAY"],
            "condition_type": "clearance", "operator": "intersects_none", "expected_value": "no_2d_overlap",
            "observed_value": "no_2d_overlap", "evidence_status": "supported_by_available_evidence",
            "subject_element_type": "emergency_corridor", "property_key": "emergency_corridor.non_overlap", "expected_unit": None,
        },
    ]
    for c in conditions:
        db.execute(
            """INSERT INTO v2_conditions
               (id, project_id, source_document_id, source_document_name, source_page,
                supporting_text, referenced_drawing, referenced_revision, related_element_ids,
                condition_type, operator, expected_value, observed_value, evidence_status,
                recorded_revision, recorded_at, dependencies, reassessment_history, info_category,
                subject_element_type, property_key, expected_unit, verification_state)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'REV-06', ?, '[]', '[]', 'explicit_condition', ?, ?, ?, 'verified')""",
            (
                c["id"], PROJECT_ID, c["source_document_id"], c["source_document_name"],
                c["source_page"], c["supporting_text"], c["referenced_drawing"], c["referenced_revision"],
                json.dumps(c["related_element_ids"]), c["condition_type"], c["operator"],
                json.dumps(c["expected_value"]), json.dumps(c["observed_value"]),
                c["evidence_status"], ts,
                c["subject_element_type"], c["property_key"], c["expected_unit"],
            ),
        )

    # Seed historical engineering decisions (note one intentionally undocumented rationale)
    decisions = [
        {
            "id": "DEC-ACCESS-06", "title": "Western Driveway Baseline Placement",
            "discipline": "roads",
            "summary": "Vehicle entrance positioned at x=9.0m (western frontage) in REV-06 to preserve pedestrian crossing and utility corridors.",
            "rationale": "Selected during baseline coordination to keep heavy ramp entry clear of mid-block pedestrian crossing (x=28–33m) and DN300 water main (x=34–39m).",
            "related": ["EL-DRIVEWAY", "EL-CROSSING", "EL-WATER"],
            "evidence": [{"id": "EV-01", "document_id": "DOC-NOC-RTA-06", "document_name": "Simulated Roads Access Pre-Coordination Note", "page": 1, "quote": "Vehicle driveway centreline must remain west of x=18.0 m"}],
        },
        {
            "id": "DEC-ACC-06", "title": "Central Accessible Pedestrian Entrance",
            "discipline": "accessibility",
            "summary": "Accessible pedestrian route branch maintained at x=26.0m with 2.2m clear width connecting public pavement to lobby.",
            "rationale": "Maintains step-free continuity between public pavement, pedestrian crossing, and main building entrance.",
            "related": ["EL-ACC-BRANCH", "EL-PED-ROUTE"],
            "evidence": [{"id": "EV-02", "document_id": "DOC-AC601-R06", "document_name": "Accessible Pedestrian Route & Tactile Paving Layout", "page": 1, "quote": "Continuous step-free route width 2.2 m"}],
        },
        {
            "id": "DEC-ELEC-06", "title": "Eastern 11kV Corridor Reservation",
            "discipline": "utilities_electrical",
            "summary": "11kV electrical corridor reserved at x=46.0–50.0m along eastern frontage.",
            "rationale": None,  # Explicitly tests reporting unknown rationale without hallucinating!
            "related": ["EL-ELEC"],
            "evidence": [{"id": "EV-03", "document_id": "DOC-E501-R06", "document_name": "11kV Electrical Corridor & Substation Feeder Plan", "page": 1, "quote": "11kV corridor runs along eastern-frontage x=46.0m to 50.0m."}],
        },
        {
            "id": "DEC-EMG-06", "title": "Unobstructed Eastern Emergency Corridor",
            "discipline": "emergency_access",
            "summary": "7.0m wide protected emergency corridor maintained at x=51.0–58.0m.",
            "rationale": "Reserved for emergency vehicle access along eastern side of building footprint (synthetic fixture assumption).",
            "related": ["EL-EMERGENCY"],
            "evidence": [{"id": "EV-04", "document_id": "DOC-EM701-R06", "document_name": "Emergency Vehicle Access Corridor Diagram", "page": 1, "quote": "Eastern emergency corridor x=51.0m to 58.0m"}],
        },
    ]
    for d in decisions:
        db.execute(
            """INSERT INTO v2_decisions
               (id, project_id, revision_id, title, discipline, summary, rationale, status,
                related_element_ids, supporting_evidence, decided_by, decided_at, info_category, history)
               VALUES (?, ?, 'REV-06', ?, ?, ?, ?, 'supported_by_available_evidence', ?, ?, 'Baseline Coordination Team (Synthetic)', ?, 'explicit_condition', '[]')""",
            (d["id"], PROJECT_ID, d["title"], d["discipline"], d["summary"], d["rationale"],
             json.dumps(d["related"]), json.dumps(d["evidence"]), ts),
        )

    # Seed Memory Graph nodes and edges with full provenance
    from .memory_graph import seed_project_memory
    seed_project_memory(db, PROJECT_ID, specs, conditions, decisions)

    # Audit event
    db.execute(
        """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
           VALUES (?, ?, 'demo_seeded', 'plotline_system', ?, ?, ?)""",
        (
            uuid.uuid4().hex,
            PROJECT_ID,
            f"Seeded fictional Al Safa Residences ({len(specs)} vector PDFs, 4 revisions, 5 approval conditions, 4 historical decisions).",
            json.dumps({"document_count": len(specs), "active_revision": active_revision}),
            ts,
        ),
    )
    return PROJECT_ID


def reset_demo_project(db: sqlite3.Connection, data_dir: Path) -> str:
    """Reset ONLY fictional demo project PLT-DXB-ASR-001 without touching any other project."""
    tables = [
        "v2_projects", "v2_revisions", "v2_documents", "v2_elements", "v2_decisions",
        "v2_conditions", "v2_memory_nodes", "v2_memory_edges", "v2_findings",
        "v2_tasks", "v2_responses", "v2_scenarios", "v2_agent_runs", "v2_audit_events",
    ]
    for tbl in tables:
        col = "id" if tbl == "v2_projects" else "project_id"
        db.execute(f"DELETE FROM {tbl} WHERE {col}=?", (PROJECT_ID,))
    pdf_dir = data_dir / "v2_pdfs" / PROJECT_ID
    if pdf_dir.exists():
        for p in pdf_dir.glob("*.pdf"):
            p.unlink(missing_ok=True)
    return seed_al_safa_project(db, data_dir, active_revision="REV-06")


def make_project_b_config() -> dict[str, Any]:
    """Project B: Different plot (80m x 50m), drawing IDs (S-01), and revision codes (R01, R02)."""
    def _geom_b(center_x: float, width_m: float = 6.5) -> dict[str, Any]:
        half = width_m / 2.0
        return {
            "coordinate_reference": "LOCAL_PLOT_METRES",
            "units": "metres",
            "synthetic": True,
            "plot_boundary": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 80, 50), "bbox": [0, 0, 80, 50], "area_sqm": 4000.0},
            "building_footprint": {"type": "Polygon", "coordinates": _rect_poly(15, 12, 65, 42), "bbox": [15, 12, 65, 42], "area_sqm": 1500.0},
            "public_road_frontage": {"type": "Polygon", "coordinates": _rect_poly(0, -10, 80, 0), "bbox": [0, -10, 80, 0]},
            "public_pavement": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 80, 4.0), "bbox": [0, 0, 80, 4.0]},
            "pedestrian_route_main": {"type": "LineString", "coordinates": [[0, 2.0], [80, 2.0]], "width_m": 2.4},
            "accessible_route_branch": {"type": "Polygon", "coordinates": _rect_poly(38.8, 2.0, 41.2, 12.0), "bbox": [38.8, 2.0, 41.2, 12.0], "width_m": 2.4},
            "pedestrian_crossing": {"type": "Polygon", "coordinates": _rect_poly(42.0, -10.0, 47.0, 0.0), "bbox": [42.0, -10.0, 47.0, 0.0]},
            "water_corridor": {"type": "Polygon", "coordinates": _rect_poly(52.0, -8.0, 57.0, 14.0), "bbox": [52.0, -8.0, 57.0, 14.0]},
            "electrical_corridor": {"type": "Polygon", "coordinates": _rect_poly(63.0, -8.0, 67.0, 14.0), "bbox": [63.0, -8.0, 67.0, 14.0]},
            "emergency_corridor": {"type": "Polygon", "coordinates": _rect_poly(70.0, 0.0, 78.0, 48.0), "bbox": [70.0, 0.0, 78.0, 48.0], "min_clear_width_m": 6.5},
            "driveway": make_driveway_geometry(center_x, width_m),
        }

    return {
        "project_id": "PLT-DXB-PRJB-002",
        "name": "Jumeirah Courtyard Block B (Synthetic)",
        "drawing_id": "S-01",
        "element_id": "VEH-ENTRY-01",
        "plot_width_m": 80.0,
        "plot_depth_m": 50.0,
        "max_driveway_center_x_m": 25.0,
        "min_driveway_width_m": 6.0,
        "revisions": [
            {"id": "R01", "parent": None, "stated_description": "Baseline site plan R01.", "site_geometry": _geom_b(14.0, 6.5)},
            {"id": "R02", "parent": "R01", "stated_description": "Minor facade glazing tweak.", "site_geometry": _geom_b(54.0, 6.5)},
        ],
    }


def make_project_c_config() -> dict[str, Any]:
    """Project C: Incomplete utility evidence (no water_corridor), revisions A -> B -> P03, custom pedestrian network."""
    def _geom_c(center_x: float, width_m: float = 6.0) -> dict[str, Any]:
        return {
            "coordinate_reference": "LOCAL_PLOT_METRES",
            "units": "metres",
            "synthetic": True,
            "plot_boundary": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 50, 40), "bbox": [0, 0, 50, 40]},
            "building_footprint": {"type": "Polygon", "coordinates": _rect_poly(10, 10, 40, 32), "bbox": [10, 10, 40, 32]},
            "public_road_frontage": {"type": "Polygon", "coordinates": _rect_poly(0, -8, 50, 0), "bbox": [0, -8, 50, 0]},
            "public_pavement": {"type": "Polygon", "coordinates": _rect_poly(0, 0, 50, 3.0), "bbox": [0, 0, 50, 3.0]},
            "pedestrian_network": {
                "origin": [0.0, 1.5],
                "destination": [50.0, 1.5],
                "segments": [
                    {"id": "main_south", "coordinates": [[0.0, 1.5], [50.0, 1.5]]},
                    {"id": "north_alt_1", "coordinates": [[0.0, 1.5], [0.0, 36.0]]},
                    {"id": "north_alt_2", "coordinates": [[0.0, 36.0], [50.0, 36.0]]},
                    {"id": "north_alt_3", "coordinates": [[50.0, 36.0], [50.0, 1.5]]},
                ],
            },
            "accessible_route_branch": {"type": "Polygon", "coordinates": _rect_poly(23.8, 1.5, 26.2, 10.0), "bbox": [23.8, 1.5, 26.2, 10.0], "width_m": 2.4},
            "pedestrian_crossing": {"type": "Polygon", "coordinates": _rect_poly(27.0, -8.0, 32.0, 0.0), "bbox": [27.0, -8.0, 32.0, 0.0]},
            # water_corridor intentionally omitted to test incomplete evidence propagation
            "electrical_corridor": {"type": "Polygon", "coordinates": _rect_poly(36.0, -6.0, 40.0, 10.0), "bbox": [36.0, -6.0, 40.0, 10.0]},
            "emergency_corridor": {"type": "Polygon", "coordinates": _rect_poly(42.0, 0.0, 48.0, 36.0), "bbox": [42.0, 0.0, 48.0, 36.0], "min_clear_width_m": 6.0},
            "driveway": make_driveway_geometry(center_x, width_m),
        }

    return {
        "project_id": "PLT-DXB-PRJC-003",
        "name": "Al Quoz Community Annex C (Incomplete Evidence)",
        "drawing_id": "C-100",
        "plot_width_m": 50.0,
        "plot_depth_m": 40.0,
        "revisions": [
            {"id": "A", "parent": None, "stated_description": "Initial concept A.", "site_geometry": _geom_c(10.0)},
            {"id": "B", "parent": "A", "stated_description": "Updated concept B.", "site_geometry": _geom_c(12.0)},
            {"id": "P03", "parent": "B", "stated_description": "Permit issue P03.", "site_geometry": _geom_c(38.0)},
        ],
    }
