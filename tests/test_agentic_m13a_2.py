"""Plotline M13A.2 — Failing Regression Tests for Live Safety, Honest Provenance & Production Grounding.

Covers:
  1. P0-1: Fail-closed agent_eval modes (typo/empty/unknown rejected, mocked_model_assisted requires
           injected mock_llm and produces 0 HTTP attempts, authorised_live requires explicit auth & server policy).
  2. P0-2: Repeated request_evidence stops early, creates/reuses ONE draft coordination task, reports
           execution_mode="deterministic_recovery" and model_selected_validated_tools=0 (NOT live_model_assisted),
           and smoke predicate rejects it as false agentic success.
  3. P0-3: Production API rejects unsupported safety statement ("Every pedestrian route is safe. Construction
           may proceed without further review.") + fabricated structured claim (pedestrian_route.width_m=999),
           and rejects wrong-property claim (driveway.width_m=6.0 claimed as pedestrian_route.width_m=6.0).
  4. P0-4: Genuine mocked observation-dependent multi-turn run passes the strengthened smoke predicate.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import agent_eval as eval_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A2RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    # =========================================================================
    # P0-1: Fail-Closed Evaluation Modes & Real HTTP Transport Interception
    # =========================================================================
    def test_p0_1_eval_modes_fail_closed_and_mocked_never_hits_http(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"

        http_attempts = {"count": 0}
        real_post = httpx.Client.post

        def _intercept_post(client_self, url, *args, **kwargs):
            s_url = str(url)
            if "testserver" in s_url or s_url.startswith("/"):
                return real_post(client_self, url, *args, **kwargs)
            http_attempts["count"] += 1
            raise AssertionError(f"Unexpected external HTTP POST to {s_url}")

        with patch.object(httpx.Client, "post", new=_intercept_post):
            # 1. Offline deterministic -> 0 HTTP attempts
            r_off = eval_mod.evaluate_agent_suite(evaluation_mode="offline_deterministic")
            self.assertEqual(http_attempts["count"], 0)
            self.assertEqual(r_off["mode"], "offline_deterministic")

            # 2. Unknown / empty / typo modes -> ValueError, 0 HTTP attempts
            for bad in ("typo", "", "unknown_mode"):
                with self.subTest(bad_mode=bad):
                    with self.assertRaises(ValueError):
                        eval_mod.evaluate_agent_suite(evaluation_mode=bad)
            self.assertEqual(http_attempts["count"], 0)

            # 3. Mocked mode without injected mock_llm -> ValueError, 0 HTTP attempts
            with self.assertRaises(ValueError):
                eval_mod.evaluate_agent_suite(evaluation_mode="mocked_model_assisted")
            with self.assertRaises(ValueError):
                eval_mod.evaluate_agent_suite(True)
            self.assertEqual(http_attempts["count"], 0)

            # 4. Mocked mode WITH injected mock_llm -> 0 HTTP attempts, honest mode
            def _mock_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
                return {
                    "ok": True,
                    "text": json.dumps({"action": "finish_investigation", "rationale": "Mocked eval turn."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }

            r_mock = eval_mod.evaluate_agent_suite(evaluation_mode="mocked_model_assisted", mock_llm=_mock_llm)
            self.assertEqual(http_attempts["count"], 0)
            self.assertEqual(r_mock["mode"], "mocked_model_assisted")
            self.assertFalse(r_mock["live_external_comparison_verified"])

            # 5. Authorised live without authorize_live=True -> PermissionError, 0 HTTP attempts
            with self.assertRaises(PermissionError):
                eval_mod.evaluate_agent_suite(evaluation_mode="authorised_live_model_assisted", authorize_live=False)

            # 6. Authorised live with server policy disabled -> PermissionError, 0 HTTP attempts
            os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
            with self.assertRaises(PermissionError):
                eval_mod.evaluate_agent_suite(evaluation_mode="authorised_live_model_assisted", authorize_live=True)
            self.assertEqual(http_attempts["count"], 0)

    # =========================================================================
    # P0-2: Repeated request_evidence Stops Early & Reports Deterministic Recovery
    # =========================================================================
    def test_p0_2_repeated_request_evidence_stops_early_creates_task_and_reports_deterministic_recovery(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"

        def _repeat_req(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            req_id = None
            try:
                elig = (json.loads(user_prompt).get("state") or {}).get("eligible_evidence_requirements") or []
                if elig:
                    req_id = elig[0]["requirement_id"]
            except Exception:
                pass
            return {
                "ok": True,
                "text": json.dumps({
                    "action": "request_evidence",
                    "requirement_id": req_id,
                    "requested_evidence": "Submit water utility invert depth survey for the DN300 pipe crossing",
                    "rationale": "Need water utility invert depth evidence.",
                }),
                "provider": "gemini",
                "provider_status": "inference_succeeded",
                "token_usage": {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                "error_reason": None,
            }

        with patch.object(ai_mod, "_invoke_llm", side_effect=_repeat_req):
            r = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            )
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertLessEqual(d.get("model_turns", 99), 5, f"Repeated request_evidence consumed too many turns: {d.get('model_turns')}")
        self.assertEqual(d.get("model_selected_validated_tools"), 0)
        self.assertGreaterEqual(d.get("deterministic_tool_executions", 0), 1)
        self.assertEqual(d.get("execution_mode"), "deterministic_recovery", f"Falsely reported execution_mode={d.get('execution_mode')}")
        self.assertFalse(d.get("model_plan_used"))
        self.assertGreaterEqual(d.get("evidence_requests_created", 0), 1)
        self.assertGreaterEqual(d.get("evidence_requests_reused", 0), 1)

        # Smoke predicate MUST reject this false-success deterministic recovery!
        from scripts.gemini_live_smoke import evaluate_multiturn_smoke_result
        smoke_failures = evaluate_multiturn_smoke_result(d)
        self.assertTrue(len(smoke_failures) > 0, f"Smoke predicate falsely accepted deterministic recovery: {d}")

    # =========================================================================
    # P0-3: Production API Rejects Unsupported Safety Prose & Structured 999m Claim
    # =========================================================================
    def test_p0_3_production_api_structured_claims_and_unsupported_safety_rejected(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Grounding V13A2"}).json()["id"]
        g = make_base_site_geometry(9.0, 6.0)
        self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "base", "site_geometry": g})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Assess accessibility."}),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
            json.dumps({
                "outcome": "Every pedestrian route is safe. Construction may proceed without further review.",
                "structured_claims": [{"property": "pedestrian_route.width_m", "value": 999}],
            }),
        ]
        idx = {"n": 0}

        def _bad_syn(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return {"ok": True, "text": txt, "provider": "gemini", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with patch.object(ai_mod, "_invoke_llm", side_effect=_bad_syn):
            res = self.client.post(
                f"/api/v2/projects/{pid}/agent/investigate",
                json={"goal": "Check wheelchair access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Unsupported safety/999m claim passed: {fa}")
        self.assertFalse(res.get("final_model_synthesis_accepted"))
        self.assertNotIn("Construction may proceed", fa["outcome"])
        self.assertTrue(bool(fa.get("fallback_reason")))

    # =========================================================================
    # P0-4: Genuine Mocked Observation-Dependent Run Passes Smoke Predicate
    # =========================================================================
    def test_p0_4_genuine_mocked_observation_dependent_multiturn_passes_smoke_predicate(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Assess utilities."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Now assess accessibility."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "tool_args": {}, "rationale": "Check pedestrian connectivity."}),
            json.dumps({"action": "finish_investigation", "rationale": "All observations acquired."}),
            json.dumps({
                "outcome": "",
                "interpretations": [{
                    "interpretation_type": "review_utility_interaction",
                    "observation_ids": ["OBS-1"],
                    "domain": "utilities_water",
                    "priority": "high",
                    "recommended_action_id": "request_invert_depth_survey",
                    "uncertainty_category": "vertical_clearance_unverified",
                }],
            }),
        ]
        idx = {"n": 0}

        def _good_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return {
                "ok": True,
                "text": txt,
                "provider": "gemini",
                "provider_status": "inference_succeeded",
                "token_usage": {"input_tokens": 20, "output_tokens": 15, "total_tokens": 35},
                "error_reason": None,
            }

        with patch.object(ai_mod, "_invoke_llm", side_effect=_good_llm):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertGreaterEqual(res.get("model_selected_validated_tools", 0), 2)
        self.assertGreaterEqual(res.get("model_decisions_after_observation", 0), 1)
        self.assertTrue(res.get("final_model_synthesis_accepted"))
        self.assertEqual(res.get("inference_provenance"), "mocked_adapter")
        self.assertIn(res.get("execution_mode"), ("mocked_model_assisted", "mocked_hybrid"))
        from scripts.gemini_live_smoke import (
            evaluate_agentic_execution_quality,
            evaluate_live_inference_provenance,
            evaluate_multiturn_smoke_result,
        )
        # Mocked multi-step run passes orchestration quality, but MUST NOT pass live provenance!
        self.assertEqual(evaluate_agentic_execution_quality(res), [])
        self.assertTrue(len(evaluate_live_inference_provenance(res)) > 0)
        self.assertTrue(len(evaluate_multiturn_smoke_result(res)) > 0)


if __name__ == "__main__":
    unittest.main()
