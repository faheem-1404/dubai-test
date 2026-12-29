"""Plotline M14.1 + M15 — Actual Al Safa PDF Round-Trip, Activation Guard & Dynamic Approval DNA Suite.

Tests items A-U through real FastAPI production endpoints and isolated temporary SQLite databases.
Zero real external HTTP calls or genuine credentials.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.pdf_vector_extractor import extract_vector_pdf_geometry
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID
from tests.test_pdf_vector_ingestion import make_independent_site_pdf


def _make_multipage_pdf(single_page_bytes: bytes) -> bytes:
    """Append a second notes page to an existing vector PDF."""
    src = pymupdf.open(stream=single_page_bytes, filetype="pdf")
    p2 = src.new_page(width=842, height=595)
    p2.insert_text((40, 60), "Page 2 — Engineering Notes & General Specifications")
    out = src.tobytes()
    src.close()
    return out


class M141PdfReliabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.app = app_module.create_app(data_dir=self.data_dir)
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def _get_seeded_al_safa_pdf_bytes(self, rev_id: str) -> bytes:
        self.client.post("/api/v2/demo/ensure")
        conn = sqlite3.connect(self.data_dir / "plotline.sqlite3")
        try:
            row = conn.execute(
                "SELECT file_path FROM v2_documents WHERE project_id=? AND drawing_id='A-101' AND revision_id=?",
                (PROJECT_ID, rev_id),
            ).fetchone()
            self.assertIsNotNone(row, f"Missing seeded A-101 PDF for {rev_id}")
            return Path(row[0]).read_bytes()
        finally:
            conn.close()

    def test_a_to_h_actual_al_safa_pdf_round_trip_and_alternatives(self) -> None:
        r6_bytes = self._get_seeded_al_safa_pdf_bytes("REV-06")
        r7_bytes = self._get_seeded_al_safa_pdf_bytes("REV-07")
        r8_bytes = self._get_seeded_al_safa_pdf_bytes("REV-08")

        proj = self.client.post("/api/v2/projects/custom", json={"name": "Al Safa Round-Trip Check"}).json()
        pid = proj["id"]

        # Upload with deliberately misleading filenames to prove zero filename reliance
        u6 = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("renamed_sheet_alpha.pdf", r6_bytes, "application/pdf")}).json()
        u7 = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("renamed_sheet_beta.pdf", r7_bytes, "application/pdf")}).json()
        u8 = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("renamed_sheet_gamma.pdf", r8_bytes, "application/pdf")}).json()

        # Exact plot dimensions & absolute driveway coordinates
        for lbl, u, exp_x in (("REV-06", u6, 9.0), ("REV-07", u7, 35.0), ("REV-08", u8, 17.0)):
            pb = u["site_geometry"]["plot_boundary"]["bbox"]
            self.assertAlmostEqual(pb[2] - pb[0], 60.0, delta=0.5, msg=f"{lbl} plot width wrong: {pb}")
            self.assertAlmostEqual(pb[3] - pb[1], 45.0, delta=0.5, msg=f"{lbl} plot depth wrong: {pb}")
            self.assertAlmostEqual(u["site_geometry"]["driveway"]["center_x_m"], exp_x, delta=0.5, msg=f"{lbl} driveway x wrong")
            self.assertAlmostEqual(u["site_geometry"]["driveway"]["width_m"], 6.0, delta=0.4, msg=f"{lbl} driveway w wrong")
            # L & M: No fabricated pedestrian_route_main width; derived entrance explicitly marked
            self.assertIsNone(u["site_geometry"]["pedestrian_route_main"]["width_m"])
            self.assertEqual(u["site_geometry"]["pedestrian_route_main"]["width_evidence_source"], "unknown")
            self.assertEqual(u["site_geometry"]["pedestrian_entrance"]["evidence_source"], "derived_from_accessible_route_branch")
            self.assertFalse(u["site_geometry"]["pedestrian_entrance"]["documented"])
            # R: More than 12 vector objects returned cleanly without truncation
            self.assertGreater(len(u["vector_objects"]), 12)

        # Commit REV-06 baseline & REV-07 revised through production API
        c6 = self.client.post(f"/api/v2/projects/{pid}/pdf/commit-revision", json={"upload_id": u6["upload_id"], "revision_code": "R06", "stated_description": "Coordinated baseline."})
        self.assertEqual(c6.status_code, 201, c6.text)
        c7 = self.client.post(f"/api/v2/projects/{pid}/pdf/commit-revision", json={"upload_id": u7["upload_id"], "revision_code": "R07", "stated_description": "Minor internal bedroom modification."})
        self.assertEqual(c7.status_code, 201, c7.text)

        # Change detection: 26m undeclared relocation
        chg = self.client.get(f"/api/v2/projects/{pid}/changes").json()
        self.assertTrue(chg["has_undeclared_changes"])
        dv = next(c for c in chg["changes"] if c["element_type"] == "driveway")
        self.assertFalse(dv["declared"])
        self.assertAlmostEqual(dv["delta_m"], 26.0, delta=0.6)

        # Community impact overlaps from extracted PDF geometry
        imp = self.client.get(f"/api/v2/projects/{pid}/community-impact").json()
        doms = {d["domain"]: d for d in imp["domains"]}
        self.assertAlmostEqual(doms["pedestrian_connectivity"]["metrics"]["pedestrian_crossing_overlap_sqm"], 2.0, delta=0.2)
        self.assertAlmostEqual(doms["public_utilities"]["metrics"]["water_corridor_overlap_sqm"], 56.0, delta=0.5)
        self.assertEqual(doms["accessibility"]["status"], "confirmed_geometric_inconsistency")
        self.assertEqual(doms["emergency_access"]["status"], "no_identified_issue")

        # Alternative generation from real extracted REV-07 geometry
        alts = generate_alternatives(u7["site_geometry"], 17.0, 6.0)
        self.assertEqual(alts["total_positions_evaluated"], 132)
        self.assertEqual(alts["feasible_count"], 20)

    def test_i_j_k_activation_guards_and_duplicate_role_rejection(self) -> None:
        proj = self.client.post("/api/v2/projects/custom", json={"name": "Guard Check Site"}).json()
        pid = proj["id"]

        # Uncalibrated PDF cannot become active even with confirmed_by_engineer=True
        pdf_uncal = make_independent_site_pdf(include_scale_bar=False, include_plot_size_text=False)
        u_unc = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("uncal.pdf", pdf_uncal, "application/pdf")}).json()
        c_unc = self.client.post(
            f"/api/v2/projects/{pid}/pdf/commit-revision",
            json={"upload_id": u_unc["upload_id"], "revision_code": "BAD1", "confirmed_by_engineer": True},
        )
        self.assertEqual(c_unc.status_code, 422)

        # Ambiguous driveway PDF cannot be activated without explicit role override
        pdf_amb = make_independent_site_pdf(ambiguous_driveway=True)
        u_amb = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("amb.pdf", pdf_amb, "application/pdf")}).json()
        self.assertIn("driveway", u_amb["critical_ambiguities"])
        c_amb = self.client.post(
            f"/api/v2/projects/{pid}/pdf/commit-revision",
            json={"upload_id": u_amb["upload_id"], "revision_code": "AMB1", "confirmed_by_engineer": True},
        )
        self.assertEqual(c_amb.status_code, 422)

        # Duplicate singleton role override rejected with HTTP 422
        c_dup = self.client.post(
            f"/api/v2/projects/{pid}/pdf/commit-revision",
            json={"upload_id": u_amb["upload_id"], "revision_code": "DUP1", "role_overrides": {"VEC-001": "driveway", "VEC-002": "driveway"}},
        )
        self.assertEqual(c_dup.status_code, 422)

        # Explicit engineer override resolving the ambiguous driveway succeeds
        amb_id = next(o["object_id"] for o in u_amb["vector_objects"] if o["assigned_role"] == "driveway" and o["confidence"] == "ambiguous")
        c_ok = self.client.post(
            f"/api/v2/projects/{pid}/pdf/commit-revision",
            json={"upload_id": u_amb["upload_id"], "revision_code": "FIX1", "confirmed_by_engineer": True, "role_overrides": {amb_id: "driveway"}},
        )
        self.assertEqual(c_ok.status_code, 201, c_ok.text)
        self.assertEqual(c_ok.json()["input_mode"], "engineer_confirmed_geometry")

    def test_n_o_p_q_pdf_text_multipage_and_dynamic_approval_dna(self) -> None:
        # N & O: Actual extracted PDF text & multi-page page_count persisted in SQLite
        proj = self.client.post("/api/v2/projects/custom", json={"name": "MultiPage Evidence Site"}).json()
        pid = proj["id"]
        mp_bytes = _make_multipage_pdf(make_independent_site_pdf(driveway_cx_m=15.0))
        u_mp = self.client.post(f"/api/v2/projects/{pid}/pdf/extract", files={"file": ("mp.pdf", mp_bytes, "application/pdf")}).json()
        self.assertEqual(u_mp["page_count"], 2)
        self.assertTrue(u_mp["has_text"])
        c_mp = self.client.post(f"/api/v2/projects/{pid}/pdf/commit-revision", json={"upload_id": u_mp["upload_id"], "revision_code": "MP1"})
        self.assertEqual(c_mp.status_code, 201, c_mp.text)

        conn = sqlite3.connect(self.data_dir / "plotline.sqlite3")
        try:
            doc_row = conn.execute(
                "SELECT page_count, has_text, extracted_text FROM v2_documents WHERE project_id=? AND revision_id='MP1'",
                (pid,),
            ).fetchone()
            self.assertEqual(doc_row[0], 2)
            self.assertEqual(doc_row[1], 1)
            pages = json.loads(doc_row[2])
            self.assertEqual(len(pages), 2)
            self.assertIn("Independent Site Plan", pages[0])
            self.assertIn("Page 2", pages[1])
        finally:
            conn.close()

        # Q: Custom project without historical correspondence has has_historical_correspondence=False and empty dependency_paths
        dna_custom = self.client.get(f"/api/v2/projects/{pid}/approval-dna").json()
        self.assertFalse(dna_custom["has_historical_correspondence"])
        self.assertEqual(dna_custom["dependency_paths"], [])

        # P: Al Safa has real dynamic dependency_paths linked to source documents
        self.client.post("/api/v2/demo/ensure")
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        dna_safa = self.client.get(f"/api/v2/projects/{PROJECT_ID}/approval-dna").json()
        self.assertTrue(dna_safa["has_historical_correspondence"])
        self.assertGreater(len(dna_safa["dependency_paths"]), 0)
        self.assertTrue(all("source_document_name" in dp and "relationship_type" in dp for dp in dna_safa["dependency_paths"]))


if __name__ == "__main__":
    unittest.main()
