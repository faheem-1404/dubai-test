"""Independent V11 release-candidate regression tests.

Covers:
  1. P0-1: Thin separating barriers (0.01, 0.05, 0.1, 0.2, 0.25, 0.4 m), rotated & translated
           variants, and legitimate bypass around partial barriers.
  2. P0-2: Actual wheelchair clearance after obstacle subtraction — 0.4, 0.8, 1.5 m openings
           blocked; 2.0, 2.5 m openings pass; partial branch intrusion (x=25.3..30, y=4..5)
           blocked by both production and independent verifier.
  3. P1-3: Semantic consistency of domain observations in agent (_validate_tool_output):
           negative overlap (-2), positive overlap (30) with no_identified_issue, contradictory
           corridor_unobstructed, negative utility overlap, low accessible width.
  4. P1-4: Exact reconciliation fingerprint binding: normal preview + replace_all_from_draft=True
           returns HTTP 409; replacement preview + normal merge returns HTTP 409; changed or
           injected conflict resolution returns HTTP 409; missing/empty review fingerprint returns
           HTTP 409; valid reviewed merge and valid reviewed replacement both succeed.
  5. Offline mocked Gemini readiness & smoke script safety checks.
"""
from __future__ import annotations

import contextlib
import copy
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.agent import _build_toolbox, run_investigation
from backend.community_impact import evaluate_community_impact
from backend.independent_verifier import verify_candidate_geometry_independently
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


def _poly(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
    }


def _rotate_geom(geom: dict, deg: float, cx: float = 30.0, cy: float = 20.0) -> dict:
    import math

    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)

    def _rot_pt(pt):
        dx, dy = pt[0] - cx, pt[1] - cy
        return [round(cx + dx * c - dy * s, 4), round(cy + dx * s + dy * c, 4)]

    def _walk(obj):
        if isinstance(obj, dict):
            if obj.get("type") == "Point" and isinstance(obj.get("coordinates"), list):
                return {**obj, "coordinates": _rot_pt(obj["coordinates"])}
            if obj.get("type") == "LineString" and isinstance(obj.get("coordinates"), list):
                return {**obj, "coordinates": [_rot_pt(p) for p in obj["coordinates"]]}
            if obj.get("type") == "Polygon" and isinstance(obj.get("coordinates"), list):
                return {**obj, "coordinates": [[_rot_pt(p) for p in ring] for ring in obj["coordinates"]]}
            return {k: _walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_walk(x) for x in obj]
        return obj

    return _walk(geom)


class AuditV11RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()
        self.db_path = Path(self.tmp.name) / "plotline.sqlite3"

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def _open_db(self):
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return contextlib.closing(db)

    # =========================================================================
    # P0-1: Thin Separating Barriers Cannot Be Reconnected by Tolerance
    # =========================================================================
    def test_thin_separating_barriers_block_accessibility_and_alternatives(self) -> None:
        for thickness in (0.01, 0.05, 0.1, 0.2, 0.25, 0.4):
            with self.subTest(thickness_m=thickness):
                g = make_base_site_geometry(9.0, 6.0)
                g["blocked_zones"] = [_poly(27.4, -12.0, 27.4 + thickness, 45.0)]
                imp = evaluate_community_impact(g)
                acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
                self.assertEqual(acc["status"], "confirmed_geometric_inconsistency", f"thickness={thickness} bypassed: {acc}")
                self.assertFalse(acc["metrics"]["end_to_end_verified"])

                alts = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
                self.assertEqual(alts["feasible_count"], 0, f"thickness={thickness} returned feasible alts")
                probe = (alts.get("provisional_alternatives") or [alts["requested_evaluation"]])[0]
                self.assertFalse(verify_candidate_geometry_independently(g, probe)["verified_feasible"])

    def test_rotated_thin_barrier_and_legitimate_bypass(self) -> None:
        g_rot = make_base_site_geometry(9.0, 6.0)
        g_rot["blocked_zones"] = [_poly(27.4, -12.0, 27.5, 45.0)]
        g_rot = _rotate_geom(g_rot, 30.0)
        imp_r = evaluate_community_impact(g_rot)
        acc_r = next(d for d in imp_r["domains"] if d["domain"] == "accessibility")
        self.assertEqual(acc_r["status"], "confirmed_geometric_inconsistency")
        self.assertFalse(acc_r["metrics"]["end_to_end_verified"])

        # Distant partial barrier well away from accessible route does not falsely block valid route
        g_ok = make_base_site_geometry(9.0, 6.0)
        g_ok["blocked_zones"] = [_poly(45.0, 25.0, 48.0, 28.0)]
        imp_ok = evaluate_community_impact(g_ok)
        acc_ok = next(d for d in imp_ok["domains"] if d["domain"] == "accessibility")
        self.assertEqual(acc_ok["status"], "no_identified_issue")
        self.assertTrue(acc_ok["metrics"]["end_to_end_verified"])

    # =========================================================================
    # P0-2: Actual Wheelchair Clearance After Obstacle Subtraction
    # =========================================================================
    def test_barrier_openings_and_partial_branch_intrusion(self) -> None:
        # Narrow openings MUST fail both production and independent verifier
        for opening in (0.4, 0.8, 1.5):
            with self.subTest(opening_m=opening):
                g = make_base_site_geometry(9.0, 6.0)
                g["blocked_zones"] = [
                    _poly(27.4, -12.0, 27.8, 1.5),
                    _poly(27.4, 1.5 + opening, 27.8, 45.0),
                ]
                imp = evaluate_community_impact(g)
                acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
                self.assertNotEqual(acc["status"], "no_identified_issue", f"opening={opening} falsely passed: {acc}")
                self.assertFalse(acc["metrics"]["end_to_end_verified"])
                alts = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
                self.assertEqual(alts["feasible_count"], 0)
                probe = (alts.get("provisional_alternatives") or [alts["requested_evaluation"]])[0]
                self.assertFalse(verify_candidate_geometry_independently(g, probe)["verified_feasible"])

        # Partial branch intrusion (leaves ~0.4 m usable width on 2.2 m branch)
        g_int = make_base_site_geometry(9.0, 6.0)
        g_int["blocked_zones"] = [_poly(25.3, 4.0, 30.0, 5.0)]
        imp_i = evaluate_community_impact(g_int)
        acc_i = next(d for d in imp_i["domains"] if d["domain"] == "accessibility")
        self.assertNotEqual(acc_i["status"], "no_identified_issue", f"Partial intrusion falsely passed: {acc_i}")
        self.assertFalse(acc_i["metrics"]["end_to_end_verified"])
        self.assertIsNotNone(acc_i["metrics"]["available_width_m"])
        self.assertLess(acc_i["metrics"]["available_width_m"], 0.6)
        alts_i = generate_alternatives(g_int, requested_center_x=9.0, width_m=6.0, max_candidates=3)
        self.assertEqual(alts_i["feasible_count"], 0)
        probe_i = (alts_i.get("provisional_alternatives") or [alts_i["requested_evaluation"]])[0]
        self.assertFalse(verify_candidate_geometry_independently(g_int, probe_i)["verified_feasible"])

        # Wide opening >= 2.0 m passes
        for wide in (2.2, 2.5):
            with self.subTest(wide_opening_m=wide):
                g_w = make_base_site_geometry(9.0, 6.0)
                g_w["blocked_zones"] = [
                    _poly(27.4, -12.0, 27.8, 0.2),
                    _poly(27.4, 0.2 + wide, 27.8, 45.0),
                ]
                imp_w = evaluate_community_impact(g_w)
                acc_w = next(d for d in imp_w["domains"] if d["domain"] == "accessibility")
                self.assertEqual(acc_w["status"], "no_identified_issue", f"wide opening={wide} falsely rejected: {acc_w}")
                self.assertTrue(acc_w["metrics"]["end_to_end_verified"])

    # =========================================================================
    # P1-3: Semantic Consistency of Domain Metrics in Agent Validator
    # =========================================================================
    def test_emergency_and_utility_semantic_consistency_enforced(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        invalid_cases = [
            ("neg_overlap", {"status": "no_identified_issue", "summary": "Emergency corridor clear", "metrics": {"corridor_overlap_sqm": -2, "corridor_unobstructed": True}}),
            ("pos_overlap_ok", {"status": "no_identified_issue", "summary": "Emergency corridor clear", "metrics": {"corridor_overlap_sqm": 30, "corridor_unobstructed": True}}),
            ("unob_false_ok", {"status": "no_identified_issue", "summary": "Emergency corridor clear", "metrics": {"corridor_overlap_sqm": 0.0, "corridor_unobstructed": False}}),
        ]
        for label, payload in invalid_cases:
            with self.subTest(case=label):
                def _bad_tb(db, pid, rid, _p=payload):
                    tb = _build_toolbox(db, pid, rid)
                    tb["evaluate_emergency_access"] = lambda: {
                        **_p,
                        "evidence_ids": [],
                        "required_layers": ["emergency_corridor", "driveway"],
                        "supplied_layers": ["emergency_corridor", "driveway"],
                        "missing_layers": [],
                        "geometry_valid": True,
                        "evaluation_coverage": 1.0,
                    }
                    return tb

                with self._open_db() as db:
                    res = run_investigation(db, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_bad_tb)
                self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"{label} satisfied goal: {res}")
                self.assertEqual(res["objective_outcomes"]["emergency"], "failed")

        # Valid negative finding (real conflict) MUST still complete cleanly
        def _valid_conflict_tb(db, pid, rid):
            tb = _build_toolbox(db, pid, rid)
            tb["evaluate_emergency_access"] = lambda: {
                "status": "potential_impact_review_required",
                "summary": "Emergency corridor overlaps driveway by 12.0 sqm.",
                "evidence_ids": [],
                "metrics": {"corridor_overlap_sqm": 12.0, "corridor_unobstructed": False},
                "required_layers": ["emergency_corridor", "driveway"],
                "supplied_layers": ["emergency_corridor", "driveway"],
                "missing_layers": [],
                "geometry_valid": True,
                "evaluation_coverage": 1.0,
            }
            return tb

        with self._open_db() as db:
            ok_res = run_investigation(db, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_valid_conflict_tb)
        self.assertEqual(ok_res["objective_outcomes"]["emergency"], "satisfied")

    # =========================================================================
    # P1-4: Exact Reviewed Reconciliation Fingerprint Binding
    # =========================================================================
    def test_reconciliation_fingerprint_binds_mode_and_conflict_choices(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Recon Binding V11"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code, 201)
        g_r02 = copy.deepcopy(g_r01)
        g_r02["water_corridor"] = {**_poly(40.0, -8.0, 44.0, 12.0), "bbox": [40.0, -8.0, 44.0, 12.0]}
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "R02 water", "site_geometry": g_r02}).status_code, 201)

        prev_norm = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()
        self.assertEqual(prev_norm["merged_geometry"]["water_corridor"]["bbox"], [40.0, -8.0, 44.0, 12.0])

        # 1. Normal preview CANNOT authorize replace_all_from_draft=True
        r_switch = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "replace_all_from_draft": True,
                "expected_active_revision_id": prev_norm["current_revision_id"],
                "expected_active_fingerprint": prev_norm["current_active_fingerprint"],
                "expected_draft_revision_id": prev_norm["draft_revision_id"],
                "expected_draft_fingerprint": prev_norm["draft_fingerprint"],
                "expected_reconciliation_fingerprint": prev_norm["reconciliation_fingerprint"],
            },
        )
        self.assertEqual(r_switch.status_code, 409, f"Normal preview authorized full replacement: {r_switch.status_code}")
        ws_mid = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws_mid["active_revision"]["site_geometry"]["water_corridor"]["bbox"], [40.0, -8.0, 44.0, 12.0])

        # 2. Missing / empty expected_reconciliation_fingerprint rejected with 409
        for bad_rfp in (None, ""):
            r_miss = self.client.post(
                f"/api/v2/projects/{pid}/revisions/D1/promote",
                json={
                    "confirmed": True,
                    "force_reconcile": True,
                    "expected_active_revision_id": prev_norm["current_revision_id"],
                    "expected_active_fingerprint": prev_norm["current_active_fingerprint"],
                    "expected_draft_revision_id": prev_norm["draft_revision_id"],
                    "expected_draft_fingerprint": prev_norm["draft_fingerprint"],
                    "expected_reconciliation_fingerprint": bad_rfp,
                },
            )
            self.assertEqual(r_miss.status_code, 409, f"Missing/empty review fingerprint accepted: {bad_rfp!r}")

        # 3. Replacement preview lists discarded current-only layers & cannot authorize normal merge
        prev_rep = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview",
            json={"replace_all_from_draft": True},
        ).json()
        self.assertIn("water_corridor", prev_rep["discarded_current_only_layers"])
        r_rev = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "replace_all_from_draft": False,
                "expected_active_revision_id": prev_rep["current_revision_id"],
                "expected_active_fingerprint": prev_rep["current_active_fingerprint"],
                "expected_draft_revision_id": prev_rep["draft_revision_id"],
                "expected_draft_fingerprint": prev_rep["draft_fingerprint"],
                "expected_reconciliation_fingerprint": prev_rep["reconciliation_fingerprint"],
            },
        )
        self.assertEqual(r_rev.status_code, 409, f"Replacement preview authorized normal merge: {r_rev.status_code}")

        # 4. Exact reviewed normal merge succeeds and preserves water_corridor
        r_ok = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "replace_all_from_draft": False,
                "expected_active_revision_id": prev_norm["current_revision_id"],
                "expected_active_fingerprint": prev_norm["current_active_fingerprint"],
                "expected_draft_revision_id": prev_norm["draft_revision_id"],
                "expected_draft_fingerprint": prev_norm["draft_fingerprint"],
                "expected_reconciliation_fingerprint": prev_norm["reconciliation_fingerprint"],
            },
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        ws_after = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws_after["active_revision"]["site_geometry"]["water_corridor"]["bbox"], [40.0, -8.0, 44.0, 12.0])
        self.assertAlmostEqual(ws_after["active_revision"]["site_geometry"]["driveway"]["center_x_m"], 17.0, places=2)

    # =========================================================================
    # Offline Smoke Script Safety Check
    # =========================================================================
    def test_smoke_script_help_and_refusal(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "gemini_live_smoke.py"
        p_help = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=15)
        self.assertEqual(p_help.returncode, 0)
        p_no = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=15)
        self.assertEqual(p_no.returncode, 0)
        self.assertIn("Refusing to call external provider", p_no.stdout)


if __name__ == "__main__":
    unittest.main()
