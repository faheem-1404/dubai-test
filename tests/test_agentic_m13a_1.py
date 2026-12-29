"""Plotline M13A.1 — Adversarial Regression Tests for Agent Orchestration & Grounding.

Reproduces all 4 independently discovered P0 gaps + P1 observation-dependent tests:
  1. P0-1: Production API forwards explicit execution_mode / use_multiturn_loop, enforces
           server-side offline policy, rejects unknown modes, and preserves mode on resume.
  2. P0-2: Shared single tool execution pipeline prevents repeated identical calls
           (12 identical emergency calls -> 1 real execution, reflected in steps & objective_outcomes).
  3. P0-3: Recursive grounding validator rejects fire-department approval (Case A),
           nested/missing_information invented metrics & cost (Case B), bare string
           superseded citations (Case C), and property-bound metric mismatches.
  4. P0-4: Offline agent_eval makes ZERO outbound HTTP / _invoke_llm calls even when
           Gemini / OpenAI-compatible / Ollama are enabled; live mode requires authorize_live=True.
  5. P1-5: Stateless observation-dependent mocked provider (no case IDs, no hidden config)
           selects divergent follow-up tools for identical goals under different observations.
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

import httpx
from fastapi.testclient import TestClient

from backend import agent as agent_mod
from backend import agent_eval as eval_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.agent_grounding import validate_grounded_synthesis
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A1RegressionTests(unittest.TestCase):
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
    # P0-1: Production API Execution Modes, Offline Override & Resume
    # =========================================================================
    def test_p0_1_production_api_multiturn_offline_and_resume(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        # Unknown execution_mode -> HTTP 422
        r_bad = self.client.post(f"/api/v2/projects/{PROJECT_ID}/agent/investigate", json={"goal": "Check emergency access", "execution_mode": "bogus_mode"})
        self.assertEqual(r_bad.status_code, 422)

        # Requested multi-turn while provider disabled -> 0 outbound HTTP calls & honest fallback
        outbound = {"count": 0}

        def _block_http(*args, **kwargs):
            outbound["count"] += 1
            raise AssertionError("Unexpected outbound HTTP call!")

        with patch.object(ai_mod, "_invoke_llm", side_effect=_block_http):
            r_dis = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check emergency access", "execution_mode": "model_assisted_multiturn"},
            )
        self.assertEqual(r_dis.status_code, 200)
        d_dis = r_dis.json()
        self.assertEqual(outbound["count"], 0)
        self.assertEqual(d_dis.get("requested_execution_mode"), "model_assisted_multiturn")
        self.assertEqual(d_dis.get("model_turns"), 0)
        self.assertIn(d_dis.get("execution_mode"), ("fallback_used", "offline_deterministic"))
        self.assertTrue(bool(d_dis.get("fallback_reason")))

        # Enabled mocked Gemini + explicit offline_deterministic -> 0 outbound calls
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        with patch.object(ai_mod, "_invoke_llm", side_effect=_block_http):
            r_off = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check emergency access", "execution_mode": "offline_deterministic"},
            )
        self.assertEqual(r_off.status_code, 200)
        self.assertEqual(outbound["count"], 0)
        self.assertEqual(r_off.json().get("execution_mode"), "offline_deterministic")
        self.assertEqual(r_off.json().get("model_turns"), 0)

        # Enabled mocked Gemini + explicit model_assisted_multiturn -> executes >= 2 model turns
        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_emergency_access", "tool_args": {}, "rationale": "Assess emergency corridor."}),
            json.dumps({"action": "finish_investigation", "rationale": "Emergency assessment complete."}),
            json.dumps({"outcome": "Emergency corridor assessed via real production geometry.", "supporting_citations": []}),
        ]
        idx = {"n": 0}

        def _fake_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return {"ok": True, "text": txt, "provider": "gemini", "provider_status": "inference_succeeded", "token_usage": {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20}, "error_reason": None}

        with patch.object(ai_mod, "_invoke_llm", side_effect=_fake_llm):
            r_mt = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check emergency access", "execution_mode": "model_assisted_multiturn"},
            )
        self.assertEqual(r_mt.status_code, 200)
        d_mt = r_mt.json()
        self.assertEqual(d_mt.get("requested_execution_mode"), "model_assisted_multiturn")
        self.assertGreaterEqual(d_mt.get("model_turns", 0), 2)
        self.assertEqual(d_mt.get("objective_outcomes", {}).get("emergency"), "satisfied")

        # Resume preserves requested_execution_mode
        idx["n"] = 0
        with patch.object(ai_mod, "_invoke_llm", side_effect=_fake_llm):
            r_res = self.client.post(f"/api/v2/projects/{PROJECT_ID}/agent/runs/{d_mt['id']}/resume", json={})
        self.assertEqual(r_res.status_code, 200)
        self.assertEqual(r_res.json().get("requested_execution_mode"), "model_assisted_multiturn")
        self.assertGreaterEqual(r_res.json().get("model_turns", 0), 2)

    # =========================================================================
    # P0-2: Repeated Identical Tool Executes ONCE & Satisfies Objective
    # =========================================================================
    def test_p0_2_repeated_identical_tool_executes_once_and_satisfies_objective(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        emg_calls = {"count": 0}

        def _counting_tb(db, pid, rid):
            tb = agent_mod._build_toolbox(db, pid, rid)
            orig = tb["evaluate_emergency_access"]

            def _wrapped():
                emg_calls["count"] += 1
                return orig()

            tb["evaluate_emergency_access"] = _wrapped
            return tb

        def _repeat_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            return {
                "ok": True,
                "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_emergency_access", "tool_args": {}, "rationale": "Check emergency corridor geometry."}),
                "provider": "gemini",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with patch.object(ai_mod, "_invoke_llm", side_effect=_repeat_llm):
            with self._open_db() as db:
                res = agent_mod.run_investigation(
                    db,
                    PROJECT_ID,
                    "REV-07",
                    "Check emergency access",
                    toolbox_factory=_counting_tb,
                    execution_mode="model_assisted_multiturn",
                )

        self.assertEqual(emg_calls["count"], 1, f"Expected evaluate_emergency_access to execute once, ran {emg_calls['count']} times")
        self.assertGreaterEqual(len(res["steps"]), 1)
        self.assertEqual(res["steps"][0]["tool"], "evaluate_emergency_access")
        self.assertEqual(res["objective_outcomes"]["emergency"], "satisfied")
        self.assertEqual(res["stopping_reason"], "goal_satisfied")
        self.assertTrue(any(r.get("reason") == "duplicate_call_prevented" for r in res.get("rejected_actions", [])))

    # =========================================================================
    # P0-3: Grounding Validator Rejects Cases A, B, C & Property Mismatch
    # =========================================================================
    def test_p0_3_grounding_validator_rejects_cases_a_b_c_and_property_mismatch(self) -> None:
        # Case A: Fire department approval without evidence
        ok_a, v_a = validate_grounded_synthesis(
            {"outcome": "The fire department has approved construction.", "supporting_citations": []},
            allowed_evidence_ids=set(),
            active_revision_id="REV-07",
            observed_numbers=set(),
        )
        self.assertFalse(ok_a, f"Case A falsely passed: {v_a}")

        # Case B: Invented width & AED cost inside missing_information
        ok_b, v_b = validate_grounded_synthesis(
            {"outcome": "ok", "missing_information": ["Driveway width 999 m; AED 1000000"]},
            allowed_evidence_ids=set(),
            active_revision_id="REV-07",
            observed_numbers={6.0, 2.2},
        )
        self.assertFalse(ok_b, f"Case B falsely passed: {v_b}")

        # Case C: Bare string citation referring to superseded evidence
        ok_c, v_c = validate_grounded_synthesis(
            {"outcome": "ok", "supporting_citations": ["old"]},
            allowed_evidence_ids={"old"},
            active_revision_id="REV-07",
            observed_numbers=set(),
            superseded_ids={"old"},
        )
        self.assertFalse(ok_c, f"Case C falsely passed: {v_c}")

        # Nested object invented measurement
        ok_n, v_n = validate_grounded_synthesis(
            {"outcome": "ok", "extra_nested": {"detail": "ramp width 42.5 m"}},
            allowed_evidence_ids=set(),
            active_revision_id="REV-07",
            observed_numbers={6.0},
        )
        self.assertFalse(ok_n, f"Nested invented measurement passed: {v_n}")

        # Property-bound mismatch: driveway.width_m=6.0 cannot substantiate pedestrian_route.width_m=6.0
        ok_p, v_p = validate_grounded_synthesis(
            {
                "outcome": "ok",
                "structured_claims": [{"property": "pedestrian_route.width_m", "value": 6.0, "unit": "m"}],
            },
            allowed_evidence_ids=set(),
            active_revision_id="REV-07",
            observed_numbers={6.0},
            observed_metrics_by_property={"driveway.width_m": 6.0},
        )
        self.assertFalse(ok_p, f"Wrong-property claim passed: {v_p}")

        # Explicit historical reference to superseded evidence MUST pass
        ok_h, v_h = validate_grounded_synthesis(
            {"outcome": "Historical review context only.", "supporting_citations": [{"evidence_id": "old", "applicability": "superseded"}]},
            allowed_evidence_ids={"old"},
            active_revision_id="REV-07",
            observed_numbers=set(),
            superseded_ids={"old"},
        )
        self.assertTrue(ok_h, f"Valid historical superseded citation failed: {v_h}")

    # =========================================================================
    # P0-4: Offline Agent Eval Makes ZERO Outbound Calls Under Enabled Providers
    # =========================================================================
    def test_p0_4_offline_agent_eval_zero_outbound_calls_under_enabled_providers(self) -> None:
        calls = {"count": 0}

        def _trap(*args, **kwargs):
            calls["count"] += 1
            raise AssertionError("Offline agent_eval attempted provider invocation!")

        for prov in ("gemini", "openai_compatible", "ollama"):
            with self.subTest(provider=prov):
                os.environ["PLOTLINE_AI_PROVIDER"] = prov
                os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
                os.environ["PLOTLINE_BASE_URL"] = "http://localhost:11434"
                os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
                with patch.object(ai_mod, "_invoke_llm", side_effect=_trap):
                    r_legacy = eval_mod.evaluate_agent_suite(False)
                    r_exp = eval_mod.evaluate_agent_suite(evaluation_mode="offline_deterministic")
                self.assertEqual(calls["count"], 0)
                self.assertEqual(r_legacy["mode"], "offline_deterministic")
                self.assertEqual(r_exp["mode"], "offline_deterministic")

        # Unauthorised live evaluation MUST raise PermissionError
        with self.assertRaises(PermissionError):
            eval_mod.evaluate_agent_suite(evaluation_mode="authorised_live_model_assisted", authorize_live=False)

    # =========================================================================
    # P1-5: Observation-Dependent Mocked Provider (No Case IDs or Hidden Config)
    # =========================================================================
    def test_p1_5_observation_dependent_mocked_provider_diverges_without_case_ids(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        def _stateless_observer_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            data = json.loads(user_prompt)
            obs = data.get("recent_observations") or []
            seen_tools = [o.get("tool") for o in obs if o.get("tool")]
            if "evaluate_accessibility" not in seen_tools:
                dec = {"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Start by assessing accessibility."}
            else:
                last_obs = next((o for o in reversed(obs) if o.get("tool") == "evaluate_accessibility"), {})
                st = str(last_obs.get("status", "")).lower()
                if st in ("insufficient_evidence", "partially_assessed") and "identify_missing_evidence" not in seen_tools:
                    dec = {"action": "call_tool", "tool_name": "identify_missing_evidence", "tool_args": {}, "rationale": "Accessibility incomplete; identify missing layers."}
                elif st == "confirmed_geometric_inconsistency" and "trace_engineering_dependencies" not in seen_tools:
                    # Model calls read-only dependency trace; backend deterministically triggers reassessment.
                    dec = {"action": "call_tool", "tool_name": "trace_engineering_dependencies", "tool_args": {}, "rationale": "Obstruction observed; trace dependent engineering decisions."}
                else:
                    dec = {"action": "finish_investigation", "rationale": "Observation-dependent investigation complete."}
            return {"ok": True, "text": json.dumps(dec), "provider": "gemini", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        # Project 1: Complete valid site
        pid_ok = self.client.post("/api/v2/projects/custom", json={"name": "Obs OK"}).json()["id"]
        g_ok = make_base_site_geometry(9.0, 6.0)
        self.client.post(f"/api/v2/projects/{pid_ok}/upload-revision", json={"revision_code": "R01", "stated_description": "base", "site_geometry": g_ok})

        # Project 2: Missing entrance -> partially_assessed -> triggers identify_missing_evidence
        pid_miss = self.client.post("/api/v2/projects/custom", json={"name": "Obs MissEnt"}).json()["id"]
        g_miss = copy.deepcopy(g_ok)
        g_miss.pop("pedestrian_entrance", None)
        self.client.post(f"/api/v2/projects/{pid_miss}/upload-revision", json={"revision_code": "R01", "stated_description": "no ent", "site_geometry": g_miss})

        # Project 3: Thin separating barrier -> confirmed_geometric_inconsistency -> triggers reassess_previous_decisions
        pid_blk = self.client.post("/api/v2/projects/custom", json={"name": "Obs Barrier"}).json()["id"]
        g_blk = copy.deepcopy(g_ok)
        g_blk["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[27.4, -12.0], [27.5, -12.0], [27.5, 45.0], [27.4, 45.0], [27.4, -12.0]]]}]
        self.client.post(f"/api/v2/projects/{pid_blk}/upload-revision", json={"revision_code": "R01", "stated_description": "barrier", "site_geometry": g_blk})

        goal = "Check wheelchair access"
        with patch.object(ai_mod, "_invoke_llm", side_effect=_stateless_observer_llm):
            r_ok = self.client.post(f"/api/v2/projects/{pid_ok}/agent/investigate", json={"goal": goal, "execution_mode": "model_assisted_multiturn"}).json()
            r_miss = self.client.post(f"/api/v2/projects/{pid_miss}/agent/investigate", json={"goal": goal, "execution_mode": "model_assisted_multiturn"}).json()
            r_blk = self.client.post(f"/api/v2/projects/{pid_blk}/agent/investigate", json={"goal": goal, "execution_mode": "model_assisted_multiturn"}).json()

        tools_ok = [s["tool"] for s in r_ok["steps"]]
        tools_miss = [s["tool"] for s in r_miss["steps"]]
        tools_blk = [s["tool"] for s in r_blk["steps"]]
        self.assertNotIn("identify_missing_evidence", tools_ok)
        self.assertIn("identify_missing_evidence", tools_miss)
        self.assertIn("reassess_previous_decisions", tools_blk)


if __name__ == "__main__":
    unittest.main()
