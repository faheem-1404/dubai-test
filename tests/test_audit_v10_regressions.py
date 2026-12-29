"""Independent V10 regression tests reproducing all 6 reported V9 audit defects.

Covers:
  1. P0-1: Accessibility deficiencies (0.4 m notch, missing entrance, disconnected entrance) govern
           reverse design & independent verifier (0 verified feasible; provisional kept separate)
  2. P0-2: Physical barriers subtracted from walkable geometry & split into disconnected components;
           pavement cannot bridge explicitly disconnected pedestrian_network; empty {} network rejected
  3. P0-3: Authoritative domain evidence contracts in agent (water_corridor cannot satisfy emergency;
           coverage 0.01 / empty metrics cannot satisfy no_identified_issue)
  4. P0-4: Transactional BEGIN IMMEDIATE draft promotion eliminates lost-update race with concurrent PATCH
  5. P0-5: Full canonical engineering fingerprints cover nested pedestrian_network, blocked_zones, and
           metadata (width_m); stale promotion requires explicit reviewed preconditions
  6. P1-6: Malformed nested pedestrian_network coordinates return HTTP 422 (never HTTP 500)
"""
from __future__ import annotations

import contextlib
import copy
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend import revision_service as rs_mod
from backend.agent import _build_toolbox, run_investigation
from backend.community_impact import evaluate_community_impact
from backend.independent_verifier import verify_candidate_geometry_independently
from backend.reverse_design import generate_alternatives
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AuditV10RegressionTests(unittest.TestCase):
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
    # P0-1: Accessibility Deficiencies Govern Reverse Design & Independent Verifier
    # =========================================================================
    def test_0_4m_notch_missing_entrance_and_disconnected_entrance_yield_zero_verified_feasible(self) -> None:
        g_notch = make_base_site_geometry(9.0, 6.0)
        g_notch["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[
                [24.9, 1.75], [27.1, 1.75], [27.1, 5.0], [25.3, 5.0],
                [25.3, 5.16], [27.1, 5.16], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75],
            ]],
        }
        g_no_ent = make_base_site_geometry(9.0, 6.0)
        g_no_ent.pop("pedestrian_entrance", None)
        g_far_ent = make_base_site_geometry(9.0, 6.0)
        g_far_ent["pedestrian_entrance"] = {"type": "Point", "coordinates": [52.0, 38.0]}

        for label, site in (("0.4m_notch", g_notch), ("missing_entrance", g_no_ent), ("disconnected_entrance", g_far_ent)):
            with self.subTest(scenario=label):
                res = generate_alternatives(site, requested_center_x=9.0, width_m=6.0, max_candidates=3)
                self.assertEqual(res["feasible_count"], 0, f"{label}: expected 0 verified feasible, got {res['feasible_count']}")
                for alt in res.get("alternatives", []):
                    self.assertFalse(alt["feasible"], f"{label}: candidate marked feasible=True: {alt}")
                probe_cand = (res.get("provisional_alternatives") or [res["requested_evaluation"]])[0]
                ver = verify_candidate_geometry_independently(site, probe_cand)
                self.assertFalse(ver["verified_feasible"], f"{label}: independent verifier accepted candidate on deficient site: {ver}")

    # =========================================================================
    # P0-2: Physical Barriers Subtracted & Pavement Cannot Bridge Disconnected Network
    # =========================================================================
    def test_separating_barrier_cannot_be_bypassed_by_pavement(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g["blocked_zones"] = [{
            "type": "Polygon",
            "coordinates": [[[27.4, -12.0], [27.8, -12.0], [27.8, 45.0], [27.4, 45.0], [27.4, -12.0]]],
        }]
        imp = evaluate_community_impact(g)
        acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
        self.assertEqual(acc["status"], "confirmed_geometric_inconsistency", f"Separating barrier bypassed: {acc}")
        self.assertFalse(acc["metrics"]["route_continuous"])
        self.assertFalse(acc["metrics"]["end_to_end_verified"])

        alts = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
        self.assertEqual(alts["feasible_count"], 0)

    def test_disconnected_pedestrian_network_with_pavement_and_empty_network_rejected(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("pedestrian_route_main", None)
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
        self.assertNotEqual(acc["status"], "no_identified_issue", f"Pavement bridged disconnected pedestrian_network: {acc}")
        self.assertFalse(acc["metrics"]["end_to_end_verified"])

        g_empty = make_base_site_geometry(9.0, 6.0)
        g_empty.pop("pedestrian_route_main", None)
        g_empty["pedestrian_network"] = {}
        imp_e = evaluate_community_impact(g_empty)
        acc_e = next(d for d in imp_e["domains"] if d["domain"] == "accessibility")
        self.assertIn(acc_e["status"], ("insufficient_evidence", "invalid_geometry"))
        self.assertFalse(acc_e["metrics"]["end_to_end_verified"])

    # =========================================================================
    # P0-3: Authoritative Domain Evidence Contracts Reject Irrelevant Evidence
    # =========================================================================
    def test_irrelevant_supplied_layers_and_low_coverage_cannot_satisfy_emergency_objective(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        def _irrelevant_tb(db, pid, rid):
            tb = _build_toolbox(db, pid, rid)
            tb["evaluate_emergency_access"] = lambda: {
                "status": "no_identified_issue",
                "summary": "Assessment completed",
                "evidence_ids": [],
                "metrics": {},
                "required_layers": ["emergency_corridor", "driveway"],
                "supplied_layers": ["water_corridor"],
                "missing_layers": [],
                "geometry_valid": True,
                "evaluation_coverage": 0.01,
            }
            return tb

        with self._open_db() as db:
            res = run_investigation(db, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_irrelevant_tb)

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"Irrelevant evidence satisfied goal: {res}")
        self.assertEqual(res["objective_outcomes"]["emergency"], "failed")

    # =========================================================================
    # P0-4: Transactional Promotion Eliminates Lost-Update Race with Concurrent PATCH
    # =========================================================================
    def test_concurrent_patch_during_promotion_never_silently_loses_saved_edit(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Atomic Promo Race"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code, 201)
        g_r02 = copy.deepcopy(g_r01)
        g_r02["water_corridor"] = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0]}
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "R02 water", "site_geometry": g_r02}).status_code, 201)

        prev = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()

        entered_demote = threading.Event()
        allow_demote = threading.Event()
        in_tx_flags: list[bool] = []
        orig_demote = rs_mod.demote_current_active_revisions

        def _hooked_demote(db, project_id, keep_revision_id=None):
            in_tx_flags.append(bool(db.in_transaction))
            entered_demote.set()
            allow_demote.wait(timeout=3.0)
            return orig_demote(db, project_id, keep_revision_id=keep_revision_id)

        patch_status: list[int] = []

        def _run_patch():
            entered_demote.wait(timeout=3.0)
            g_mod = copy.deepcopy(g_r01)
            g_mod["driveway"] = make_base_site_geometry(21.0, 6.0)["driveway"]
            with TestClient(app_module.create_app(data_dir=Path(self.tmp.name))) as c2:
                r_p = c2.patch(f"/api/v2/projects/{pid}/revisions/D1", json={"stated_description": "Concurrent x=21", "site_geometry": g_mod})
                patch_status.append(r_p.status_code)
            allow_demote.set()

        t = threading.Thread(target=_run_patch, daemon=True)
        t.start()
        with patch.object(rs_mod, "demote_current_active_revisions", side_effect=_hooked_demote):
            r_prom = self.client.post(
                f"/api/v2/projects/{pid}/revisions/D1/promote",
                json={
                    "confirmed": True,
                    "force_reconcile": True,
                    "expected_active_revision_id": prev["current_revision_id"],
                    "expected_active_fingerprint": prev["current_active_fingerprint"],
                    "expected_draft_revision_id": prev["draft_revision_id"],
                    "expected_draft_fingerprint": prev["draft_fingerprint"],
                    "expected_reconciliation_fingerprint": prev["reconciliation_fingerprint"],
                },
            )
        allow_demote.set()
        t.join(timeout=8.0)

        self.assertTrue(in_tx_flags and in_tx_flags[0], "Promotion did not hold an active SQLite write transaction before demotion!")
        if r_prom.status_code == 200 and patch_status and patch_status[0] == 200:
            self.fail("Lost-update race: both promotion and concurrent PATCH returned HTTP 200!")

    # =========================================================================
    # P0-5: Full Fingerprints Cover Nested Networks & Width Metadata; Preconditions Required
    # =========================================================================
    def test_nested_network_and_width_metadata_changes_invalidate_preview_and_preconditions_required(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Full Fingerprint Project"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code, 201)
        g_r02 = copy.deepcopy(g_r01)
        g_r02["water_corridor"] = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0]}
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "R02 water", "site_geometry": g_r02}).status_code, 201)

        prev1 = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()

        prom_bare = self.client.post(f"/api/v2/projects/{pid}/revisions/D1/promote", json={"confirmed": True, "force_reconcile": True})
        self.assertIn(prom_bare.status_code, (409, 422), f"Bare force_reconcile without preview preconditions succeeded: {prom_bare.status_code}")

        g_d1_net = copy.deepcopy(g_d1)
        g_d1_net["pedestrian_network"] = {
            "origin": [26.0, 1.75],
            "destination": [33.0, 0.0],
            "segments": [{"coordinates": [[26.0, 1.75], [33.0, 0.0]]}],
        }
        self.assertEqual(self.client.patch(f"/api/v2/projects/{pid}/revisions/D1", json={"site_geometry": g_d1_net}).status_code, 200)
        prom_net = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev1["current_revision_id"],
                "expected_active_fingerprint": prev1["current_active_fingerprint"],
                "expected_draft_revision_id": prev1["draft_revision_id"],
                "expected_draft_fingerprint": prev1["draft_fingerprint"],
            },
        )
        self.assertEqual(prom_net.status_code, 409, f"Nested pedestrian_network edit did not invalidate preview: {prom_net.status_code}")

        prev2 = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()
        g_d1_meta = copy.deepcopy(g_d1_net)
        g_d1_meta["accessible_route_branch"]["width_m"] = 0.9
        self.assertEqual(self.client.patch(f"/api/v2/projects/{pid}/revisions/D1", json={"site_geometry": g_d1_meta}).status_code, 200)
        prom_meta_stale = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev2["current_revision_id"],
                "expected_active_fingerprint": prev2["current_active_fingerprint"],
                "expected_draft_revision_id": prev2["draft_revision_id"],
                "expected_draft_fingerprint": prev2["draft_fingerprint"],
            },
        )
        self.assertEqual(prom_meta_stale.status_code, 409, f"width_m metadata edit did not invalidate preview: {prom_meta_stale.status_code}")

        prev3 = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()
        prom_ok = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev3["current_revision_id"],
                "expected_active_fingerprint": prev3["current_active_fingerprint"],
                "expected_draft_revision_id": prev3["draft_revision_id"],
                "expected_draft_fingerprint": prev3["draft_fingerprint"],
                "expected_reconciliation_fingerprint": prev3["reconciliation_fingerprint"],
            },
        )
        self.assertEqual(prom_ok.status_code, 200, prom_ok.text)
        ws_after = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertAlmostEqual(ws_after["active_revision"]["site_geometry"]["accessible_route_branch"]["width_m"], 0.9, places=2)
        self.assertEqual(ws_after["active_revision"]["site_geometry"]["water_corridor"]["bbox"], [40.0, -8.0, 44.0, 12.0])

    # =========================================================================
    # P1-6: Malformed Nested pedestrian_network Coordinates Return HTTP 422 (Never 500)
    # =========================================================================
    def test_malformed_pedestrian_network_returns_422_with_field_path_never_500(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Malformed Network"}).json()["id"]
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("pedestrian_route_main", None)
        g["pedestrian_network"] = {
            "origin": [26.0, 1.75],
            "destination": [33.0, 0.0],
            "segments": [{"coordinates": [[1, 2], [1]]}],
        }
        up = self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Bad net", "site_geometry": g})
        self.assertEqual(up.status_code, 422, f"Expected HTTP 422, got {up.status_code}: {up.text}")
        self.assertIn("pedestrian_network.segments[0].coordinates[1]", up.text)

        val = self.client.post(f"/api/v2/projects/{pid}/validate-geometry", json={"site_geometry": g})
        self.assertEqual(val.status_code, 200)
        self.assertFalse(val.json()["valid"])

    # =========================================================================
    # Additional V10 Concurrency, Validation, Fingerprint & Verifier Coverage
    # =========================================================================
    def test_v10_additional_concurrency_races(self) -> None:
        # 1. Two simultaneous promote calls on the same draft -> exactly one 200, one 409
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Simultaneous Promote"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code, 201)

        barrier1 = threading.Barrier(2)
        prom_codes: list[int] = []

        def _do_promote():
            with TestClient(app_module.create_app(data_dir=Path(self.tmp.name))) as c:
                barrier1.wait(timeout=5.0)
                r = c.post(f"/api/v2/projects/{pid}/revisions/D1/promote", json={"confirmed": True})
                prom_codes.append(r.status_code)

        t1 = threading.Thread(target=_do_promote, daemon=True)
        t2 = threading.Thread(target=_do_promote, daemon=True)
        t1.start()
        t2.start()
        t1.join(timeout=10.0)
        t2.join(timeout=10.0)

        self.assertEqual(sorted(prom_codes), [200, 409], f"Expected [200, 409] for simultaneous promotes, got {prom_codes}")
        ws1 = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws1["project"]["active_revision_id"], "D1")
        self.assertAlmostEqual(ws1["active_revision"]["site_geometry"]["driveway"]["center_x_m"], 17.0, places=2)

        # 2. Simultaneous discard and promote on same draft -> never both 200; consistent state
        g_d2 = copy.deepcopy(ws1["active_revision"]["site_geometry"])
        g_d2["driveway"] = make_base_site_geometry(21.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D2", "stated_description": "Draft x=21", "save_as_draft": True, "site_geometry": g_d2}).status_code, 201)

        barrier2 = threading.Barrier(2)
        race_res: dict[str, int] = {}

        def _discard():
            with TestClient(app_module.create_app(data_dir=Path(self.tmp.name))) as c:
                barrier2.wait(timeout=5.0)
                race_res["discard"] = c.delete(f"/api/v2/projects/{pid}/revisions/D2").status_code

        def _promote():
            with TestClient(app_module.create_app(data_dir=Path(self.tmp.name))) as c:
                barrier2.wait(timeout=5.0)
                race_res["promote"] = c.post(f"/api/v2/projects/{pid}/revisions/D2/promote", json={"confirmed": True}).status_code

        td = threading.Thread(target=_discard, daemon=True)
        tp = threading.Thread(target=_promote, daemon=True)
        td.start()
        tp.start()
        td.join(timeout=10.0)
        tp.join(timeout=10.0)

        self.assertFalse(race_res.get("discard") == 200 and race_res.get("promote") == 200, f"Discard and promote both succeeded: {race_res}")
        with self._open_db() as db:
            active_id = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (pid,)).fetchone()[0]
            d2_state = db.execute("SELECT lifecycle_state FROM v2_revisions WHERE project_id=? AND id='D2'", (pid,)).fetchone()[0]
        if race_res.get("promote") == 200:
            self.assertEqual(active_id, "D2")
            self.assertEqual(d2_state, "active")
        else:
            self.assertEqual(active_id, "D1")
            self.assertEqual(d2_state, "archived")

    def test_v10_additional_malformed_network_and_blocked_zone_variants(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Malformed Variants"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)

        bad_variants = {
            "null_coord": {"pedestrian_network": {"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2], [None, 3]]}]}},
            "string_coord": {"pedestrian_network": {"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2], ["bad", 3]]}]}},
            "bool_coord": {"pedestrian_network": {"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2], [True, 3]]}]}},
            "one_point_seg": {"pedestrian_network": {"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2]]}]}},
            "invalid_origin": {"pedestrian_network": {"origin": "not-a-point", "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2], [3, 4]]}]}},
            "malformed_blocked_zone": {"blocked_zones": [{"type": "Polygon", "coordinates": [[[0, 0], [1]]]}]},
        }
        for label, patch_obj in bad_variants.items():
            with self.subTest(variant=label):
                g_bad = copy.deepcopy(g_r01)
                if "pedestrian_network" in patch_obj:
                    g_bad.pop("pedestrian_route_main", None)
                g_bad.update(patch_obj)
                r = self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": f"R02-{label[:4].upper()}", "stated_description": label, "site_geometry": g_bad})
                self.assertEqual(r.status_code, 422, f"{label}: expected HTTP 422, got {r.status_code}: {r.text}")

        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws["project"]["active_revision_id"], "R01")

    def test_v10_blocked_zone_fingerprint_empty_preconditions_and_incompatible_calibration(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Fingerprint Edge Cases"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code, 201)
        g_d1 = copy.deepcopy(g_r01)
        g_d1["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "D1", "stated_description": "Draft x=17", "save_as_draft": True, "site_geometry": g_d1}).status_code, 201)
        g_r02 = copy.deepcopy(g_r01)
        g_r02["water_corridor"] = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0]}
        self.assertEqual(self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "R02 water", "site_geometry": g_r02}).status_code, 201)

        prev = self.client.get(f"/api/v2/projects/{pid}/revisions/D1/reconcile-preview").json()

        # Empty-string precondition rejected with 409
        prom_empty = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev["current_revision_id"],
                "expected_active_fingerprint": "",
                "expected_draft_revision_id": prev["draft_revision_id"],
                "expected_draft_fingerprint": prev["draft_fingerprint"],
            },
        )
        self.assertEqual(prom_empty.status_code, 409, f"Empty active fingerprint allowed stale reconcile: {prom_empty.status_code}")

        # Adding blocked_zones after preview invalidates draft_fingerprint -> 409
        g_d1_bz = copy.deepcopy(g_d1)
        g_d1_bz["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[32.0, 20.0], [34.0, 20.0], [34.0, 22.0], [32.0, 22.0], [32.0, 20.0]]]}]
        self.assertEqual(self.client.patch(f"/api/v2/projects/{pid}/revisions/D1", json={"site_geometry": g_d1_bz}).status_code, 200)
        prom_bz = self.client.post(
            f"/api/v2/projects/{pid}/revisions/D1/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": prev["current_revision_id"],
                "expected_active_fingerprint": prev["current_active_fingerprint"],
                "expected_draft_revision_id": prev["draft_revision_id"],
                "expected_draft_fingerprint": prev["draft_fingerprint"],
            },
        )
        self.assertEqual(prom_bz.status_code, 409, f"blocked_zones edit did not invalidate preview: {prom_bz.status_code}")

        # Incompatible calibration (units='ft') with replace_all_from_draft=True rejected with 422
        g_ft = copy.deepcopy(g_r01)
        g_ft["units"] = "ft"
        up_ft = self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "DFT", "stated_description": "Feet draft", "save_as_draft": True, "site_geometry": g_ft})
        self.assertEqual(up_ft.status_code, 201)
        prom_ft = self.client.post(f"/api/v2/projects/{pid}/revisions/DFT/promote", json={"confirmed": True, "force_reconcile": True, "replace_all_from_draft": True})
        self.assertEqual(prom_ft.status_code, 422, f"Expected HTTP 422 for incompatible calibration promotion, got {prom_ft.status_code}: {prom_ft.text}")

    def test_v10_forged_feasible_candidate_and_valid_baseline(self) -> None:
        # Forged feasible=True on 0.4 m notch site rejected by independent verifier
        g_notch = make_base_site_geometry(9.0, 6.0)
        g_notch["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[
                [24.9, 1.75], [27.1, 1.75], [27.1, 5.0], [25.3, 5.0],
                [25.3, 5.16], [27.1, 5.16], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75],
            ]],
        }
        valid_alts = generate_alternatives(make_base_site_geometry(9.0, 6.0), requested_center_x=9.0, width_m=6.0, max_candidates=3)
        self.assertGreater(valid_alts["feasible_count"], 0)
        top_valid = valid_alts["alternatives"][0]
        self.assertTrue(verify_candidate_geometry_independently(make_base_site_geometry(9.0, 6.0), top_valid)["verified_feasible"])

        forged = copy.deepcopy(top_valid)
        forged["feasible"] = True
        forged_ver = verify_candidate_geometry_independently(g_notch, forged)
        self.assertFalse(forged_ver["verified_feasible"], f"Independent verifier accepted forged candidate on 0.4 m notch site: {forged_ver}")


if __name__ == "__main__":
    unittest.main()
