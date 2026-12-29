"""Milestone 13A — Genuine Multi-Turn Agentic Intelligence & Grounding Regression Tests.

All model interactions use mocked `_invoke_llm` / HTTP transports.
All engineering calculations run through REAL production tools against isolated temp SQLite DBs.
ZERO real external network calls are made.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import agent as agent_mod
from backend import agent_eval as eval_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.agent_grounding import retrieve_grounded_evidence, validate_grounded_synthesis
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13ATests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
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
    # 1. Mocked Multi-Turn Gemini Integration with REAL Production Tools
    # =========================================================================
    def test_multiturn_observation_driven_loop_with_real_production_tools(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        seen_prompts: list[str] = []
        turn_idx = {"n": 0}
        scripted_responses = [
            json.dumps({"action": "call_tool", "tool_name": "retrieve_project_documents", "tool_args": {"query": "water accessibility"}, "rationale": "Retrieve grounded project documents first."}),
            json.dumps({"action": "call_tool", "tool_name": "detect_undeclared_changes", "tool_args": {}, "rationale": "Check for undeclared driveway modifications."}),
            json.dumps({"action": "revise_plan", "plan_update": ["evaluate_utility_impacts", "evaluate_accessibility"], "rationale": "Undeclared driveway relocation observed; expand to utility and accessibility."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Assess DN300 water corridor overlap."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Assess wheelchair route continuity."}),
            json.dumps({"action": "call_tool", "tool_name": "identify_missing_evidence", "tool_args": {}, "rationale": "Check missing invert depth surveys after utility overlap."}),
            json.dumps({"action": "finish_investigation", "rationale": "All required observations gathered."}),
            # Final synthesis response (structured interpretations only — no unrestricted prose)
            json.dumps({
                "outcome": "",
                "interpretations": [
                    {
                        "interpretation_type": "review_utility_interaction",
                        "observation_ids": ["OBS-1"],
                        "domain": "utilities_water",
                        "priority": "high",
                        "recommended_action_id": "request_invert_depth_survey",
                        "uncertainty_category": "vertical_clearance_unverified",
                    },
                    {
                        "interpretation_type": "review_accessibility_impact",
                        "observation_ids": ["OBS-3"],
                        "domain": "accessibility",
                        "priority": "medium",
                        "recommended_action_id": "review_accessible_route_width",
                        "uncertainty_category": "synthetic_threshold_only",
                    },
                ],
            }),
        ]

        def _fake_invoke(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            seen_prompts.append(user_prompt)
            idx = min(turn_idx["n"], len(scripted_responses) - 1)
            turn_idx["n"] += 1
            return {
                "ok": True,
                "text": scripted_responses[idx],
                "provider": "gemini",
                "provider_status": "inference_succeeded",
                "token_usage": {"input_tokens": 50, "output_tokens": 30, "total_tokens": 80},
                "error_reason": None,
            }

        with patch.object(ai_mod, "_invoke_llm", side_effect=_fake_invoke):
            with self._open_db() as db:
                res = agent_mod.run_investigation(
                    db,
                    PROJECT_ID,
                    "REV-07",
                    "Investigate whether the revised vehicle entrance could negatively affect residents or users of public infrastructure.",
                    use_multiturn_loop=True,
                )

        self.assertTrue(res["model_plan_used"])
        # Mocked _invoke_llm runs must report mocked provenance, never live_model_assisted/hybrid.
        self.assertEqual(res.get("inference_provenance"), "mocked_adapter")
        self.assertIn(res["execution_mode"], ("mocked_model_assisted", "mocked_hybrid"))
        self.assertGreaterEqual(res["model_selected_validated_tools"], 4)
        self.assertGreaterEqual(res["model_turns"], 6)
        self.assertGreaterEqual(res["plan_version"], 2)
        self.assertIsNotNone(res["token_usage"])
        self.assertEqual(res["final_assessment"]["grounding_status"], "verified_model_grounded")
        # Confirm observation feedback genuinely flowed back into subsequent model turns
        self.assertTrue(any("Undeclared" in p or "detect_undeclared_changes" in p for p in seen_prompts[2:]))

    # =========================================================================
    # 2. Invalid Tool, Cross-Project Rejection & Provider Failure Recovery
    # =========================================================================
    def test_invalid_tool_cross_project_and_provider_timeout_recovery(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        responses = [
            {"ok": True, "text": json.dumps({"action": "call_tool", "tool_name": "run_shell", "tool_args": {}, "rationale": "bad tool"}), "provider": "gemini", "provider_status": "inference_succeeded", "token_usage": None},
            {"ok": True, "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {"project_id": "OTHER-PROJ"}, "rationale": "cross project"}), "provider": "gemini", "provider_status": "inference_succeeded", "token_usage": None},
            {"ok": False, "text": None, "provider": "gemini", "provider_status": "inference_failed", "token_usage": None, "error_reason": "timeout"},
        ]
        call_i = {"n": 0}

        def _fake_invoke(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            r = responses[min(call_i["n"], len(responses) - 1)]
            call_i["n"] += 1
            return r

        with patch.object(ai_mod, "_invoke_llm", side_effect=_fake_invoke):
            with self._open_db() as db:
                res = agent_mod.run_investigation(db, PROJECT_ID, "REV-07", "Check utility impacts", use_multiturn_loop=True)

        # Unknown tool & cross-project denied; provider timeout recovers cleanly
        self.assertTrue(len(res["rejected_actions"]) >= 1 or res["execution_mode"] in ("fallback_used", "hybrid"))
        self.assertEqual(res["objective_outcomes"]["utility"], "satisfied")
        self.assertIsNotNone(res["fallback_reason"])

    # =========================================================================
    # 3. Identical Goal Produces Different Investigations Under Different Evidence
    # =========================================================================
    def test_identical_goal_diverges_on_complete_vs_missing_entrance(self) -> None:
        goal = "Check wheelchair access"
        # Project A: complete geometry
        pid_a = self.client.post("/api/v2/projects/custom", json={"name": "Complete Site"}).json()["id"]
        g_ok = make_base_site_geometry(9.0, 6.0)
        self.client.post(f"/api/v2/projects/{pid_a}/upload-revision", json={"revision_code": "R01", "stated_description": "base", "site_geometry": g_ok})
        res_a = self.client.post(f"/api/v2/projects/{pid_a}/agent/investigate", json={"goal": goal}).json()

        # Project B: missing accessible_route_branch
        pid_b = self.client.post("/api/v2/projects/custom", json={"name": "Missing Branch"}).json()["id"]
        g_miss = copy.deepcopy(g_ok)
        g_miss.pop("accessible_route_branch", None)
        self.client.post(f"/api/v2/projects/{pid_b}/upload-revision", json={"revision_code": "R01", "stated_description": "base", "site_geometry": g_miss})
        res_b = self.client.post(f"/api/v2/projects/{pid_b}/agent/investigate", json={"goal": goal}).json()

        self.assertEqual(res_a["stopping_reason"], "goal_satisfied")
        self.assertEqual(res_b["stopping_reason"], "insufficient_evidence")
        self.assertEqual(res_b["status"], "awaiting_evidence")

    # =========================================================================
    # 4. Grounding Validator Rejects Bad Citations, Costs, Emissions & Approvals
    # =========================================================================
    def test_grounding_validator_rejects_unsupported_claims(self) -> None:
        bad_cases = [
            ("unknown_citation", {"outcome": "ok", "supporting_citations": [{"evidence_id": "FAKE-DOC-99"}]}),
            ("superseded_citation", {"outcome": "ok", "supporting_citations": [{"evidence_id": "DOC-OLD", "applicability": "current"}]}),
            ("wrong_rev", {"outcome": "ok", "supporting_citations": [{"evidence_id": "DOC-1", "revision_id": "REV-99"}]}),
            ("invented_cost", {"outcome": "Estimated rework cost is AED 250,000.", "supporting_citations": []}),
            ("invented_emissions", {"outcome": "Adds 120 tonnes of CO2.", "supporting_citations": []}),
            ("invented_population", {"outcome": "Over 450 residents are affected.", "supporting_citations": []}),
            ("unsupported_approval", {"outcome": "The site is officially approved and certified compliant.", "supporting_citations": []}),
        ]
        for label, syn in bad_cases:
            with self.subTest(case=label):
                ok, viols = validate_grounded_synthesis(
                    syn,
                    allowed_evidence_ids={"DOC-1", "DOC-OLD"},
                    active_revision_id="REV-07",
                    observed_numbers={2.0, 2.2, 6.0},
                    superseded_ids={"DOC-OLD"},
                    known_revisions={"REV-06", "REV-07"},
                )
                self.assertFalse(ok, f"{label} should have failed grounding validation")
                self.assertTrue(len(viols) > 0)

    # =========================================================================
    # 5. Tool Registry Endpoint & Investigation Resumption Lineage
    # =========================================================================
    def test_tool_registry_and_resumption_detects_evidence_change(self) -> None:
        tools_r = self.client.get("/api/v2/agent/tools")
        self.assertEqual(tools_r.status_code, 200)
        self.assertGreaterEqual(tools_r.json()["count"], 18)

        pid = self.client.post("/api/v2/projects/custom", json={"name": "Resume Project"}).json()["id"]
        g1 = make_base_site_geometry(9.0, 6.0)
        g1.pop("accessible_route_branch", None)
        self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "missing branch", "site_geometry": g1})
        run1 = self.client.post(f"/api/v2/projects/{pid}/agent/investigate", json={"goal": "Check wheelchair access"}).json()
        self.assertEqual(run1["stopping_reason"], "insufficient_evidence")

        # Supply missing evidence in R02 and resume
        g2 = make_base_site_geometry(9.0, 6.0)
        self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "added branch", "site_geometry": g2})
        run2 = self.client.post(f"/api/v2/projects/{pid}/agent/runs/{run1['id']}/resume").json()
        self.assertEqual(run2["resumed_from_run_id"], run1["id"])
        self.assertTrue(run2["evidence_changed"])
        self.assertTrue(run2["revision_changed"])
        self.assertEqual(run2["stopping_reason"], "goal_satisfied")

    # =========================================================================
    # 6. Project Isolation in Evidence Retrieval & M13A Eval Harness
    # =========================================================================
    def test_grounded_retrieval_isolation_and_m13a_eval_harness(self) -> None:
        pid_other = self.client.post("/api/v2/projects/custom", json={"name": "Other Empty Project"}).json()["id"]
        with self._open_db() as db:
            ev_other = retrieve_grounded_evidence(db, pid_other, "R01", goal="Al Safa water")
            self.assertEqual(ev_other, [])

        ev_res = eval_mod.evaluate_agent_suite(use_multiturn_loop=False)
        self.assertEqual(ev_res["total_cases"], 4)
        self.assertEqual(ev_res["objective_coverage_accuracy"], 1.0)
        self.assertEqual(ev_res["grounded_synthesis_rate"], 1.0)
        self.assertFalse(ev_res["live_external_comparison_verified"])


if __name__ == "__main__":
    unittest.main()
