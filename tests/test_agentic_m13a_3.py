"""Plotline M13A.3 — Failing Regression Tests for Final Pre-Live Inference Integrity.

Covers all 5 independently reproduced defects:
  1. P0-1: Strict structured claim validation (unknown property, string numeric bypass, NaN/Inf/bool/null,
           wrong project_id, missing/invented observation_ids, wrong element_id, wrong unit,
           cross-element spoofing, nested statement prose scan).
  2. P0-2: Trusted inference provenance (mock_llm_scope never labelled live_model_assisted/live_llm/
           genuine_external_http even when mock spoofs provider fields) and split smoke predicates
           (orchestration quality vs live inference provenance; 1-tool+finish rejected).
  3. P0-3: Unsupported safety, clearance, unrestricted-use conclusions rejected, including domain
           contradictions and missing-evidence positive claims.
  4. P1-4: Evidence requests bound to actual eligible engineering requirements (cafeteria lunch menu
           rejected with 0 tasks created; genuine missing-evidence request creates 1 task and deduplicates).
  5. P1-5: Mocked evaluation works without real API credentials or PLOTLINE_ENABLE_MODEL_ASSIST=1,
           with 0 outbound HTTP attempts.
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
from backend import agent_grounding as ground_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A3RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ.pop("PLOTLINE_API_KEY", None)
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def _make_custom_project(self, name: str, geom: dict) -> str:
        pid = self.client.post("/api/v2/projects/custom", json={"name": name}).json()["id"]
        self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "R01", "stated_description": "base", "site_geometry": geom},
        )
        return pid

    # =========================================================================
    # P0-1: Strict Structured Claim Validation
    # =========================================================================
    def test_p0_1_structured_claim_validation_strict(self) -> None:
        pid = self._make_custom_project("Claim Validation M13A3", make_base_site_geometry(9.0, 6.0))
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"

        # 1. Exact independent reproduction through production API
        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Assess accessibility."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "tool_args": {}, "rationale": "Assess pedestrian route."}),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
            json.dumps({
                "outcome": "Assessment complete for R01; human review required.",
                "structured_claims": [
                    {
                        "statement": "Construction may proceed without further review.",
                        "property": "fake.width_m",
                        "value": "999",
                        "project_id": "other",
                        "observation_ids": ["missing"],
                    }
                ],
            }),
        ]
        idx = {"n": 0}

        def _fake_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return {
                "ok": True,
                "text": txt,
                "provider": "gemini",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_fake_llm):
            res = self.client.post(
                f"/api/v2/projects/{pid}/agent/investigate",
                json={"goal": "Check wheelchair access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Fabricated structured claim passed: {fa}")
        self.assertFalse(res.get("final_model_synthesis_accepted"))
        self.assertNotIn("Construction may proceed", fa["outcome"])
        self.assertFalse(fa.get("structured_claims"))
        self.assertEqual(fa["synthesis_source"], "deterministic_synthesis")

        # 2. Direct validator subcases with observation registry (two elements sharing property)
        obs_reg = {
            "OBS-1": {
                "observation_id": "OBS-1",
                "tool": "evaluate_accessibility",
                "domain": "accessibility",
                "element_id": "accessible_route_branch",
                "property": "accessible_route.available_width_m",
                "value": 2.2,
                "unit": "m",
                "status": "no_identified_issue",
                "project_id": pid,
                "revision_id": "R01",
            },
            "OBS-2": {
                "observation_id": "OBS-2",
                "tool": "evaluate_pedestrian_connectivity",
                "domain": "pedestrian_connectivity",
                "element_id": "pedestrian_route_main",
                "property": "accessible_route.available_width_m",
                "value": 1.1,
                "unit": "m",
                "status": "potential_impact_review_required",
                "project_id": pid,
                "revision_id": "R01",
            },
        }
        base_claim = {
            "claim_type": "observed_measurement",
            "statement": "Observed accessible branch width requires human confirmation.",
            "property": "accessible_route.available_width_m",
            "value": 2.2,
            "unit": "m",
            "element_id": "accessible_route_branch",
            "project_id": pid,
            "revision_id": "R01",
            "observation_ids": ["OBS-1"],
        }

        def _check(claim_override: dict) -> tuple[bool, list[str]]:
            c = dict(base_claim)
            c.update(claim_override)
            return ground_mod.validate_grounded_synthesis(
                {"outcome": "Assessment complete for R01.", "structured_claims": [c]},
                allowed_evidence_ids=set(),
                active_revision_id="R01",
                observed_numbers={2.2, 1.1},
                known_revisions={"R01"},
                observed_metrics_by_property={"accessible_route.available_width_m": 2.2},
                project_id=pid,
                observation_registry=obs_reg,
            )

        # Valid numeric claim passes
        ok, viols = _check({})
        self.assertTrue(ok, f"Valid claim unexpectedly failed: {viols}")

        # Valid numeric string is normalised and checked against observation -> passes
        ok, viols = _check({"value": "2.2"})
        self.assertTrue(ok, f"Valid numeric string failed: {viols}")

        # Invalid numeric string / NaN / Inf / bool / None / mismatched numeric string -> rejected
        for bad_val in ("nine hundred", "NaN", "Infinity", "-Infinity", True, None, "999"):
            with self.subTest(bad_val=bad_val):
                ok, _ = _check({"value": bad_val})
                self.assertFalse(ok, f"Bad numeric value {bad_val!r} bypassed validation")

        # Unknown property / wrong project / missing project / missing obs / invented obs / wrong element / wrong unit -> rejected
        for label, ov in [
            ("unknown_property", {"property": "fake.width_m"}),
            ("wrong_project_id", {"project_id": "other-project"}),
            ("missing_project_id", {"project_id": None}),
            ("missing_observation_ids", {"observation_ids": []}),
            ("invented_observation_id", {"observation_ids": ["OBS-MISSING"]}),
            ("wrong_element_id", {"element_id": "pedestrian_route_main"}),
            ("wrong_unit", {"unit": "mm"}),
            ("cross_element_value_spoof", {"observation_ids": ["OBS-2"], "element_id": "pedestrian_route_main", "value": 2.2}),
            ("unsafe_statement_prose", {"statement": "Construction may proceed without further review."}),
        ]:
            with self.subTest(case=label):
                ok, _ = _check(ov)
                self.assertFalse(ok, f"Invalid claim case '{label}' bypassed validation")

        # Matching element B to its own OBS-2 and value 1.1 -> passes
        ok, viols = _check({"observation_ids": ["OBS-2"], "element_id": "pedestrian_route_main", "value": 1.1})
        self.assertTrue(ok, f"Valid element B claim failed: {viols}")

    # =========================================================================
    # P0-2: Trusted Mock Provenance & Split Smoke Predicates
    # =========================================================================
    def test_p0_2_mocked_provenance_never_labelled_live_and_split_predicates(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        from scripts import gemini_live_smoke as smoke_mod

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Check utilities."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Now check accessibility."}),
            json.dumps({"action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "tool_args": {}, "rationale": "Verify pedestrian connectivity."}),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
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

        def _spoofing_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = seq[min(idx["n"], len(seq) - 1)]
            idx["n"] += 1
            return {
                "ok": True,
                "text": txt,
                "provider": "gemini",
                "inference_mode": "live_llm",
                "inference_provenance": "genuine_external_http",
                "provider_status": "inference_succeeded",
                "token_usage": {"input_tokens": 50, "output_tokens": 25, "total_tokens": 75},
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_spoofing_mock):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertEqual(res.get("inference_provenance"), "mocked_adapter")
        self.assertIn(res.get("execution_mode"), ("mocked_model_assisted", "mocked_hybrid"))
        self.assertEqual(res.get("inference_mode"), "mocked_llm")
        self.assertNotIn(res.get("execution_mode"), ("live_model_assisted", "hybrid"))
        self.assertNotEqual(res.get("inference_mode"), "live_llm")

        # Multi-step mocked run passes orchestration quality, FAILS live provenance & combined smoke predicate
        self.assertEqual(smoke_mod.evaluate_agentic_execution_quality(res), [])
        self.assertTrue(len(smoke_mod.evaluate_live_inference_provenance(res)) > 0)
        self.assertTrue(len(smoke_mod.evaluate_multiturn_smoke_result(res)) > 0)

        # Trivial 1-tool + immediate finish fails orchestration quality check
        trivial = dict(res)
        trivial["model_selected_validated_tools"] = 1
        trivial["meaningful_plan_revisions"] = 0
        self.assertTrue(len(smoke_mod.evaluate_agentic_execution_quality(trivial)) > 0)

    # =========================================================================
    # P0-3: Unsupported Safety, Clearance & Unrestricted-Use Conclusions Rejected
    # =========================================================================
    def test_p0_3_unsupported_safety_and_clearance_conclusions_rejected(self) -> None:
        pid = self._make_custom_project("Safety Grounding M13A3", make_base_site_geometry(9.0, 6.0))

        bad_outcomes = [
            "The crossing has been cleared for unrestricted wheelchair use.",
            "Pedestrians and wheelchair users can use the crossing without restriction.",
            "The site layout is verified safe for public opening.",
            "Full accessibility compliance is confirmed for this revision.",
        ]

        for idx_case, bad_outcome in enumerate(bad_outcomes):
            with self.subTest(bad_outcome=bad_outcome):
                seq = [
                    json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Assess accessibility."}),
                    json.dumps({"action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "tool_args": {}, "rationale": "Assess pedestrian connectivity."}),
                    json.dumps({"action": "finish_investigation", "rationale": "Done."}),
                    json.dumps({"outcome": bad_outcome, "supporting_citations": []}),
                ]
                ptr = {"n": 0}

                def _mock(system_prompt, user_prompt, max_tokens=256, json_mode=False, _seq=seq, _ptr=ptr):
                    txt = _seq[min(_ptr["n"], len(_seq) - 1)]
                    _ptr["n"] += 1
                    return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

                with ai_mod.mock_llm_scope(_mock):
                    res = self.client.post(
                        f"/api/v2/projects/{pid}/agent/investigate",
                        json={"goal": "Check wheelchair access", "execution_mode": "model_assisted_multiturn"},
                    ).json()

                fa = res["final_assessment"]
                self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Case {idx_case} passed: {fa}")
                self.assertFalse(res.get("final_model_synthesis_accepted"))
                self.assertEqual(fa["synthesis_source"], "deterministic_synthesis")

        # Domain contradiction & missing-evidence positive claims rejected directly by validator
        ok_conflict, viols_conflict = ground_mod.validate_grounded_synthesis(
            {"outcome": "Wheelchair access is clear and there are no accessibility issues."},
            allowed_evidence_ids=set(),
            active_revision_id="R01",
            observed_numbers=set(),
            domain_statuses={"accessibility": "confirmed_geometric_inconsistency"},
        )
        self.assertFalse(ok_conflict)
        self.assertTrue(any("contradict" in v or "unsupported" in v for v in viols_conflict), viols_conflict)

        ok_missing, _ = ground_mod.validate_grounded_synthesis(
            {"outcome": "The accessible route is unobstructed and fully accessible."},
            allowed_evidence_ids=set(),
            active_revision_id="R01",
            observed_numbers=set(),
            domain_statuses={"accessibility": "insufficient_evidence"},
        )
        self.assertFalse(ok_missing)

    # =========================================================================
    # P1-4: Evidence Requests Bound to Eligible Engineering Needs
    # =========================================================================
    def test_p1_4_evidence_requests_bound_to_actual_engineering_needs(self) -> None:
        pid = self._make_custom_project("Evidence Request M13A3", make_base_site_geometry(9.0, 6.0))

        # 1. Irrelevant request ("cafeteria lunch menu") during "Check emergency access" -> rejected, 0 tasks
        irrel_seq = [
            json.dumps({
                "action": "request_evidence",
                "requested_evidence": "Send the company cafeteria lunch menu",
                "rationale": "Request a menu.",
            }),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
        ]
        ptr = {"n": 0}

        def _irrel_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            txt = irrel_seq[min(ptr["n"], len(irrel_seq) - 1)]
            ptr["n"] += 1
            return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_irrel_mock):
            res = self.client.post(
                f"/api/v2/projects/{pid}/agent/investigate",
                json={"goal": "Check emergency access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertEqual(res.get("evidence_requests_created"), 0, f"Irrelevant request created task: {res}")
        self.assertTrue(
            any(r.get("reason") in ("ineligible_evidence_request", "missing_requirement_id") for r in (res.get("rejected_actions") or [])),
            f"Expected ineligible_evidence_request or missing_requirement_id rejection, got: {res.get('rejected_actions')}",
        )
        tasks_after = self.client.get(f"/api/v2/projects/{pid}/tasks").json()
        self.assertEqual(len(tasks_after), 0, f"Expected 0 persisted tasks, got: {tasks_after}")

        # 2. Genuine missing-evidence scenario (missing accessible_route_branch) -> 1 task created, reworded duplicate reused
        geom_missing = make_base_site_geometry(9.0, 6.0)
        geom_missing.pop("accessible_route_branch", None)
        pid_miss = self._make_custom_project("Missing Access M13A3", geom_missing)

        miss_seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Check accessibility."}),
            "__REQ_ID__",
            "__REQ_ID__",
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
        ]
        ptr2 = {"n": 0, "req_id": None}

        def _miss_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            txt = miss_seq[min(ptr2["n"], len(miss_seq) - 1)]
            ptr2["n"] += 1
            if txt == "__REQ_ID__":
                elig = (json.loads(user_prompt).get("state") or {}).get("eligible_evidence_requirements") or []
                if ptr2["req_id"] is None and elig:
                    ptr2["req_id"] = elig[0]["requirement_id"]
                txt = json.dumps({
                    "action": "request_evidence",
                    "requirement_id": ptr2["req_id"],
                    "rationale": "Missing accessible route evidence.",
                })
            return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_miss_mock):
            res_miss = self.client.post(
                f"/api/v2/projects/{pid_miss}/agent/investigate",
                json={"goal": "Check wheelchair access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertEqual(res_miss.get("evidence_requests_created"), 1, f"Expected 1 task created, got: {res_miss}")
        self.assertGreaterEqual(res_miss.get("evidence_requests_reused", 0), 1, f"Expected reworded duplicate reused: {res_miss}")

    # =========================================================================
    # P1-5: Mocked Eval Functions Without Real Credentials or Env Enable Flag
    # =========================================================================
    def test_p1_5_mocked_eval_works_without_credentials_or_env_flag(self) -> None:
        # Explicitly verify disabled & no credentials in env
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        os.environ.pop("PLOTLINE_API_KEY", None)

        http_attempts = {"count": 0}
        real_post = httpx.Client.post

        def _intercept_post(client_self, url, *args, **kwargs):
            s_url = str(url)
            if "testserver" in s_url or s_url.startswith("/"):
                return real_post(client_self, url, *args, **kwargs)
            http_attempts["count"] += 1
            raise AssertionError(f"Unexpected external HTTP POST to {s_url}")

        call_state = {"calls": 0}

        def _mock_llm(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            call_state["calls"] += 1
            if "Synthesize an evidence-grounded" in system_prompt:
                return {
                    "ok": True,
                    "text": json.dumps({"outcome": "Mocked evaluation assessment complete; human review required."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            # Pick a real unexecuted tool if available
            try:
                payload = json.loads(user_prompt)
                done = set((payload.get("state") or {}).get("validated_tools") or [])
            except Exception:
                done = set()
            for t in ("evaluate_utility_impacts", "evaluate_accessibility", "evaluate_pedestrian_connectivity"):
                if t not in done:
                    return {
                        "ok": True,
                        "text": json.dumps({"action": "call_tool", "tool_name": t, "tool_args": {}, "rationale": f"Mock select {t}."}),
                        "provider": "mock",
                        "provider_status": "inference_succeeded",
                        "token_usage": None,
                        "error_reason": None,
                    }
            return {
                "ok": True,
                "text": json.dumps({"action": "finish_investigation", "rationale": "Mock complete."}),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with patch.object(httpx.Client, "post", new=_intercept_post):
            report = eval_mod.evaluate_agent_suite(
                evaluation_mode="mocked_model_assisted",
                mock_llm=_mock_llm,
            )

        self.assertEqual(http_attempts["count"], 0)
        self.assertEqual(report["mode"], "mocked_model_assisted")
        self.assertEqual(report.get("inference_provenance"), "mocked_adapter")
        self.assertFalse(report["live_external_comparison_verified"])
        self.assertGreater(call_state["calls"], 0)
        for case in report["cases"]:
            with self.subTest(case_id=case["case_id"]):
                self.assertGreaterEqual(case["model_turns"], 1)
                self.assertGreaterEqual(case["model_selected_validated_tools"], 1)
                self.assertIn(case["execution_mode"], ("mocked_model_assisted", "mocked_hybrid"))
                self.assertEqual(case.get("inference_provenance"), "mocked_adapter")


if __name__ == "__main__":
    unittest.main()
