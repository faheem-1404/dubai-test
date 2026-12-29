"""Independent V6 regression tests reproducing all 5 reported V5 audit defects."""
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
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AuditV6RegressionTests(unittest.TestCase):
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

    # --- Phase 1: DB Isolation During PlotBench & Multi-Instance ---
    def test_running_app_project_remains_200_during_plotbench_execution(self) -> None:
        from backend import plotbench as pb_mod

        created = self.client.post("/api/v2/projects/custom", json={"name": "User Live Project"}).json()
        pid = created["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()
        up = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "Baseline", "site_geometry": tpl["site_geometry"]},
        )
        self.assertEqual(up.status_code, 201)
        self.assertEqual(self.client.get(f"/api/v2/projects/{pid}").status_code, 200)

        mid_statuses: list[int] = []

        def check_mid():
            mid_statuses.append(self.client.get(f"/api/v2/projects/{pid}").status_code)

        # Call PlotBench reopen workflow with mid-flight probe
        try:
            pb_mod._run_end_to_end_reopen_db_test(35.0, 6.0, prev_x=17.0, on_mid_execution_hook=check_mid)
        except TypeError:
            # Pre-fix signature doesn't accept hook; probe by patching make_base_site_geometry inside plotbench
            orig_make = pb_mod.make_base_site_geometry

            def wrapped_make(*args, **kwargs):
                res = orig_make(*args, **kwargs)
                if not mid_statuses:
                    mid_statuses.append(self.client.get(f"/api/v2/projects/{pid}").status_code)
                return res

            with patch.object(pb_mod, "make_base_site_geometry", side_effect=wrapped_make):
                pb_mod._run_end_to_end_reopen_db_test(35.0, 6.0, prev_x=17.0)

        self.assertTrue(mid_statuses, "Mid-flight check did not execute")
        self.assertEqual(mid_statuses[0], 200, f"Project became unreachable during PlotBench: HTTP {mid_statuses[0]}")
        self.assertEqual(self.client.get(f"/api/v2/projects/{pid}").status_code, 200)

    def test_two_independent_create_app_instances_operate_simultaneously(self) -> None:
        create_app = getattr(app_module, "create_app", None)
        self.assertIsNotNone(create_app, "backend.app.create_app factory missing")
        with tempfile.TemporaryDirectory() as da, tempfile.TemporaryDirectory() as db_dir:
            app_a = create_app(data_dir=Path(da))
            app_b = create_app(data_dir=Path(db_dir))
            with TestClient(app_a) as ca, TestClient(app_b) as cb:
                pa = ca.post("/api/v2/projects/custom", json={"name": "Instance A Project"}).json()["id"]
                pb = cb.post("/api/v2/projects/custom", json={"name": "Instance B Project"}).json()["id"]
                self.assertEqual(ca.get(f"/api/v2/projects/{pa}").status_code, 200)
                self.assertEqual(cb.get(f"/api/v2/projects/{pb}").status_code, 200)
                self.assertEqual(ca.get(f"/api/v2/projects/{pb}").status_code, 404)
                self.assertEqual(cb.get(f"/api/v2/projects/{pa}").status_code, 404)

    # --- Phase 2: Draft Revision Isolation & Promotion ---
    def test_invalid_draft_never_replaces_active_revision_or_persists_findings(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Draft Iso Project"}).json()["id"]
        tpl = self.client.get("/api/v2/templates/custom-project").json()
        r1 = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "Baseline", "site_geometry": tpl["site_geometry"]},
        )
        self.assertEqual(r1.status_code, 201)

        draft = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "DRAFT", "stated_description": "Bad draft", "save_as_draft": True, "site_geometry": {"unknown": True}},
        )
        self.assertEqual(draft.status_code, 201, draft.text)
        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws["project"]["active_revision_id"], "R01", f"Invalid draft hijacked active_revision_id: {ws['project']['active_revision_id']}")
        self.assertEqual(ws["active_revision"]["id"], "R01")

        # Direct activation of invalid draft must be rejected
        act = self.client.post(f"/api/v2/projects/{pid}/revisions/activate", json={"revision_id": "DRAFT", "run_agent": False})
        self.assertEqual(act.status_code, 422, f"Invalid draft was directly activated: {act.status_code}")

        # Promoting invalid draft must be rejected until corrected
        prom_bad = self.client.post(f"/api/v2/projects/{pid}/revisions/DRAFT/promote", json={"confirmed": True})
        self.assertEqual(prom_bad.status_code, 422, f"Invalid draft promoted: {prom_bad.status_code}")

        # Patch with valid geometry and promote
        fix = self.client.patch(
            f"/api/v2/projects/{pid}/revisions/DRAFT",
            json={"stated_description": "Corrected draft", "site_geometry": tpl["sample_revision"]["site_geometry"]},
        )
        self.assertEqual(fix.status_code, 200, fix.text)
        prom_ok = self.client.post(f"/api/v2/projects/{pid}/revisions/DRAFT/promote", json={"confirmed": True})
        self.assertEqual(prom_ok.status_code, 200, prom_ok.text)
        ws_after = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws_after["project"]["active_revision_id"], "DRAFT")

    def test_draft_before_baseline_keeps_setup_required(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Draft First"}).json()["id"]
        d = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "D0", "stated_description": "WIP", "save_as_draft": True, "site_geometry": {"unknown": True}},
        )
        self.assertEqual(d.status_code, 201)
        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        self.assertEqual(ws["project"]["setup_status"], "setup_required")
        self.assertEqual(ws["project"]["active_revision_id"], "")
        self.assertIsNone(ws["active_revision"])

    # --- Phase 3: Terminal Finding States & Material Condition Edits ---
    def test_rejected_condition_superseded_finding_cannot_be_resolved_or_overridden(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        acc = next(f for f in ws["findings"] if f["discipline"] == "accessibility")
        resp = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={"title": "A", "issuing_discipline": "accessibility", "response_text": "x", "target_finding_id": acc["id"], "scenario_preset": "A"},
        ).json()
        rej = self.client.patch(f"/api/v2/projects/{PROJECT_ID}/conditions/COND-ACC-01", json={"verification_state": "rejected"})
        self.assertEqual(rej.status_code, 200)

        # Evidence-backed confirm MUST fail on superseded finding
        c_eb = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{acc['id']}/confirm",
            json={"status": "resolved_by_engineer", "resolution_type": "evidence_backed", "confirmed": True, "linked_response_id": resp["id"], "engineer_note": "Trying stale confirm."},
        )
        self.assertIn(c_eb.status_code, (409, 422), f"Superseded finding was resolved: {c_eb.status_code} {c_eb.text}")

        # Override MUST also fail on superseded/rejected-condition finding
        c_ov = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{acc['id']}/confirm",
            json={"status": "resolved_by_engineer", "resolution_type": "engineer_override", "confirmed": True, "override_reason": "Attempting override on rejected condition.", "engineer_note": "Trying override."},
        )
        self.assertIn(c_ov.status_code, (409, 422), f"Superseded finding was overridden: {c_ov.status_code} {c_ov.text}")

        # Submitting new correspondence must NOT resurrect superseded finding
        self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={"title": "Late letter", "issuing_discipline": "accessibility", "response_text": "x", "target_finding_id": acc["id"], "scenario_preset": "A"},
        )
        ws_after = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        acc_after = next(f for f in ws_after["findings"] if f["id"] == acc["id"])
        self.assertEqual(acc_after["verification_status"], "superseded")

    def test_material_condition_edit_invalidates_prior_response_eligibility(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        rta = next(f for f in ws["findings"] if f.get("finding_key") == "cond:COND-RTA-01")
        resp = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={"title": "A", "issuing_discipline": "roads", "response_text": "x", "target_finding_id": rta["id"], "scenario_preset": "A"},
        ).json()
        # Materially edit threshold and re-verify
        self.client.patch(f"/api/v2/projects/{PROJECT_ID}/conditions/COND-RTA-01", json={"expected_value": 15.0, "verification_state": "verified"})
        # Old response submitted for the old threshold MUST be rejected
        conf = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{rta['id']}/confirm",
            json={"status": "resolved_by_engineer", "resolution_type": "evidence_backed", "confirmed": True, "linked_response_id": resp["id"], "engineer_note": "Trying pre-edit response."},
        )
        self.assertIn(conf.status_code, (409, 422), f"Pre-edit response accepted after material edit: {conf.status_code} {conf.text}")

    # --- Phase 4: Agent Objective Completion & Semantic Plan Coverage ---
    def test_correspondence_comparison_and_reopening_goals_complete_objectives(self) -> None:
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            for goal, obj in [
                ("Review correspondence", "correspondence"),
                ("Compare revisions", "comparison"),
                ("Explain reopening history", "reopening"),
            ]:
                run = run_investigation(db, PROJECT_ID, "REV-07", goal)
                outcomes = run["investigation_state"]["objective_outcomes"]
                self.assertNotEqual(outcomes.get(obj), "pending", f"Goal '{goal}' left '{obj}' pending with stopping_reason={run['stopping_reason']}")
                self.assertEqual(outcomes.get(obj), "satisfied", f"Goal '{goal}' did not satisfy '{obj}': {outcomes}")

    def test_incomplete_llm_plan_enqueues_missing_mandatory_capabilities_and_preserves_user_intent(self) -> None:
        incomplete_mock = {
            "ok": True,
            "provider": "gemini",
            "model": "gemini-2.0-flash",
            "provider_status": "inference_succeeded",
            "text": json.dumps({
                "objectives": ["accessibility"],  # omits user-requested emergency!
                "selected_tools": ["retrieve_project_documents"],  # insufficient!
                "reasoning": "Only listing docs.",
            }),
            "token_usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            "latency_ms": 10.0,
            "error_reason": None,
        }
        unknown_obj_mock = {
            **incomplete_mock,
            "text": json.dumps({
                "objectives": ["teleportation"],
                "selected_tools": ["retrieve_project_documents"],
                "reasoning": "Invalid objective.",
            }),
        }
        with patch.dict(os.environ, {"PLOTLINE_AI_PROVIDER": "gemini", "PLOTLINE_API_KEY": "test-key", "PLOTLINE_ENABLE_MODEL_ASSIST": "1"}):
            with contextlib.closing(sqlite3.connect(self.db_path)) as db:
                with patch("backend.ai_provider._invoke_llm", return_value=incomplete_mock):
                    run = run_investigation(db, PROJECT_ID, "REV-07", "Check wheelchair access and emergency access.")
                with patch("backend.ai_provider._invoke_llm", return_value=unknown_obj_mock):
                    run_bad = run_investigation(db, PROJECT_ID, "REV-07", "Check utility conflicts.")
        outcomes = run["investigation_state"]["objective_outcomes"]
        self.assertEqual(outcomes.get("accessibility"), "satisfied", f"Got {outcomes}")
        self.assertEqual(outcomes.get("emergency"), "satisfied", f"Got {outcomes}")
        tools_run = {s["tool"] for s in run["steps"]}
        self.assertIn("evaluate_accessibility", tools_run)
        self.assertIn("evaluate_emergency_access", tools_run)
        self.assertFalse(run_bad.get("model_plan_used", False))

    # --- Phase 5: PlotBench Reopen Setup Failure Never Counts as Negative Pass ---
    def test_plotbench_reopen_setup_failure_never_counts_as_negative_pass(self) -> None:
        from backend import plotbench as pb_mod

        with patch.object(pb_mod, "_run_end_to_end_reopen_db_test", return_value=(False, 1.0)):
            res = pb_mod.run_plotbench(write_files=False)
        reo4 = next(l for l in res["per_case_logs"] if l["case_id"] == "PB-REO-04")
        # In V6, setup failure must be distinguished from a valid negative prediction (should_reopen=False)
        self.assertFalse(reo4["passed"], "PB-REO-04 (should_reopen=False) falsely passed on mocked setup failure!")


if __name__ == "__main__":
    unittest.main()
