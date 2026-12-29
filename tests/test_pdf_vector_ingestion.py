"""Plotline M14 — Supported Vector PDF Ingestion & Calibration Test Suite.

Covers all 17 required vector PDF scenarios using isolated temporary directories and an
independent PyMuPDF drawing generator (NOT calling synthetic_project._render_vector_pdf).
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.change_detector import compare_site_geometries
from backend.pdf_vector_extractor import extract_vector_pdf_geometry
from backend.reverse_design import generate_alternatives


def make_independent_site_pdf(
    *,
    plot_w_m: float = 60.0,
    plot_d_m: float = 45.0,
    driveway_cx_m: float = 14.0,
    driveway_w_m: float = 6.0,
    origin_x_pt: float = 80.0,
    origin_y_pt: float = 480.0,
    scale_pt_per_m: float = 7.5,
    scale_bar_m: float = 10.0,
    include_scale_bar: bool = True,
    include_crossing: bool = True,
    include_water: bool = True,
    include_plot_size_text: bool = True,
    driveway_label: str = "DRIVEWAY",
    revision_note: str = "Baseline coordinated layout.",
    ambiguous_driveway: bool = False,
) -> bytes:
    """Independent vector site-plan PDF generator (separate from synthetic_project._render_vector_pdf)."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)

    def to_pt(x_m: float, y_m: float) -> tuple[float, float]:
        return origin_x_pt + x_m * scale_pt_per_m, origin_y_pt - y_m * scale_pt_per_m

    def draw_box(x1: float, y1: float, x2: float, y2: float, color=(0.1, 0.1, 0.1), fill=None, width: float = 1.0, label: str = ""):
        p1 = to_pt(x1, y2)
        p2 = to_pt(x2, y1)
        page.draw_rect(pymupdf.Rect(p1[0], p1[1], p2[0], p2[1]), color=color, fill=fill, width=width)
        if label:
            page.insert_text((p1[0] + 3, (p1[1] + p2[1]) / 2 + 2), label, fontsize=6.5, color=color)

    page.insert_text((36, 40), "Independent Site Plan", fontsize=12)
    page.insert_text((36, 56), f"Revision note: {revision_note}", fontsize=8.5)
    if include_plot_size_text:
        page.insert_text((36, 70), f"Plot Size: {plot_w_m:g} m x {plot_d_m:g} m", fontsize=8.0)

    # Road frontage south of plot
    draw_box(0, -10, plot_w_m, 0, color=(0.4, 0.4, 0.4), fill=(0.9, 0.9, 0.9), width=0.6, label="PUBLIC ROAD")
    # Pavement
    draw_box(0, 0, plot_w_m, 3.5, color=(0.3, 0.5, 0.4), fill=(0.92, 0.96, 0.94), width=0.6, label="PAVEMENT")
    # Crossing
    if include_crossing:
        draw_box(28, -10, 33, 0, color=(0.2, 0.2, 0.2), fill=(0.97, 0.97, 0.97), width=0.8, label="CROSSING")
    # Water corridor
    if include_water:
        draw_box(34, -8, 39, 12, color=(0.1, 0.4, 0.75), fill=(0.86, 0.93, 0.99), width=0.9, label="WATER DN300")
    # Electrical corridor
    if plot_w_m >= 52:
        draw_box(46, -8, 50, 12, color=(0.82, 0.48, 0.08), fill=(1.0, 0.95, 0.85), width=0.9, label="11kV ELEC")
    # Emergency corridor
    if plot_w_m >= 58:
        draw_box(plot_w_m - 9.0, 0, plot_w_m - 2.0, min(42.0, plot_d_m - 3.0), color=(0.75, 0.15, 0.15), fill=(0.99, 0.9, 0.9), width=0.9, label="EMERGENCY")
    # Plot boundary (unfilled enclosing rectangle)
    draw_box(0, 0, plot_w_m, plot_d_m, color=(0.05, 0.1, 0.15), fill=None, width=1.4)
    # Building footprint
    draw_box(12, 10, min(48, plot_w_m - 12), min(38, plot_d_m - 7), color=(0.1, 0.15, 0.2), fill=(0.86, 0.9, 0.91), width=1.0, label="PROPOSED BUILDING")
    # Accessible route branch
    draw_box(24.9, 1.75, 27.1, 10.0, color=(0.05, 0.45, 0.35), fill=(0.78, 0.93, 0.88), width=0.9, label="ACCESSIBLE")
    # Main pedestrian route line
    page.draw_line(to_pt(0, 1.75), to_pt(plot_w_m, 1.75), color=(0.05, 0.45, 0.35), width=1.8)
    # Driveway
    dx1 = driveway_cx_m - driveway_w_m / 2.0
    dx2 = driveway_cx_m + driveway_w_m / 2.0
    if ambiguous_driveway:
        draw_box(dx1, -2.0, dx2, 14.0, color=(0.4, 0.4, 0.4), fill=(0.9, 0.9, 0.9), width=0.9, label="DRIVEWAY WATER")
    else:
        draw_box(dx1, -2.0, dx2, 14.0, color=(0.45, 0.2, 0.65), fill=(0.91, 0.84, 0.97), width=1.2, label=driveway_label)

    # Scale bar
    if include_scale_bar:
        sx, sy = 60, 540
        page.draw_line((sx, sy), (sx + scale_bar_m * scale_pt_per_m, sy), color=(0, 0, 0), width=1.5)
        page.insert_text((sx + 10, sy - 6), f"0  {scale_bar_m:g} m", fontsize=7.5)

    raw = doc.tobytes()
    doc.close()
    return raw


def make_raster_only_pdf() -> bytes:
    """Create a raster-only PDF containing an embedded image and zero site vector drawings."""
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 120), False)
    pix.clear_with(220)
    page.insert_image(pymupdf.Rect(50, 50, 550, 350), pixmap=pix)
    raw = doc.tobytes()
    doc.close()
    return raw


class PdfVectorIngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def test_01_to_04_relocation_misleading_note_width_and_unchanged(self) -> None:
        base_pdf = make_independent_site_pdf(driveway_cx_m=14.0, driveway_w_m=6.0)
        rev_moved = make_independent_site_pdf(driveway_cx_m=52.0, driveway_w_m=6.0, revision_note="Minor internal bedroom modification.")
        rev_wider = make_independent_site_pdf(driveway_cx_m=14.0, driveway_w_m=8.0, revision_note="Minor internal bedroom modification.")
        rev_same = make_independent_site_pdf(driveway_cx_m=14.0, driveway_w_m=6.0, revision_note="Typo fix in title block.")

        e_base = extract_vector_pdf_geometry(base_pdf)
        e_moved = extract_vector_pdf_geometry(rev_moved)
        e_wider = extract_vector_pdf_geometry(rev_wider)
        e_same = extract_vector_pdf_geometry(rev_same)

        self.assertTrue(e_base["calibration_confirmed"])
        self.assertAlmostEqual(e_base["site_geometry"]["driveway"]["center_x_m"], 14.0, delta=0.4)
        self.assertAlmostEqual(e_moved["site_geometry"]["driveway"]["center_x_m"], 52.0, delta=0.4)
        self.assertAlmostEqual(e_wider["site_geometry"]["driveway"]["width_m"], 8.0, delta=0.4)

        # Undeclared relocation detected
        chg_moved = compare_site_geometries("P1", "R01", "R02", e_base["site_geometry"], e_moved["site_geometry"], "Minor internal bedroom modification.")
        dv_chgs = [c for c in chg_moved["changes"] if c["element_type"] == "driveway"]
        self.assertEqual(len(dv_chgs), 1)
        self.assertFalse(dv_chgs[0]["declared"])
        self.assertEqual(dv_chgs[0]["declaration_status"], "undeclared")
        self.assertAlmostEqual(dv_chgs[0]["delta_m"], 38.0, delta=0.6)

        # Width modification detected
        chg_wider = compare_site_geometries("P1", "R01", "R03", e_base["site_geometry"], e_wider["site_geometry"], "Minor internal bedroom modification.")
        self.assertTrue(any(c["element_type"] == "driveway" for c in chg_wider["changes"]))

        # Unchanged driveway produces zero driveway changes
        chg_same = compare_site_geometries("P1", "R01", "R04", e_base["site_geometry"], e_same["site_geometry"], "Typo fix.")
        self.assertEqual([c for c in chg_same["changes"] if c["element_type"] == "driveway"], [])

    def test_05_to_09_dimensions_origins_scales_and_filename_independence(self) -> None:
        # Different plot dimensions (80x50), different origin, different scale bar (20m)
        pdf_custom = make_independent_site_pdf(
            plot_w_m=80.0, plot_d_m=50.0, driveway_cx_m=22.0, driveway_w_m=6.0,
            origin_x_pt=110.0, origin_y_pt=500.0, scale_pt_per_m=6.0, scale_bar_m=20.0,
        )
        ext = extract_vector_pdf_geometry(pdf_custom)
        self.assertTrue(ext["calibration_confirmed"])
        self.assertEqual(ext["calibration"]["calibration_method"], "detected_scale_bar_20m")
        self.assertAlmostEqual(ext["site_geometry"]["driveway"]["center_x_m"], 22.0, delta=0.4)
        self.assertAlmostEqual(ext["site_geometry"]["plot_boundary"]["bbox"][2], 80.0, delta=0.6)

        # Filename independence via API upload with completely different filenames
        proj = self.client.post("/api/v2/projects/custom", json={"name": "Independent Vector Site"}).json()
        pid = proj["id"]
        r_a = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("REV-07_FAKE_NAME.pdf", pdf_custom, "application/pdf")}).json()
        r_b = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("arbitrary_sheet_xyz.pdf", pdf_custom, "application/pdf")}).json()
        self.assertAlmostEqual(
            r_a["site_geometry"]["driveway"]["center_x_m"],
            r_b["site_geometry"]["driveway"]["center_x_m"],
            delta=0.01,
        )

    def test_10_to_15_missing_layers_ambiguous_mismatch_raster_and_malformed(self) -> None:
        # 10 & 11: Missing crossing and utility geometry stay absent (never synthesized!)
        pdf_miss = make_independent_site_pdf(include_crossing=False, include_water=False)
        ext_miss = extract_vector_pdf_geometry(pdf_miss)
        self.assertNotIn("pedestrian_crossing", ext_miss["site_geometry"])
        self.assertNotIn("water_corridor", ext_miss["site_geometry"])

        # 12: Ambiguous element identification flagged
        pdf_amb = make_independent_site_pdf(ambiguous_driveway=True)
        ext_amb = extract_vector_pdf_geometry(pdf_amb)
        self.assertTrue(len(ext_amb["ambiguous_objects"]) >= 1)

        # 13: Misaligned/incompatible coordinate references blocked
        pdf_std = make_independent_site_pdf(driveway_cx_m=14.0)
        e1 = extract_vector_pdf_geometry(pdf_std, coordinate_reference="LOCAL_PLOT_METRES")
        e2 = extract_vector_pdf_geometry(pdf_std, coordinate_reference="DLTM_SURVEY")
        cmp_bad = compare_site_geometries("P1", "R1", "R2", e1["site_geometry"], e2["site_geometry"], "note")
        self.assertEqual(cmp_bad["comparison_status"], "incompatible_calibration")

        # 14: Raster-only scanned PDF rejected cleanly with zero synthetic fallback
        ext_ras = extract_vector_pdf_geometry(make_raster_only_pdf())
        self.assertEqual(ext_ras["status"], "unsupported_raster_or_empty")
        self.assertEqual(ext_ras["input_mode"], "unsupported_manual_review")
        self.assertIsNone(ext_ras["site_geometry"])

        # 15: Malformed PDF rejected cleanly
        ext_bad = extract_vector_pdf_geometry(b"%PDF-1.4-CORRUPTED-NOT-REAL-BYTES-" + b"x" * 100)
        self.assertEqual(ext_bad["status"], "invalid_pdf")
        self.assertEqual(ext_bad["input_mode"], "unsupported_manual_review")
        self.assertIsNone(ext_bad["site_geometry"])

    def test_16_and_17_engineer_override_and_e2e_pdf_to_alternatives(self) -> None:
        # Uncalibrated PDF without scale bar or plot size text requires manual confirmation
        pdf_uncal = make_independent_site_pdf(include_scale_bar=False, include_plot_size_text=False, driveway_cx_m=35.0)
        ext_uncal = extract_vector_pdf_geometry(pdf_uncal)
        self.assertFalse(ext_uncal["calibration_confirmed"])
        self.assertEqual(ext_uncal["status"], "calibration_required")

        # Engineer-confirmed two-point calibration unlocks extraction with engineer_confirmed_geometry
        cal_ovr = {
            "point_a_pt": [80.0, 480.0],
            "point_b_pt": [80.0 + 10.0 * 7.5, 480.0],
            "known_distance_m": 10.0,
        }
        ext_cal = extract_vector_pdf_geometry(pdf_uncal, calibration_override=cal_ovr)
        self.assertTrue(ext_cal["calibration_confirmed"])
        self.assertEqual(ext_cal["input_mode"], "engineer_confirmed_geometry")
        self.assertAlmostEqual(ext_cal["site_geometry"]["driveway"]["center_x_m"], 35.0, delta=0.5)

        # End-to-end API upload -> commit baseline -> commit revised -> detect change -> generate alternatives
        proj = self.client.post("/api/v2/projects/custom", json={"name": "E2E Vector PDF Site"}).json()
        pid = proj["id"]
        pdf_r1 = make_independent_site_pdf(driveway_cx_m=12.0, driveway_w_m=6.0, revision_note="Baseline plan.")
        pdf_r2 = make_independent_site_pdf(driveway_cx_m=35.0, driveway_w_m=6.0, revision_note="Minor internal bedroom modification.")

        u1 = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("base.pdf", pdf_r1, "application/pdf")}).json()
        c1 = self.client.post(f"/api/v2/projects/{pid}/pdf/commit-revision", json={"upload_id": u1["upload_id"], "revision_code": "R01", "stated_description": "Baseline plan."})
        self.assertEqual(c1.status_code, 201, c1.text)
        self.assertTrue(c1.json()["is_baseline"])

        u2 = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("rev.pdf", pdf_r2, "application/pdf")}).json()
        r2_ovr = {}
        if "driveway" in (u2.get("critical_ambiguities") or []):
            amb_dv = next(o["object_id"] for o in u2["vector_objects"] if o["assigned_role"] == "driveway" and o["confidence"] == "ambiguous")
            r2_ovr[amb_dv] = "driveway"
        c2 = self.client.post(f"/api/v2/projects/{pid}/pdf/commit-revision", json={"upload_id": u2["upload_id"], "revision_code": "R02", "stated_description": "Minor internal bedroom modification.", "confirmed_by_engineer": bool(r2_ovr), "role_overrides": r2_ovr or None})
        self.assertEqual(c2.status_code, 201, c2.text)

        chg = self.client.get(f"/api/v2/projects/{pid}/changes").json()
        self.assertTrue(chg["has_undeclared_changes"])
        self.assertTrue(any(c["element_type"] == "driveway" and not c["declared"] for c in chg["changes"]))

        # Reverse design runs directly on imported PDF geometry
        alts = generate_alternatives(c2.json()["community_impact"] and u2["site_geometry"], 17.0, 6.0)
        self.assertGreater(alts["total_positions_evaluated"], 0)
        self.assertTrue(len(alts["alternatives"]) >= 1)


if __name__ == "__main__":
    unittest.main()
