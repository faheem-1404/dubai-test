"""Independent V7 regression tests reproducing all 5 reported V6 audit defects.

Covers:
  1. Phase 1: Mandatory tool failure & structured execution ledger
  2. Phase 2: Engineering investigation preconditions (empty / draft-only / baseline-only)
  3. Phase 3: Strict request parameter consistency (e.g. 45 m width rejected identically)
  4. Phase 4: Formal geometry layer type schema validation (LineString plot_boundary, 3D coords, GeometryCollection)
  5. Phase 5: Transactional revision lifecycle invariants & stale draft promotion protection (HTTP 409)
"""
from __future__ import annotations

import contextlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.agent import _build_toolbox, run_investigation
from backend.synthetic_project import PROJECT_ID


class AuditV7RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._prev_ignore = os.environ.get("PLOTLINE_IGNORE_DOTENV")
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()
        self.db_path = Path(self.tmp.name) / "plotline.sqlite3"

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        if self._prev_ignore is None:
            os.environ.pop("PLOTLINE_IGNORE_DOTENV", None)
        else:
            os.environ["PLOTLINE_IGNORE_DOTENV"] = self._prev_ignore
        self.tmp.cleanup()

    def _open_db(self):
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return contextlib.closing(db)

    def _assert_single_active_invariant(self, db: sqlite3.Connection, project_id: str) -> None:
        proj = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (project_id,)).fetchone()
        self.assertIsNotNone(proj, f"Project {project_id} missing")
        active_id = proj["active_revision_id"] or ""
        is_active_rows = [r["id"] for r in db.execute("SELECT id FROM v2_revisions WHERE project_id=? AND is_active=1", (project_id,)).fetchall()]
        lc_active_rows = [r["id"] for r in db.execute("SELECT id FROM v2_revisions WHERE project_id=? AND lifecycle_state='active'", (project_id,)).fetchall()]
        if not active_id:
            self.assertEqual(is_active_rows, [], f"Expected 0 is_active=1 rows when active_revision_id is empty, got {is_active_rows}")
            self.assertEqual(lc_active_rows, [], f"Expected 0 lifecycle_state='active' rows when active_revision_id is empty, got {lc_active_rows}")
        else:
            self.assertEqual(is_active_rows, [active_id], f"Expected single is_active=1 row [{active_id}], got {is_active_rows}")
            self.assertEqual(lc_active_rows, [active_id], f"Expected single lifecycle_state='active' row [{active_id}], got {lc_active_rows}")

    # =========================================================================
    # Phase 1 — Mandatory Tool Failure & Structured Execution Ledger
    # =========================================================================
    def test_mandatory_tool_failure_blocks_goal_satisfied(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        orig_build = _build_toolbox

        def faulty_build(db, project_id, revision_id):
            tb = orig_build(db, project_id, revision_id)

            def boom():
                raise RuntimeError("simulated connectivity crash")

            tb["evaluate_pedestrian_connectivity"] = boom
            return tb

        with patch("backend.agent._build_toolbox", side_effect=faulty_build):
            with self._open_db() as db:
                res = run_investigation(db, PROJECT_ID, "REV-07", "Check wheelchair access")

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"Failed mandatory tool still produced goal_satisfied: {res}")
        self.assertNotEqual(res["status"], "completed", f"Failed mandatory tool still produced completed: {res['status']}")
        self.assertEqual(res.get("objective_outcomes", {}).get("accessibility"), "failed")
        ledger = res.get("execution_ledger", [])
        self.assertTrue(ledger, "execution_ledger missing from agent output")
        conn_entries = [e for e in ledger if e["tool"] == "evaluate_pedestrian_connectivity"]
        self.assertTrue(conn_entries, "evaluate_pedestrian_connectivity missing from ledger")
        self.assertEqual(conn_entries[-1]["execution_status"], "failed")
        self.assertFalse(conn_entries[-1]["satisfies_requirement"])

    def test_malformed_tool_output_blocks_goal_satisfied(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        orig_build = _build_toolbox

        def bad_schema_build(db, project_id, revision_id):
            tb = orig_build(db, project_id, revision_id)
            tb["evaluate_utility_impacts"] = lambda: {}
            return tb

        with patch("backend.agent._build_toolbox", side_effect=bad_schema_build):
            with self._open_db() as db:
                res = run_investigation(db, PROJECT_ID, "REV-07", "Investigate utility conflicts")

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res.get("objective_outcomes", {}).get("utility"), "failed")

    def test_transient_tool_failure_recovers_on_bounded_retry(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        orig_build = _build_toolbox
        attempts = {"n": 0}

        def flaky_build(db, project_id, revision_id):
            tb = orig_build(db, project_id, revision_id)
            orig_fn = tb["evaluate_pedestrian_connectivity"]

            def flaky():
                attempts["n"] += 1
                if attempts["n"] == 1:
                    raise RuntimeError("transient glitch")
                return orig_fn()

            tb["evaluate_pedestrian_connectivity"] = flaky
            return tb

        with patch("backend.agent._build_toolbox", side_effect=flaky_build):
            with self._open_db() as db:
                res = run_investigation(db, PROJECT_ID, "REV-07", "Check wheelchair access")

        self.assertEqual(attempts["n"], 2, "Expected 1 transient retry")
        self.assertEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res.get("objective_outcomes", {}).get("accessibility"), "satisfied")
        conn_entries = [e for e in res.get("execution_ledger", []) if e["tool"] == "evaluate_pedestrian_connectivity"]
        self.assertTrue(conn_entries and conn_entries[-1]["retry_count"] == 1)

    def test_multiple_domain_fault_injections(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        cases = [
            ("evaluate_accessibility", "Check wheelchair access", "accessibility"),
            ("evaluate_emergency_access", "Check emergency access", "emergency"),
            ("compare_drawing_revisions", "Compare revisions", "comparison"),
            ("rank_design_alternatives", "Find alternative driveway positions", "alternatives"),
            ("retrieve_project_documents", "Identify missing supporting documents", "missing_evidence"),
        ]
        orig_build = _build_toolbox
        for tool_name, goal, obj_key in cases:
            with self.subTest(tool=tool_name):
                def faulty(db, pid, rid, _t=tool_name):
                    tb = orig_build(db, pid, rid)

                    def boom(*args, **kwargs):
                        raise RuntimeError(f"fault:{_t}")

                    tb[_t] = boom
                    return tb

                with patch("backend.agent._build_toolbox", side_effect=faulty):
                    with self._open_db() as db:
                        res = run_investigation(db, PROJECT_ID, "REV-07", goal)

                self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"{tool_name} failure still goal_satisfied")
                self.assertEqual(res.get("objective_outcomes", {}).get(obj_key), "failed")

    # =========================================================================
    # Phase 2 — Engineering Investigation Preconditions
    # =========================================================================
    def test_empty_project_cannot_satisfy_revision_comparison(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Empty Precond Project"}).json()["id"]
        with self._open_db() as db:
            res = run_investigation(db, pid, "", "Compare revisions")

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res["stopping_reason"], "insufficient_evidence")
        self.assertEqual(res["status"], "awaiting_evidence")
        self.assertNotEqual(res.get("objective_outcomes", {}).get("comparison"), "satisfied")

    def test_draft_only_project_cannot_satisfy_revision_comparison(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Draft Only Project"}).json()["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()
        up = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "DR1", "stated_description": "Draft only", "save_as_draft": True, "site_geometry": tpl["site_geometry"]},
        )
        self.assertEqual(up.status_code, 201)
        with self._open_db() as db:
            res = run_investigation(db, pid, "", "Compare revisions")

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res["stopping_reason"], "insufficient_evidence")
        self.assertEqual(res["status"], "awaiting_evidence")

    def test_identical_committed_revisions_are_distinct_from_empty_project(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Identical Committed Project"}).json()["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": tpl["site_geometry"]}).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "Same geom", "site_geometry": tpl["site_geometry"]}).status_code,
            201,
        )
        with self._open_db() as db:
            res = run_investigation(db, pid, "R02", "Compare revisions")

        self.assertEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res.get("objective_outcomes", {}).get("comparison"), "satisfied")

    # =========================================================================
    # Phase 3 — Strict Request Parameter Consistency
    # =========================================================================
    def test_invalid_45m_width_rejected_consistently_in_api_and_agent(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        goal = "Find an alternative driveway at x=17 m width 45 m"

        # Direct NL simulation API must reject with 422
        nl_resp = self.client.post(f"/api/v2/projects/{PROJECT_ID}/scenarios/nl", json={"request_text": goal})
        self.assertEqual(nl_resp.status_code, 422, nl_resp.text)

        # Agent must also reject and NEVER silently fall back to 6 m
        with self._open_db() as db:
            res = run_investigation(db, PROJECT_ID, "REV-07", goal)

        self.assertNotEqual(res["stopping_reason"], "goal_satisfied")
        self.assertEqual(res["stopping_reason"], "invalid_request_parameters")
        self.assertEqual(res["status"], "failed")
        tools_called = [s["tool"] for s in res.get("steps", [])]
        self.assertNotIn("rank_design_alternatives", tools_called, "Agent ran candidate ranking despite invalid 45 m width!")
        parsed_step = next((s for s in res.get("steps", []) if s["tool"] == "parse_design_request"), None)
        self.assertIsNotNone(parsed_step)
        obs = parsed_step.get("observation", {})
        self.assertIsNone(obs.get("requested_width_m"), "Invalid width must NOT fall back to 6.0 m")
        self.assertEqual(obs.get("raw_requested_width"), 45.0)
        self.assertTrue(obs.get("width_explicit"))

    def test_other_invalid_request_parameters(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        bad_goals = [
            "Find an alternative driveway at x=17 m width 0 m",
            "Find an alternative driveway at x=17 m width -4 m",
            "Find an alternative driveway at x=17 m width 6 furlongs",
            "Find an alternative driveway at x=17 m width 6 m and width 9 m",
            "Compare 50 driveway alternatives at x=17 m",
        ]
        for g in bad_goals:
            with self.subTest(goal=g):
                with self._open_db() as db:
                    res = run_investigation(db, PROJECT_ID, "REV-07", g)
                self.assertEqual(res["stopping_reason"], "invalid_request_parameters", f"Failed to reject '{g}': {res['stopping_reason']}")
                self.assertNotIn("rank_design_alternatives", [s["tool"] for s in res.get("steps", [])])

    # =========================================================================
    # Phase 4 — Formal Geometry Layer Type Schema Validation
    # =========================================================================
    def test_wrong_geometry_types_and_3d_coords_rejected_cleanly(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Geom Schema Project"}).json()["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()

        bad_plot = dict(tpl["site_geometry"])
        bad_plot["plot_boundary"] = {"type": "LineString", "coordinates": [[0, 0], [40, 0]]}

        val = self.client.post(f"/api/v2/projects/{pid}/validate-geometry", json={"site_geometry": bad_plot})
        self.assertEqual(val.status_code, 200, val.text)
        vb = val.json()
        self.assertFalse(vb["valid"])
        pb_check = vb.get("layer_checks", {}).get("plot_boundary", {})
        self.assertEqual(pb_check.get("expected_geometry_types"), ["Polygon", "MultiPolygon"])
        self.assertEqual(pb_check.get("received_geometry_type"), "LineString")

        up_commit = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "Bad plot", "site_geometry": bad_plot},
        )
        self.assertEqual(up_commit.status_code, 422, f"Expected 422, got {up_commit.status_code}: {up_commit.text}")

        up_draft = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "DR-BAD", "stated_description": "Bad draft", "save_as_draft": True, "site_geometry": bad_plot},
        )
        self.assertEqual(up_draft.status_code, 201, up_draft.text)
        self.assertEqual(up_draft.json()["lifecycle_state"], "validation_failed")

        # 3D coordinates
        bad_3d = dict(tpl["site_geometry"])
        bad_3d["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0, 5], [40, 0, 5], [40, 30, 5], [0, 30, 5], [0, 0, 5]]]}
        self.assertFalse(self.client.post(f"/api/v2/projects/{pid}/validate-geometry", json={"site_geometry": bad_3d}).json()["valid"])

        # GeometryCollection
        bad_gc = dict(tpl["site_geometry"])
        bad_gc["water_corridor"] = {"type": "GeometryCollection", "geometries": []}
        self.assertFalse(self.client.post(f"/api/v2/projects/{pid}/validate-geometry", json={"site_geometry": bad_gc}).json()["valid"])

    # =========================================================================
    # Phase 5 — Transactional Revision Lifecycle & Stale Draft Protection
    # =========================================================================
    def test_single_active_revision_invariant_across_lifecycle(self) -> None:
        with self._open_db() as db:
            self._assert_single_active_invariant(db, PROJECT_ID)

        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        with self._open_db() as db:
            self._assert_single_active_invariant(db, PROJECT_ID)

        # Simulate and apply a valid scenario
        sim = self.client.post(f"/api/v2/projects/{PROJECT_ID}/scenarios/simulate", json={"center_x_m": 17.0, "width_m": 6.0})
        self.assertEqual(sim.status_code, 200, sim.text)
        cand = next((c for c in sim.json().get("candidates", []) if c.get("feasible")), None)
        if cand:
            app_res = self.client.post(f"/api/v2/projects/{PROJECT_ID}/scenarios/{cand['id']}/apply")
            self.assertEqual(app_res.status_code, 200, app_res.text)
            with self._open_db() as db:
                self._assert_single_active_invariant(db, PROJECT_ID)

    def test_stale_draft_promotion_blocked_with_409_until_reconciled(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Stale Draft Project"}).json()["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()

        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Baseline", "site_geometry": tpl["site_geometry"]}).status_code,
            201,
        )
        # Save valid draft BRANCH based on R01
        dr = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "BRANCH", "stated_description": "Draft from R01", "save_as_draft": True, "site_geometry": tpl["site_geometry"]},
        )
        self.assertEqual(dr.status_code, 201, dr.text)

        # Upload & activate R02 — BRANCH is now stale
        r2 = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R02", "stated_description": "Newer active revision", "site_geometry": tpl["sample_revision"]["site_geometry"]},
        )
        self.assertEqual(r2.status_code, 201, r2.text)

        # Normal promotion MUST return 409 Conflict
        prom_stale = self.client.post(f"/api/v2/projects/{pid}/revisions/BRANCH/promote", json={"confirmed": True})
        self.assertEqual(prom_stale.status_code, 409, f"Expected 409 for stale draft promotion, got {prom_stale.status_code}: {prom_stale.text}")

        # R02 must remain active
        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws["project"]["active_revision_id"], "R02")

        # Explicit reconcile & promote with reviewed preview preconditions MUST succeed
        prev = self.client.get(f"/api/v2/projects/{pid}/revisions/BRANCH/reconcile-preview").json()
        prom_force = self.client.post(
            f"/api/v2/projects/{pid}/revisions/BRANCH/promote",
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
        self.assertEqual(prom_force.status_code, 200, prom_force.text)
        ws2 = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws2["project"]["active_revision_id"], "BRANCH")
        with self._open_db() as db:
            self._assert_single_active_invariant(db, pid)


if __name__ == "__main__":
    unittest.main()
