"""Independent V9 regression tests reproducing all 7 reported V8 audit P0 defects.

Covers:
  1. P0-1: PlotBench confusion matrix integrity (integer denominators, zero timer contamination)
  2. P0-2: Accessibility bottleneck width detection (0.4 m notch in 2.2 m corridor, holes, rotated/translated)
  3. P0-3: Accessibility genuine end-to-end graph connectivity, missing terminal handling, and unit calibration
  4. P0-4: Reverse design & independent verifier reject missing accessibility evidence (0 verified feasible)
  5. P0-5: PlotBench zero process-global monkeypatching (concurrent investigation unaffected during fault injection)
  6. P0-6: Agent domain-specific observation schemas reject valid status with invalid metrics/missing evidence
  7. P0-7: Full stale draft preview binding (draft edited after preview -> HTTP 409, persisted geometry untouched)
"""
from __future__ import annotations

import contextlib
import copy
import math
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import app as app_module
from backend import plotbench as pb_mod
from backend.agent import run_investigation
from backend.community_impact import evaluate_community_impact
from backend.independent_verifier import verify_candidate_geometry_independently
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AuditV9RegressionTests(unittest.TestCase):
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
    # P0-1: PlotBench Confusion Matrix & Integer Denominator Integrity
    # =========================================================================
    def test_plotbench_confusion_matrix_denominators_are_exact_integers_independent_of_timers(self) -> None:
        res = pb_mod.run_plotbench(write_files=False)
        denoms = res["denominators"]
        self.assertIsInstance(denoms["detection_precision"], int)
        self.assertIsInstance(denoms["detection_recall"], int)
        self.assertLessEqual(denoms["detection_precision"], res["total_cases"])
        self.assertLessEqual(denoms["detection_recall"], res["total_cases"])

        cm = res.get("detection_confusion_matrix")
        self.assertIsNotNone(cm, "Raw detection_confusion_matrix missing from PlotBench result")
        tp, fp, fn, tn = cm["tp"], cm["fp"], cm["fn"], cm["tn"]
        self.assertEqual(denoms["detection_precision"], tp + fp)
        self.assertEqual(denoms["detection_recall"], tp + fn)
        self.assertEqual(tp + fp + fn + tn, 14)

        # Direct confusion-matrix arithmetic verification (TP=4, FP=2, FN=1, TN=7)
        cm_cls = getattr(pb_mod, "DetectionConfusionMatrix", None)
        self.assertIsNotNone(cm_cls, "DetectionConfusionMatrix helper missing")
        mat = cm_cls(tp=4, fp=2, fn=1, tn=7)
        metrics = mat.compute_metrics()
        self.assertAlmostEqual(metrics["detection_precision"], 4.0 / 6.0, places=4)
        self.assertAlmostEqual(metrics["detection_recall"], 4.0 / 5.0, places=4)
        self.assertAlmostEqual(metrics["false_positive_rate"], 2.0 / 9.0, places=4)
        self.assertEqual(metrics["precision_denominator"], 6)
        self.assertEqual(metrics["recall_denominator"], 5)
        self.assertEqual(metrics["fpr_denominator"], 9)

        # Zero denominators return None (never fabricated 0.0 or 1.0)
        empty_mat = cm_cls(tp=0, fp=0, fn=0, tn=5)
        em = empty_mat.compute_metrics()
        self.assertIsNone(em["detection_precision"])
        self.assertIsNone(em["detection_recall"])

    # =========================================================================
    # P0-2: Accessibility Narrow Bottleneck Detection (0.4 m notch)
    # =========================================================================
    def test_0_4m_bottleneck_notch_never_classified_as_2_2m_accessible(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[
                [24.9, 1.75],
                [27.1, 1.75],
                [27.1, 5.0],
                [25.3, 5.0],
                [25.3, 5.16],
                [27.1, 5.16],
                [27.1, 10.0],
                [24.9, 10.0],
                [24.9, 1.75],
            ]],
        }
        imp = evaluate_community_impact(g)
        acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
        self.assertNotEqual(acc["status"], "no_identified_issue", f"0.4 m bottleneck passed as no_identified_issue: {acc}")
        self.assertIsNotNone(acc["metrics"].get("available_width_m"))
        self.assertLessEqual(acc["metrics"]["available_width_m"], 0.45, f"Expected <=0.45 m bottleneck, got {acc['metrics']}")
        self.assertNotIn("2.20 m", acc["summary"])

    def test_bottleneck_variants_rotated_translated_and_polygon_hole(self) -> None:
        base = make_base_site_geometry(9.0, 6.0)
        # 1. Parameterized narrow notches at different longitudinal positions
        for y0 in (2.3, 4.1, 7.85):
            g = copy.deepcopy(base)
            g["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[
                    [24.9, 1.75], [27.1, 1.75], [27.1, y0], [25.4, y0], [25.4, y0 + 0.12],
                    [27.1, y0 + 0.12], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75],
                ]],
            }
            acc = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            self.assertNotEqual(acc["status"], "no_identified_issue", f"Notch at y={y0} missed")
            self.assertLessEqual(acc["metrics"]["available_width_m"], 0.55)

        # 2. Polygon with an interior obstacle hole leaving 0.5 m on each side (must NOT sum 0.5+0.5=1.0 or ignore hole)
        g_hole = copy.deepcopy(base)
        g_hole["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [
                [[24.9, 1.75], [27.1, 1.75], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75]],
                [[25.4, 5.0], [26.6, 5.0], [26.6, 5.5], [25.4, 5.5], [25.4, 5.0]],
            ],
        }
        acc_h = next(d for d in evaluate_community_impact(g_hole)["domains"] if d["domain"] == "accessibility")
        self.assertNotEqual(acc_h["status"], "no_identified_issue")
        self.assertLessEqual(acc_h["metrics"]["available_width_m"], 0.6)

        # 3. Rotated 35-deg notched corridor
        cx, cy = 26.0, 5.5
        ang = math.radians(35.0)
        ca, sa = math.cos(ang), math.sin(ang)

        def _rot(x, y):
            dx, dy = x - cx, y - cy
            return [round(cx + dx * ca - dy * sa, 4), round(cy + dx * sa + dy * ca, 4)]

        raw_ring = [
            (24.9, 1.75), (27.1, 1.75), (27.1, 5.0), (25.3, 5.0),
            (25.3, 5.16), (27.1, 5.16), (27.1, 10.0), (24.9, 10.0), (24.9, 1.75),
        ]
        from backend.evidence_geometry import measure_corridor_width
        from shapely.geometry import Polygon

        rot_poly = Polygon([_rot(x, y) for x, y in raw_ring])
        w_res = measure_corridor_width(rot_poly)
        self.assertLessEqual(w_res["measured_width_m"], 0.45, f"Rotated 0.4 m notch missed: {w_res}")

    # =========================================================================
    # P0-3: Real Graph End-to-End Connectivity, Missing Entrance & Unit Calibration
    # =========================================================================
    def test_disconnected_network_components_never_end_to_end_verified(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("pedestrian_route_main", None)
        g.pop("public_pavement", None)
        g["pedestrian_network"] = {
            "origin": [26.0, 1.75],
            "destination": [33.0, 0.0],
            "segments": [
                {"coordinates": [[26.0, 1.75], [27.0, 1.75]]},
                {"coordinates": [[30.0, 0.0], [33.0, 0.0]]},
            ],
        }
        imp = evaluate_community_impact(g)
        ped = next(d for d in imp["domains"] if d["domain"] == "pedestrian_connectivity")
        acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
        self.assertEqual(ped["status"], "confirmed_geometric_inconsistency")
        self.assertNotEqual(acc["status"], "no_identified_issue", f"Disconnected network accepted by accessibility: {acc}")
        self.assertFalse(acc["metrics"]["route_continuous"])
        self.assertFalse(acc["metrics"]["end_to_end_verified"])

    def test_missing_pedestrian_entrance_and_unsupported_units_never_end_to_end_verified(self) -> None:
        # 1. Missing pedestrian_entrance -> end_to_end_verified must be False
        g_no_ent = make_base_site_geometry(9.0, 6.0)
        g_no_ent.pop("pedestrian_entrance", None)
        acc_no_ent = next(d for d in evaluate_community_impact(g_no_ent)["domains"] if d["domain"] == "accessibility")
        self.assertFalse(acc_no_ent["metrics"]["end_to_end_verified"], f"Missing entrance still marked end_to_end_verified: {acc_no_ent}")

        # 2. Units = "ft" must NEVER be treated as metres or certified 2.20 m
        g_ft = make_base_site_geometry(9.0, 6.0)
        g_ft["units"] = "ft"
        acc_ft = next(d for d in evaluate_community_impact(g_ft)["domains"] if d["domain"] == "accessibility")
        self.assertNotEqual(acc_ft["status"], "no_identified_issue", f"Feet coordinates treated as metres: {acc_ft}")
        self.assertFalse(acc_ft["metrics"]["end_to_end_verified"])

    # =========================================================================
    # P0-4: Reverse Design & Independent Verifier Reject Missing Accessibility Evidence
    # =========================================================================
    def test_missing_pedestrian_route_main_yields_zero_verified_feasible_alternatives(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("pedestrian_route_main", None)
        res = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
        self.assertEqual(res["feasible_count"], 0, f"Expected 0 verified feasible candidates without pedestrian_route_main, got {res['feasible_count']}")
        for alt in res.get("alternatives", []):
            self.assertFalse(alt["feasible"], f"Candidate marked feasible=True despite missing pedestrian_route_main: {alt}")
            v = verify_candidate_geometry_independently(g, alt)
            self.assertFalse(v["verified_feasible"], f"Independent verifier accepted candidate with missing pedestrian_route_main: {v}")

    # =========================================================================
    # P0-5: PlotBench Concurrency Isolation (Zero Process-Global Monkeypatching)
    # =========================================================================
    def test_concurrent_investigation_unaffected_during_plotbench_fault_injection(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        with self._open_db() as db_before:
            r_before = run_investigation(db_before, PROJECT_ID, "REV-07", "Check emergency access")
        self.assertEqual(r_before["stopping_reason"], "goal_satisfied")
        self.assertEqual(r_before["objective_outcomes"]["emergency"], "satisfied")

        # Run PlotBench concurrently with repeated emergency investigations in a worker thread
        stop_ev = threading.Event()
        concurrent_results: list[dict] = []

        def _worker():
            while not stop_ev.is_set():
                with self._open_db() as db_c:
                    concurrent_results.append(run_investigation(db_c, PROJECT_ID, "REV-07", "Check emergency access"))

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        try:
            pb_res = pb_mod.run_plotbench(write_files=False)
        finally:
            stop_ev.set()
            t.join(timeout=15)

        self.assertEqual(pb_res["overall_passed"], pb_res["total_cases"])
        self.assertGreaterEqual(len(concurrent_results), 1)
        for cr in concurrent_results:
            self.assertEqual(cr["stopping_reason"], "goal_satisfied", f"Concurrent investigation corrupted by PlotBench: {cr}")
            self.assertEqual(cr["objective_outcomes"]["emergency"], "satisfied")

    # =========================================================================
    # P0-6: Agent Rejects Semantically Empty Positive Observations
    # =========================================================================
    def test_semantically_empty_positive_observation_cannot_satisfy_objective(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        from backend.agent import _build_toolbox

        def _empty_pos_tb(db, pid, rid):
            tb = _build_toolbox(db, pid, rid)
            tb["evaluate_emergency_access"] = lambda: {
                "status": "no_identified_issue",
                "summary": "Cannot assess. No emergency geometry available.",
                "evidence_ids": [],
                "metrics": {"clear_width_m": "unknown"},
            }
            return tb

        with self._open_db() as db:
            res = run_investigation(db, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_empty_pos_tb)

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"Semantically empty positive observation satisfied goal: {res}")
        self.assertEqual(res["objective_outcomes"]["emergency"], "failed")

    # =========================================================================
    # P0-7: Full Draft Preview Binding (Edited Draft Invalidates Preview -> HTTP 409)
    # =========================================================================
    def test_draft_edited_after_reconcile_preview_cannot_be_promoted_with_stale_fingerprint(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Stale Preview Binding"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code,
            201,
        )
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code,
            201,
        )
        g_r02 = copy.deepcopy(g_r01)
        g_r02["water_corridor"] = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0]}
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "Water shifted", "site_geometry": g_r02}).status_code,
            201,
        )

        # Request preview when D1 has driveway x=17
        prev = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()
        self.assertAlmostEqual(prev["merged_geometry"]["driveway"]["center_x_m"], 17.0, places=2)

        # Mutate D1 to driveway x=21 AFTER preview
        g_d1_mod = copy.deepcopy(g_r01)
        g_d1_mod["driveway"] = make_base_site_geometry(21.0, 6.0)["driveway"]
        self.assertEqual(
            self.client.patch(f"/api/v2/projects/{pid}/revisions/D1", json={"stated_description": "Mutated x=21", "site_geometry": g_d1_mod}).status_code,
            200,
        )

        # Promotion using old preview's active_fingerprint & draft_fingerprint MUST return HTTP 409!
        prom = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev["current_revision_id"],
                "expected_active_fingerprint": prev["current_active_fingerprint"],
                "expected_draft_fingerprint": prev["draft_fingerprint"],
            },
        )
        self.assertEqual(prom.status_code, 409, f"Expected 409 for stale draft preview, got {prom.status_code}: {prom.text}")
        # Active revision must remain R02 untouched
        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws["project"]["active_revision_id"], "R02")


if __name__ == "__main__":
    unittest.main()
