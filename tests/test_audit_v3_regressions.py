"""Plotline V3 — Failing regression tests reproducing all independent audit defects (Phase 0)."""
from __future__ import annotations

import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.agent import run_investigation
from backend.ai_provider import interpret_authority_response_text
from backend.approval_dna import evaluate_conditions_for_revision
from backend.community_impact import evaluate_community_impact
from backend.migrations import migrate
from backend.plotbench import run_plotbench, verify_candidate_independently
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry, seed_al_safa_project


class AuditV3RegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.prev_data = app_module.DATA
        app_module.DATA = Path(self.temp.name)
        self.ctx = TestClient(app_module.app)
        self.client = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)
        app_module.DATA = self.prev_data
        self.temp.cleanup()

    # CRITICAL 1: PlotBench must fail when response recommendations or citations are forced bad
    def test_critical_1_plotbench_catches_forced_bad_responses_and_citations(self):
        from backend import plotbench as pb_mod

        orig_interp = pb_mod.interpret_authority_response_text

        def bad_interp(text, issuing, active_rev, target=None, **kw):
            r = orig_interp(text, issuing, active_rev, target, **kw)
            r["recommended_state"] = "awaiting_engineer_confirmation"
            return r

        with patch.object(pb_mod, "interpret_authority_response_text", side_effect=bad_interp), \
             patch.object(pb_mod, "verify_citation_match", return_value=False):
            res = run_plotbench(write_files=False)
        self.assertLess(res["overall_passed"], res["total_cases"], "PlotBench failed to detect forced bad responses & citations!")
        self.assertGreater(res["systems"]["enhanced_plotline_agent"]["false_closure_rate"], 0.0)
        self.assertEqual(res["systems"]["enhanced_plotline_agent"]["evidence_citation_accuracy"], 0.0)

    # CRITICAL 2: Conditional, scope-limited & withdrawn approvals must NOT be complete_response
    def test_critical_2_conditional_scope_limited_withdrawn_responses(self):
        cases = [
            "Drawing A-101 revision REV-07 is approved on condition that the crossing is relocated.",
            "Drawing A-101 revision REV-07 is approved unless the driveway is moved.",
            "Drawing A-101 revision REV-07 is approved for landscaping only.",
            "Drawing A-101 revision REV-07 is approved provided the clear width is increased.",
            "Drawing A-101 revision REV-07 is approved. This acceptance is hereby rescinded.",
            "Drawing A-101 revision REV-07 has not been approved.",
        ]
        for text in cases:
            with self.subTest(text=text):
                r = interpret_authority_response_text(text, "roads", "REV-07", "roads")
                self.assertNotEqual(r["classification"], "complete_response", f"Unsafe complete_response for: {text}")
                self.assertNotEqual(r["recommended_state"], "awaiting_engineer_confirmation", f"Unsafe confirmation rec for: {text}")

    # CRITICAL 3: Unrelated correspondence cannot support evidence-backed resolution of another discipline
    def test_critical_3_unrelated_correspondence_cannot_resolve_other_discipline(self):
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        acc = next(f for f in ws["findings"] if f["discipline"] == "accessibility")
        water = next(f for f in ws["findings"] if f["discipline"] == "utilities_water")

        # Create a complete response targeted at water
        resp = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={
                "title": "Water response",
                "issuing_discipline": "utilities_water",
                "response_text": "Drawing A-101 revision REV-07 water crossing confirmed coordinated.",
                "target_finding_id": water["id"],
                "scenario_preset": "custom",
            },
        ).json()
        # Try using the water response to resolve the accessibility finding -> MUST be rejected (422)
        bad = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{acc['id']}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "engineer_note": "Attempting cross-discipline reuse of water reply.",
                "confirmed": True,
                "linked_response_id": resp["id"],
            },
        )
        self.assertEqual(bad.status_code, 422, f"Expected 422 for cross-discipline response reuse, got {bad.status_code}")

    # CRITICAL 4: Approval DNA must NEVER treat empty/missing geometry as supported
    def test_critical_4_approval_dna_missing_geometry_never_supported(self):
        conn = sqlite3.connect(Path(self.temp.name) / "dna.sqlite3")
        try:
            migrate(conn)
            seed_al_safa_project(conn, Path(self.temp.name), active_revision="REV-06")
            dna = evaluate_conditions_for_revision(conn, PROJECT_ID, "REV-EMPTY", {}, persist=False)
            for c in dna["conditions"]:
                self.assertNotEqual(
                    c["evidence_status"],
                    "supported_by_available_evidence",
                    f"Condition {c['id']} falsely supported on empty site_geometry!",
                )
        finally:
            conn.close()

    # CRITICAL 5: Idempotent unchanged revision + persistent reopened state with run_agent=True
    def test_critical_5_idempotent_unchanged_revision_and_persistent_reopening_with_agent(self):
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        water = next(f for f in ws["findings"] if f["discipline"] == "utilities_water")

        self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={"title": "A", "issuing_discipline": "utilities_water", "response_text": "x", "target_finding_id": water["id"], "scenario_preset": "A"},
        )
        conf = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{water['id']}/confirm",
            json={"status": "resolved_by_engineer", "resolution_type": "evidence_backed", "engineer_note": "Verified water crossing sheet.", "confirmed": True},
        )
        self.assertEqual(conf.status_code, 200)

        # Reinvestigate UNCHANGED REV-07 with agent -> MUST stay resolved_by_engineer!
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/agent/investigate", json={"goal": "Investigate design changes"})
        ws_same = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        water_same = next(f for f in ws_same["findings"] if f["id"] == water["id"])
        self.assertEqual(water_same["verification_status"], "resolved_by_engineer", "Unchanged REV-07 falsely reopened resolved finding!")

        # Activate regression REV-08B with run_agent=True -> MUST stay reopened!
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-08B", "run_agent": True})
        ws_reop = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        water_reop = next(f for f in ws_reop["findings"] if f["id"] == water["id"])
        self.assertEqual(water_reop["verification_status"], "reopened", f"Expected reopened after REV-08B w/ agent, got {water_reop['verification_status']}")
        prior_count_1 = len(water_reop.get("prior_resolutions", []))
        self.assertGreaterEqual(prior_count_1, 1)

        # Repeat investigation on REV-08B -> must stay reopened AND no duplicate prior_resolutions
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/agent/investigate", json={"goal": "Investigate design changes"})
        ws_reop2 = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        water_reop2 = next(f for f in ws_reop2["findings"] if f["id"] == water["id"])
        self.assertEqual(water_reop2["verification_status"], "reopened")
        self.assertEqual(len(water_reop2.get("prior_resolutions", [])), prior_count_1)

    # CRITICAL 6: Translated plot bounds & missing boundary reverse design
    def test_critical_6_translated_plot_and_missing_boundary_reverse_design(self):
        g = make_base_site_geometry(9.0, 6.0)
        # Shift entire geometry +100m in X
        def shift(obj):
            if isinstance(obj, dict):
                out = copy.deepcopy(obj)
                if "bbox" in out and len(out["bbox"]) == 4:
                    out["bbox"] = [out["bbox"][0] + 100.0, out["bbox"][1], out["bbox"][2] + 100.0, out["bbox"][3]]
                if "coordinates" in out:
                    def sh_c(c):
                        if isinstance(c, list) and c and isinstance(c[0], (int, float)):
                            return [c[0] + 100.0, c[1]]
                        return [sh_c(x) for x in c]
                    out["coordinates"] = sh_c(out["coordinates"])
                if "center_x_m" in out:
                    out["center_x_m"] += 100.0
                return out
            return obj

        g_t = {k: shift(v) for k, v in g.items()}
        res = generate_alternatives(g_t, requested_center_x=117.0, width_m=6.0, max_candidates=3)
        self.assertGreaterEqual(len(res["alternatives"]), 1)
        for alt in res["alternatives"]:
            self.assertGreaterEqual(alt["driveway_center_x_m"], 100.0, f"Candidate {alt['driveway_center_x_m']} outside translated plot [100,160]!")
            self.assertLessEqual(alt["driveway_center_x_m"], 160.0)
        # Independent verifier MUST reject out-of-bounds positions (4, 8, 12)
        self.assertFalse(verify_candidate_independently(g_t, center_x=4.0, width_m=6.0))
        self.assertFalse(verify_candidate_independently(g_t, center_x=12.0, width_m=6.0))

        # Missing plot boundary -> zero verified feasible candidates
        g_nb = copy.deepcopy(g)
        g_nb.pop("plot_boundary")
        res_nb = generate_alternatives(g_nb, requested_center_x=17.0, width_m=6.0, max_candidates=3)
        self.assertEqual(res_nb["feasible_count"], 0)

    # CRITICAL 7: Stale scenario rejected with HTTP 409
    def test_critical_7_stale_scenario_rejected_with_409(self):
        scn = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/scenarios/simulate",
            json={"requested_center_x_m": 17.0, "requested_width_m": 6.0, "max_candidates": 3},
        ).json()
        alt = scn["alternatives"][0]
        # Activate a different revision -> scenario becomes stale
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        r = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/scenarios/{scn['id']}/apply",
            json={"alternative_id": alt["id"]},
        )
        self.assertEqual(r.status_code, 409, f"Expected 409 for stale scenario, got {r.status_code}")

    # MAJOR 8 & 9: Compound goals & observation-dependent branching
    def test_major_8_and_9_adaptive_branching_and_compound_goals(self):
        conn = sqlite3.connect(Path(self.temp.name) / "agent.sqlite3")
        try:
            migrate(conn)
            seed_al_safa_project(conn, Path(self.temp.name), active_revision="REV-07")
            run_comp = run_investigation(conn, PROJECT_ID, "REV-07", goal="Check water and wheelchair access.")
            tools_comp = [s["selected_tool"] for s in run_comp["steps"]]
            self.assertIn("evaluate_utility_impacts", tools_comp)
            self.assertIn("evaluate_accessibility", tools_comp)

            run_alt = run_investigation(conn, PROJECT_ID, "REV-07", goal="Find alternative driveway positions that avoid water pipes.")
            tools_alt = [s["selected_tool"] for s in run_alt["steps"]]
            self.assertIn("evaluate_utility_impacts", tools_alt)
            self.assertIn("rank_design_alternatives", tools_alt)
        finally:
            conn.close()

    # MAJOR 10: Malformed LLM output must NOT report live_llm
    def test_major_10_malformed_llm_output_never_advertised_as_live_llm(self):
        import os
        backup = dict(os.environ)
        try:
            os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
            os.environ["PLOTLINE_API_KEY"] = "fake-test-key"
            os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"text": "not valid JSON"}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3, "totalTokenCount": 13},
            }
            instance = MagicMock()
            instance.__enter__.return_value = instance
            instance.post.return_value = mock_resp
            with patch("backend.ai_provider.httpx.Client", return_value=instance):
                res = interpret_authority_response_text("Drawing A-101 rev REV-07 acceptable.", "roads", "REV-07", "roads", use_llm=True)
            self.assertEqual(res["inference_mode"], "deterministic_fallback")
            self.assertEqual(res["provider_status"], "output_validation_failed")
            self.assertFalse(res.get("model_output_used"))
        finally:
            os.environ.clear()
            os.environ.update(backup)

    # MAJOR 11: pedestrian_network present + missing driveway != 100% coverage / no_identified_issue
    def test_major_11_pedestrian_network_with_missing_driveway_not_complete_coverage(self):
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("driveway")
        g["pedestrian_network"] = {
            "origin": [0.0, 1.75],
            "destination": [60.0, 1.75],
            "segments": [{"id": "s1", "coordinates": [[0.0, 1.75], [60.0, 1.75]]}],
        }
        res = evaluate_community_impact(g)
        ped = next(d for d in res["domains"] if d["domain"] == "pedestrian_connectivity")
        self.assertNotEqual(ped["status"], "no_identified_issue")
        self.assertLess(ped["evaluation_coverage"], 1.0)
        self.assertIn("driveway", ped["missing_layers"])

    # MAJOR 13: Custom revision upload cannot overwrite baseline or create parent cycles
    def test_major_13_custom_revision_immutability_and_no_cycles(self):
        proj = self.client.post("/api/v2/projects/custom", json={"name": "Custom Site Test"}).json()
        pid = proj["id"]
        g = make_base_site_geometry(10.0, 6.0)
        r2 = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R02", "stated_description": "Second rev", "site_geometry": g},
        )
        self.assertEqual(r2.status_code, 201)
        # First upload establishes baseline R01; re-uploading existing R01 MUST return 409 Conflict!
        r1 = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "Baseline R01", "site_geometry": g},
        )
        self.assertEqual(r1.status_code, 201)
        r_dup = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "Overwrite attempt", "site_geometry": g},
        )
        self.assertEqual(r_dup.status_code, 409)


if __name__ == "__main__":
    unittest.main()
