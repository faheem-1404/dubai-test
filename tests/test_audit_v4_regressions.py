"""Independent V4 regression tests reproducing critical V3 defects BEFORE fixes."""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.agent import run_investigation
from backend.ai_provider import interpret_authority_response_text
from backend.approval_dna import evaluate_conditions_for_revision
from backend.evidence_geometry import compute_evidence_fingerprint
from backend.migrations import migrate
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID, seed_al_safa_project


class AuditV4RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.prev_data = app_module.DATA
        app_module.DATA = Path(self.tmp.name)
        self.ctx = TestClient(app_module.app)
        self.client = self.ctx.__enter__()
        self.db_path = app_module.DATA / "plotline.sqlite3"

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        app_module.DATA = self.prev_data
        self.tmp.cleanup()

    def _diamond_site(self) -> dict:
        return {
            "units": "metres",
            "coordinate_reference": "LOCAL_PLOT_METRES",
            "plot_boundary": {
                "type": "Polygon",
                "coordinates": [[[0, 30], [30, 0], [60, 30], [30, 60], [0, 30]]],
            },
            "public_pavement": {
                "type": "Polygon",
                "coordinates": [[[0, -4], [60, -4], [60, 0], [0, 0], [0, -4]]],
            },
            "driveway": {
                "type": "Polygon",
                "coordinates": [[[27, -2], [33, -2], [33, 14], [27, 14], [27, -2]]],
                "center_x_m": 30.0,
                "width_m": 6.0,
            },
            "water_corridor": {
                "type": "Polygon",
                "coordinates": [[[5, 4], [10, 4], [10, 12], [5, 12], [5, 4]]],
            },
            "electrical_corridor": {
                "type": "Polygon",
                "coordinates": [[[50, 4], [55, 4], [55, 12], [50, 12], [50, 4]]],
            },
            "emergency_corridor": {
                "type": "Polygon",
                "coordinates": [[[46, 20], [54, 20], [54, 28], [46, 28], [46, 20]]],
            },
            "accessible_route_branch": {
                "type": "Polygon",
                "coordinates": [[[20, 42], [26, 42], [26, 50], [20, 50], [20, 42]]],
            },
            "pedestrian_entrance": {
                "type": "Point",
                "coordinates": [23.0, 50.0],
            },
            "pedestrian_route_main": {
                "type": "LineString",
                "coordinates": [[0, 0], [60, 0]],
                "width_m": 2.2,
            },
            "pedestrian_crossing": {
                "type": "Polygon",
                "coordinates": [[[28, -4], [32, -4], [32, -1], [28, -1], [28, -4]]],
            },
        }

    # --- Group 1: Reverse Design Frontage & Containment ---
    def test_diamond_plot_rejects_partially_contained_candidates(self) -> None:
        from shapely.geometry import shape

        site = self._diamond_site()
        plot_poly = shape(site["plot_boundary"])
        res = generate_alternatives(site, requested_center_x=30.0, max_candidates=3)
        for cand in res.get("alternatives", []):
            if cand.get("feasibility_status") == "feasible" or cand.get("feasible"):
                internal = cand.get("internal_footprint") or cand.get("geometry", {}).get("driveway")
                self.assertIsNotNone(internal, "Feasible candidate must carry internal footprint geometry")
                dv_poly = shape({"type": internal["type"], "coordinates": internal["coordinates"]})
                # For axis-aligned internal footprint or rotated internal footprint, >=99% must be inside plot
                inside_ratio = dv_poly.intersection(plot_poly).area / max(dv_poly.area, 1e-6)
                self.assertGreaterEqual(inside_ratio, 0.99, f"Candidate {cand.get('label')} only {inside_ratio:.2%} inside diamond plot")

    def test_empty_water_corridor_blocks_feasible_alternatives(self) -> None:
        site = self._diamond_site()
        site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [0, 45], [0, 0]]]}
        site["water_corridor"] = {"type": "Polygon", "coordinates": []}
        res = generate_alternatives(site, requested_center_x=17.0, max_candidates=3)
        self.assertEqual(res["feasible_count"], 0)

    def test_missing_units_or_crs_blocks_feasible_alternatives(self) -> None:
        site = self._diamond_site()
        site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [0, 45], [0, 0]]]}
        site.pop("units", None)
        site.pop("coordinate_reference", None)
        res = generate_alternatives(site, requested_center_x=17.0, max_candidates=3)
        self.assertEqual(res["feasible_count"], 0)

    # --- Group 2: Authority Response & Resolution Eligibility ---
    def test_wrong_drawing_z999_rejected_for_a101_accessibility_finding(self) -> None:
        # Activate REV-07 so findings are persisted in plotline.sqlite3
        r_act = self.client.post("/api/v2/projects/PLT-DXB-ASR-001/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
        self.assertEqual(r_act.status_code, 200)
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            row = db.execute(
                "SELECT id, payload FROM v2_findings WHERE project_id='PLT-DXB-ASR-001' LIMIT 1"
            ).fetchone()
            self.assertIsNotNone(row)
            fid = row[0]
            f_disc = json.loads(row[1]).get("discipline", "accessibility")

        r = self.client.post(
            "/api/v2/projects/PLT-DXB-ASR-001/responses",
            json={
                "target_finding_id": fid,
                "title": "Unrelated drawing letter",
                "issuing_discipline": f_disc,
                "response_text": "Drawing Z-999 revision REV-07 is approved.",
                "scenario_preset": "custom",
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        resp_id = r.json()["id"]

        confirm = self.client.patch(
            f"/api/v2/projects/PLT-DXB-ASR-001/findings/{fid}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "confirmed": True,
                "linked_response_id": resp_id,
                "engineer_note": "Attempting resolution using wrong drawing Z-999.",
            },
        )
        self.assertEqual(confirm.status_code, 422, f"Wrong drawing Z-999 should be rejected, got {confirm.status_code}: {confirm.text}")

    def test_bare_if_clause_is_conditional(self) -> None:
        res = interpret_authority_response_text(
            "Drawing A-101 revision REV-07 is approved if the curb is relocated.",
            issuing_discipline="roads",
            active_revision_code="REV-07",
            target_finding_discipline="roads",
        )
        self.assertEqual(res["classification"], "conditional_response")
        self.assertNotEqual(res["recommended_state"], "awaiting_engineer_confirmation")

    def test_scope_exclusive_irrigation_not_complete(self) -> None:
        res = interpret_authority_response_text(
            "Drawing A-101 revision REV-07 is approved. This letter covers irrigation systems exclusively.",
            issuing_discipline="roads",
            active_revision_code="REV-07",
            target_finding_discipline="roads",
        )
        self.assertNotEqual(res["classification"], "complete_response")
        self.assertNotEqual(res["recommended_state"], "awaiting_engineer_confirmation")

    # --- Group 3: LLM Output Reconciliation ---
    def test_mocked_llm_negative_reconciles_all_dependent_fields(self) -> None:
        mock_llm = {
            "ok": True,
            "provider": "gemini",
            "model": "gemini-2.0-flash",
            "provider_status": "inference_succeeded",
            "text": json.dumps({"classification": "negative_response", "reasoning": "Text implies rejection."}),
            "token_usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            "latency_ms": 12.0,
            "error_reason": None,
        }
        with patch.dict(os.environ, {"PLOTLINE_AI_PROVIDER": "gemini", "PLOTLINE_API_KEY": "test-key-not-real", "PLOTLINE_ENABLE_MODEL_ASSIST": "1"}):
            with patch("backend.ai_provider._invoke_llm", return_value=mock_llm):
                res = interpret_authority_response_text(
                    "Drawing A-101 revision REV-07 is approved.",
                    issuing_discipline="roads",
                    active_revision_code="REV-07",
                    target_finding_discipline="roads",
                    use_llm=True,
                )
        self.assertEqual(res["classification"], "negative_response")
        self.assertNotEqual(res["recommended_state"], "awaiting_engineer_confirmation")
        self.assertNotIn("clear affirmative", res["explanation"].lower())
        self.assertNotEqual(res["evidence_sufficiency"], "sufficient_for_human_review")

    # --- Group 4: Agent Parameter Propagation & Empty Geometry Stopping ---
    def test_agent_propagates_requested_width_to_rank_tool(self) -> None:
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            run = run_investigation(db, "PLT-DXB-ASR-001", "REV-07", "Find an alternative driveway at x=42 m width 8 m")
        rank_steps = [s for s in run["steps"] if s["tool"] == "rank_design_alternatives"]
        self.assertTrue(rank_steps, "Expected rank_design_alternatives step")
        args = rank_steps[0]["validated_arguments"]
        self.assertEqual(args.get("requested_width_m"), 8.0, f"Expected requested_width_m=8.0 passed to rank tool, got {args}")

    def test_agent_empty_geometry_stops_with_insufficient_evidence(self) -> None:
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                """INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, site_geometry, is_baseline, is_active, lifecycle_state, created_at)
                   VALUES ('REV-EMPTY', 'PLT-DXB-ASR-001', 'REV-EMPTY', 'Empty geometry', 'Empty', 'REV-07', '{}', 0, 0, 'superseded', '2026-01-01T00:00:00Z')"""
            )
            run = run_investigation(db, "PLT-DXB-ASR-001", "REV-EMPTY", "Find alternative driveway positions")
        self.assertEqual(run["stopping_reason"], "insufficient_evidence", f"Got {run['stopping_reason']}")

    # --- Group 5: Approval DNA Typed Properties & Geometry Fingerprinting ---
    def test_accessible_route_minimum_width_uses_route_not_driveway(self) -> None:
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            cols = [r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()]
            if "property_key" not in cols:
                self.fail("v2_conditions missing property_key column for typed property binding")
            db.execute(
                """INSERT INTO v2_conditions
                   (id, project_id, source_document_id, source_document_name, source_page, supporting_text,
                    condition_type, operator, expected_value, evidence_status, recorded_revision, recorded_at,
                    dependencies, reassessment_history, info_category, subject_element_type, property_key, expected_unit, verification_state)
                   VALUES ('COND-ACC-W', 'PLT-DXB-ASR-001', 'DOC-ACC', 'Accessibility spec', 1, 'Accessible route clear width >= 2.5 m',
                           'numeric_min', '>=', '2.5', 'insufficient_evidence', 'REV-06', '2026-01-01T00:00:00Z',
                           '[]', '[]', 'explicit_condition', 'accessible_route', 'accessible_route.minimum_width_m', 'metres', 'verified')"""
            )
            site = self._diamond_site()
            # Driveway is 6.0 m wide, accessible route branch is 2.2 m wide -> must FAIL (>= 2.5 m)
            site["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[[20, 40], [22.2, 40], [22.2, 50], [20, 50], [20, 40]]],
                "width_m": 2.2,
            }
            out = evaluate_conditions_for_revision(db, "PLT-DXB-ASR-001", "REV-07", site, persist=False)
        acc_c = [c for c in out["conditions"] if c["id"] == "COND-ACC-W"]
        self.assertTrue(acc_c)
        self.assertEqual(acc_c[0]["evidence_status"], "reassessment_required")

    def test_fingerprint_distinguishes_shapes_with_identical_bbox(self) -> None:
        from backend.evidence_geometry import normalize_geometry_for_fingerprint  # type: ignore

        rect = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]}
        l_shape = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 5], [5, 5], [5, 10], [0, 10], [0, 0]]]}
        fp1 = compute_evidence_fingerprint({"g": normalize_geometry_for_fingerprint(rect)})
        fp2 = compute_evidence_fingerprint({"g": normalize_geometry_for_fingerprint(l_shape)})
        self.assertNotEqual(fp1, fp2)

    # --- Additional V4 Geometry & Custom Project Tests ---
    def test_angled_frontage_rotated_candidate_containment(self) -> None:
        from backend.independent_verifier import verify_candidate_geometry_independently

        site = self._diamond_site()
        site["permitted_frontages"] = [
            {"id": "FRT-SW", "associated_road": "Angled Road", "geometry": {"type": "LineString", "coordinates": [[0, 30], [30, 0]]}, "setback_m": 1.0}
        ]
        # Clear far-side obstacles so rotated candidates fit cleanly inside diamond plot
        site["public_pavement"] = {"type": "Polygon", "coordinates": [[[-4, 26], [26, -4], [30, 0], [0, 30], [-4, 26]]]}
        site["pedestrian_route_main"] = {"type": "LineString", "coordinates": [[28, -1], [28, 0], [23, 42]], "width_m": 2.2}
        res = generate_alternatives(site, requested_center_x=15.0, width_m=6.0, max_candidates=3)
        self.assertGreaterEqual(res["feasible_count"], 1, f"Expected angled frontage feasible candidate, got {res.get('explanation')}")
        for cand in res["alternatives"]:
            vr = verify_candidate_geometry_independently(site, cand)
            self.assertTrue(vr["verified_feasible"], f"Independent verifier rejected candidate: {vr['violations']}")
            self.assertGreaterEqual(vr["internal_containment_ratio"], 0.99)

    def test_concave_plot_and_internal_exclusion_rejected(self) -> None:
        site = self._diamond_site()
        # L-shaped plot with cutout on bottom-left; permitted frontage spans south edge
        site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [30, 45], [30, 20], [0, 20], [0, 0]]]}
        site["public_pavement"] = {"type": "Polygon", "coordinates": [[[0, -4], [60, -4], [60, 0], [0, 0], [0, -4]]]}
        site["internal_exclusions"] = [{"type": "Polygon", "coordinates": [[[10, 0], [45, 0], [45, 16], [10, 16], [10, 0]]]}]
        res = generate_alternatives(site, requested_center_x=25.0, width_m=6.0, max_candidates=3)
        for cand in res["alternatives"]:
            cx = cand["driveway_center_x_m"]
            self.assertTrue(cx + 3.0 <= 10.0 or cx - 3.0 >= 45.0, f"Candidate at x={cx} overlaps internal exclusion [10,45]")

    def test_missing_frontage_requires_manual_selection(self) -> None:
        site = self._diamond_site()
        site.pop("public_pavement", None)
        site.pop("permitted_frontages", None)
        res = generate_alternatives(site, requested_center_x=30.0, width_m=6.0, max_candidates=3)
        self.assertEqual(res["feasible_count"], 0)
        self.assertEqual(res["frontage_status"], "manual_frontage_selection_required")

    def test_custom_project_setup_required_and_template_endpoint(self) -> None:
        tpl = self.client.get("/api/v2/templates/custom-project")
        self.assertEqual(tpl.status_code, 200)
        tpl_data = tpl.json()
        self.assertIn("site_geometry", tpl_data)
        self.assertNotIn("Al Safa", tpl_data["name"])

        created = self.client.post("/api/v2/projects/custom", json={"name": "Al Quoz Test Hub", "location": "Al Quoz"})
        self.assertEqual(created.status_code, 201)
        pid = created.json()["id"]
        self.assertEqual(created.json()["setup_status"], "setup_required")

        proj_before = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(proj_before["project"]["setup_status"], "setup_required")
        self.assertEqual(proj_before["revisions"], [])

        up = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={
                "revision_code": "A01",
                "stated_description": "First valid site geometry upload.",
                "input_mode": "imported_structured_geometry",
                "site_geometry": tpl_data["site_geometry"],
            },
        )
        self.assertEqual(up.status_code, 201, up.text)
        self.assertTrue(up.json()["is_baseline"])
        proj_after = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(proj_after["project"]["setup_status"], "ready")


if __name__ == "__main__":
    unittest.main()
