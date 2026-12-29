"""Plotline M13B.2 — Failing Regression Tests for Final Provider Enforcement Corrections.

Covers:
  P0-1: Compositional nested investigation budget enforcement (min of parent, server, client, child)
  P0-2: Conservative token budget reservation when usage metadata is missing or partial (None=unlimited, 0=zero)
  P0-3: Atomic concurrent quota reservation under threading.Barrier (RPM=1, TPM, recovery after failure)
  P0-4: Post-dispatch live verification provenance (no live stamp on synthetic httpx.Response without network_stream)
  P1-5: Unified live smoke harness Mode A (single-run achievable) & Mode B (paired adaptation) + discover exit code
  P1-6: Server provider allowlist (PLOTLINE_ALLOWED_PROVIDERS), resume forwarding & authorized_providers exposure

Zero real external HTTP traffic or genuine credentials.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID


def _groq_json_resp(
    content: str,
    prompt_tokens: int | None = 100,
    completion_tokens: int | None = 40,
    req_id: str = "req_1",
    include_usage: bool = True,
) -> httpx.Response:
    body: dict = {
        "id": req_id,
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
    }
    if include_usage:
        um: dict = {}
        if prompt_tokens is not None:
            um["prompt_tokens"] = prompt_tokens
        if completion_tokens is not None:
            um["completion_tokens"] = completion_tokens
        if prompt_tokens is not None and completion_tokens is not None:
            um["total_tokens"] = prompt_tokens + completion_tokens
        if um:
            body["usage"] = um
    return httpx.Response(200, headers={"x-request-id": req_id}, json=body)


class AgenticM13B2RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        os.environ["PLOTLINE_ALLOW_PROVIDER_FALLBACK"] = "0"
        for k in (
            "PLOTLINE_API_KEY",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "GROK_BUILD_API_KEY",
            "PLOTLINE_FALLBACK_PROVIDER",
            "PLOTLINE_MAX_MODEL_CALLS",
            "PLOTLINE_ALLOWED_PROVIDERS",
            "PLOTLINE_GROQ_RPM",
            "PLOTLINE_GROQ_TPM",
            "PLOTLINE_GROQ_RPD",
            "PLOTLINE_GROQ_TPD",
            "PLOTLINE_ENFORCE_RATE_LIMITS",
        ):
            os.environ.pop(k, None)
        if hasattr(ai_mod, "reset_provider_quota_state"):
            ai_mod.reset_provider_quota_state()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        if hasattr(ai_mod, "reset_provider_quota_state"):
            ai_mod.reset_provider_quota_state()
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    # =========================================================================
    # P0-1: Compositional Nested Investigation Budget Enforcement
    # =========================================================================
    def test_p0_1_nested_budget_zero_server_and_client_under_parent_4(self) -> None:
        """Parent budget=4 must NOT override PLOTLINE_MAX_MODEL_CALLS=0 or client max_model_calls=0."""
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "0"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        hits = {"n": 0}
        real_handle = httpx.HTTPTransport.handle_request

        def _fake_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            hits["n"] += 1
            return _groq_json_resp(json.dumps({"action": "finish_investigation", "rationale": "ok"}))

        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            with ai_mod.investigation_budget_scope(max_calls=4):
                res = self.client.post(
                    f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                    json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn", "max_model_calls": 0},
                ).json()

        self.assertEqual(hits["n"], 0, f"Nested budget bypass allowed {hits['n']} HTTP requests under server/client max_model_calls=0!")
        self.assertEqual(res["investigation_trace"]["actual_http_attempts"], 0)

    def test_p0_1_nested_budget_stricter_child_and_parent_cap(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        hits = {"n": 0}

        def _fake_handle(transport_self, request: httpx.Request):
            hits["n"] += 1
            return _groq_json_resp("ok", prompt_tokens=10, completion_tokens=5)

        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            # Parent=4, child=1 -> at most 1 call in child, and parent records that 1 call
            with ai_mod.investigation_budget_scope(max_calls=4) as parent:
                with ai_mod.investigation_budget_scope(max_calls=1):
                    r1 = ai_mod._invoke_llm("s", "u", max_tokens=16)
                    r2 = ai_mod._invoke_llm("s", "u", max_tokens=16)
                self.assertTrue(r1["ok"])
                self.assertFalse(r2["ok"])
                self.assertEqual(parent.total_calls, 1)
                self.assertEqual(parent.remaining_calls(), 3)
            self.assertEqual(hits["n"], 1)

            # Parent=1, child=4 -> child cannot expand parent
            hits["n"] = 0
            with ai_mod.investigation_budget_scope(max_calls=1) as parent2:
                with ai_mod.investigation_budget_scope(max_calls=4):
                    c1 = ai_mod._invoke_llm("s", "u", max_tokens=16)
                    c2 = ai_mod._invoke_llm("s", "u", max_tokens=16)
                self.assertTrue(c1["ok"])
                self.assertFalse(c2["ok"])
                self.assertEqual(parent2.total_calls, 1)
            self.assertEqual(hits["n"], 1)

            # Parent=500 input tokens, child=60 input tokens -> child enforces 60
            hits["n"] = 0
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=500):
                with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=60):
                    t_res = ai_mod._invoke_llm("system", "A" * 240, max_tokens=16)
                self.assertFalse(t_res["ok"])
                self.assertEqual(t_res["error_category"], "input_token_budget_exceeded")
            self.assertEqual(hits["n"], 0)

            # Zero allowance blocks health and discovery even inside parent=4
            with ai_mod.investigation_budget_scope(max_calls=4):
                with ai_mod.investigation_budget_scope(max_calls=0):
                    h_res = ai_mod.check_provider_health(allow_active_check=True)
                    d_res = ai_mod.discover_gemini_models(allow_live_discovery=True)
                self.assertFalse(h_res.get("inference_attempted"))
                self.assertFalse(d_res.get("inference_attempted"))
            self.assertEqual(hits["n"], 0)

    # =========================================================================
    # P0-2: Conservative Token Budgets With Missing & Partial Usage
    # =========================================================================
    def test_p0_2_token_budget_missing_usage_retains_reservation(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        hits = {"n": 0}

        def _no_usage_handle(transport_self, request: httpx.Request):
            hits["n"] += 1
            return _groq_json_resp("ok", include_usage=False)

        prompt_200 = "X" * 200  # est_in ~ 71 + 8 + ~10 = ~89 tokens
        with patch.object(httpx.HTTPTransport, "handle_request", new=_no_usage_handle):
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=100, max_output_tokens=64) as bud:
                r1 = ai_mod._invoke_llm("sys", prompt_200, max_tokens=64)
                r2 = ai_mod._invoke_llm("sys", prompt_200, max_tokens=64)
                snap = bud.snapshot()

        self.assertTrue(r1["ok"])
        self.assertFalse(r2["ok"], "Second call must be blocked by conservative token reservation when usage metadata is absent!")
        self.assertEqual(hits["n"], 1)
        # Actual measured usage MUST stay None (never fabricated zero)
        self.assertIsNone(snap["input_tokens"])
        self.assertIsNone(snap["output_tokens"])
        self.assertIsNone(snap["total_tokens"])
        # Conservative effective consumption MUST be retained
        self.assertGreater(snap["effective_input_tokens"], 0)
        self.assertGreater(snap["effective_output_tokens"], 0)

    def test_p0_2_partial_usage_and_unlimited_vs_zero(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        def _partial_handle(transport_self, request: httpx.Request):
            # Returns input usage only (no completion_tokens)
            return _groq_json_resp("ok", prompt_tokens=120, completion_tokens=None, include_usage=True)

        with patch.object(httpx.HTTPTransport, "handle_request", new=_partial_handle):
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=100, max_output_tokens=50) as bud:
                r1 = ai_mod._invoke_llm("s", "u", max_tokens=50)
                snap = bud.snapshot()
        self.assertTrue(r1["ok"])
        self.assertEqual(snap["input_tokens"], 120)
        self.assertEqual(snap["input_overshoot"], 20)
        self.assertIsNone(snap["output_tokens"])
        self.assertEqual(snap["effective_output_tokens"], 50)

        # Explicit 0 means zero allowance, None means unlimited
        with patch.object(httpx.HTTPTransport, "handle_request", new=_partial_handle):
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=0, max_output_tokens=50):
                r_zero = ai_mod._invoke_llm("s", "u", max_tokens=16)
            self.assertFalse(r_zero["ok"])
            self.assertEqual(r_zero["error_category"], "input_token_budget_exceeded")

            with ai_mod.investigation_budget_scope(max_calls=None, max_input_tokens=None, max_output_tokens=None):
                r_unl = ai_mod._invoke_llm("s", "u", max_tokens=16)
            self.assertTrue(r_unl["ok"])

    # =========================================================================
    # P0-3: Atomic Concurrent Quota Reservation
    # =========================================================================
    def test_p0_3_concurrent_rpm_1_allows_only_one_dispatch(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"
        os.environ["PLOTLINE_GROQ_RPM"] = "1"
        os.environ["PLOTLINE_GROQ_TPM"] = "10000"
        ai_mod.reset_provider_quota_state()

        barrier = threading.Barrier(2)
        lock = threading.Lock()
        hits = {"n": 0}
        results: list[dict] = []

        def _sim_handler(request: httpx.Request) -> httpx.Response:
            with lock:
                hits["n"] += 1
            return _groq_json_resp("ok", prompt_tokens=10, completion_tokens=5)

        sim_transport = httpx.MockTransport(_sim_handler)

        def _worker():
            with ai_mod.simulated_http_transport_scope(sim_transport):
                with ai_mod.investigation_budget_scope(max_calls=2):
                    barrier.wait(timeout=5.0)
                    res = ai_mod._invoke_llm("sys", "user", max_tokens=16)
                    with lock:
                        results.append(res)

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        self.assertEqual(len(results), 2)
        ok_count = sum(1 for r in results if r.get("provider_status") == "inference_succeeded")
        rl_count = sum(1 for r in results if r.get("provider_status") == "rate_limited")
        self.assertEqual(hits["n"], 1, f"Atomic RPM=1 violated: {hits['n']} HTTP requests dispatched!")
        self.assertEqual(ok_count, 1)
        self.assertEqual(rl_count, 1)

    def test_p0_3_concurrent_tpm_and_failure_reconciliation(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"
        os.environ["PLOTLINE_GROQ_RPM"] = "10"
        os.environ["PLOTLINE_GROQ_TPM"] = "120"
        ai_mod.reset_provider_quota_state()

        barrier = threading.Barrier(2)
        lock = threading.Lock()
        hits = {"n": 0}
        results: list[dict] = []

        def _sim_handler(request: httpx.Request) -> httpx.Response:
            with lock:
                hits["n"] += 1
            return _groq_json_resp("ok", prompt_tokens=20, completion_tokens=10)

        sim_transport = httpx.MockTransport(_sim_handler)

        def _worker():
            with ai_mod.simulated_http_transport_scope(sim_transport):
                with ai_mod.investigation_budget_scope(max_calls=2):
                    barrier.wait(timeout=5.0)
                    res = ai_mod._invoke_llm("sys", "Y" * 160, max_tokens=40)
                    with lock:
                        results.append(res)

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        self.assertEqual(hits["n"], 1, f"Atomic TPM reservation violated: {hits['n']} HTTP requests!")

        # Failure reconciliation should not leak reservation tokens
        ai_mod.reset_provider_quota_state()
        ok_r, reason_r, handle = ai_mod._QUOTA_TRACKER.reserve("groq", "openai/gpt-oss-120b", est_input_tokens=60, reserved_output_tokens=40)
        self.assertTrue(ok_r)
        ai_mod._QUOTA_TRACKER.reconcile(handle, failed=True)
        # Re-reserving full TPM=120 should succeed because failed attempt released tokens
        ok_r2, _, _ = ai_mod._QUOTA_TRACKER.reserve("groq", "openai/gpt-oss-120b", est_input_tokens=60, reserved_output_tokens=40)
        self.assertTrue(ok_r2)

    # =========================================================================
    # P0-4: Post-Dispatch Live Verification Provenance
    # =========================================================================
    def test_p0_4_live_authorized_synthetic_response_not_validated_live(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        def _fake_post(self_client, url, *args, **kwargs):
            # Manually constructed Response has NO network_stream TLS socket extension!
            resp = _groq_json_resp("ok", prompt_tokens=10, completion_tokens=5)
            resp._request = httpx.Request("POST", url)
            return resp

        with patch.object(httpx.Client, "post", new=_fake_post):
            with ai_mod.live_inference_scope(authorized=True), ai_mod.investigation_budget_scope(max_calls=1):
                res = ai_mod._invoke_llm("s", "u", max_tokens=16)

        self.assertTrue(res["ok"])
        self.assertNotEqual(
            res.get("inference_provenance"),
            "validated_live_inference",
            "Synthetic httpx.Response without real network_stream MUST NOT be stamped validated_live_inference!",
        )
        self.assertEqual(res.get("inference_provenance"), "external_http_unverified")

    def test_p0_4_simulated_transport_scope_overrides_live_scope(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"
        sim = httpx.MockTransport(lambda req: _groq_json_resp("ok", prompt_tokens=10, completion_tokens=5))
        with ai_mod.live_inference_scope(authorized=True), ai_mod.simulated_http_transport_scope(sim), ai_mod.investigation_budget_scope(max_calls=1):
            res = ai_mod._invoke_llm("s", "u", max_tokens=16)
        self.assertEqual(res.get("inference_provenance"), "simulated_http_transport")

    def test_p0_4_gemini_smoke_provenance_predicate_updated(self) -> None:
        from scripts import gemini_live_smoke as gsm

        self.assertEqual(
            gsm.evaluate_live_inference_provenance({
                "inference_provenance": "validated_live_inference",
                "execution_mode": "live_model_assisted",
                "inference_mode": "live_llm",
            }),
            [],
        )
        self.assertTrue(
            gsm.evaluate_live_inference_provenance({
                "inference_provenance": "external_http_unverified",
                "execution_mode": "live_model_assisted",
                "inference_mode": "live_llm",
            })
        )
        self.assertTrue(
            gsm.evaluate_live_inference_provenance({
                "inference_provenance": "simulated_http_transport",
                "execution_mode": "live_model_assisted",
                "inference_mode": "live_llm",
            })
        )

    # =========================================================================
    # P1-5: Smoke Harness Mode A (Single Run) & Mode B (Paired Adaptation)
    # =========================================================================
    def test_p1_5_smoke_mode_a_and_mode_b_synthetic_unit_fixtures(self) -> None:
        """NOTE: Synthetic unit-test fixtures only — NOT live provider verification."""
        from scripts import provider_live_smoke as smoke_mod

        valid_single = {
            "provider_status": "inference_succeeded",
            "inference_provenance": "validated_live_inference",
            "final_model_synthesis_accepted": True,
            "steps": [{"tool": "evaluate_accessibility", "execution_status": "succeeded", "observation_status": "complete"}],
            "model_decisions_after_observation": 1,
            "final_assessment": {"grounding_status": "verified_model_grounded"},
            "stopping_reason": "goal_satisfied",
            "objective_outcomes": {"accessibility": "satisfied"},
            "unresolved_objectives": {},
            "investigation_trace": {"actual_http_attempts": 2},
        }
        mode_a = smoke_mod.evaluate_live_smoke_dimensions(valid_single, max_calls=4)
        self.assertTrue(mode_a["single_run_passed"])
        self.assertTrue(mode_a["overall_passed"])
        self.assertFalse(mode_a["adaptive_behaviour_verified"])
        self.assertFalse(mode_a["full_agent_verification_passed"])
        self.assertEqual(mode_a["dimensions"]["observation_dependent_behaviour"]["status"], "unverified")

        # Mode B positive paired adaptation (synthetic unit fixture with genuine post-observation model decisions)
        complete_case = {
            **valid_single,
            "goal": "Check wheelchair accessibility and pedestrian connectivity.",
            "provider": "groq",
            "model": "openai/gpt-oss-120b",
            "requested_execution_mode": "model_assisted_multiturn",
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-1"]},
                {"source": "model", "action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "after_observation": True, "observation_ids": ["OBS-1"]},
            ],
        }
        missing_case = {
            **complete_case,
            "stopping_reason": "insufficient_evidence",
            "objective_outcomes": {"accessibility": "blocked_missing_evidence"},
            "unresolved_objectives": {"accessibility": "missing_geometry"},
            "missing_evidence": [{"requirement_id": "REQ-ACCESS-GEOM"}],
            "evidence_requests_created": 1,
            "model_decisions_after_observation": 2,
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-2"]},
                {"source": "model", "action": "request_evidence", "requirement_id": "REQ-ACCESS-GEOM", "after_observation": True, "observation_ids": ["OBS-2"]},
            ],
        }
        paired_pos = smoke_mod.evaluate_paired_adaptation(complete_case, missing_case, max_calls=4)
        self.assertTrue(paired_pos["adaptive_behaviour_verified"])
        self.assertTrue(paired_pos["full_agent_verification_passed"])

        # Mode B negative (identical outputs show zero adaptation)
        paired_neg = smoke_mod.evaluate_paired_adaptation(complete_case, dict(complete_case), max_calls=4)
        self.assertFalse(paired_neg["adaptive_behaviour_verified"])
        self.assertFalse(paired_neg["full_agent_verification_passed"])

        # Offline --paired-adaptation makes 0 network calls and exits 0
        rc_off = smoke_mod.main(["--provider", "groq", "--paired-adaptation"])
        self.assertEqual(rc_off, 0)

        # --discover-models failure returns non-zero exit code
        os.environ["GEMINI_API_KEY"] = "gem_DUMMY_KEY"
        with patch.object(smoke_mod, "discover_gemini_models", return_value={"ok": False, "provider": "gemini", "models": [], "reason": "auth_error"}):
            rc_disc = smoke_mod.main(["--provider", "gemini", "--authorize-live", "--discover-models"])
        self.assertNotEqual(rc_disc, 0)

    def test_p0_paired_adaptation_rejects_false_positives_all_9_cases(self) -> None:
        """All 9 required regression cases for scripts/provider_live_smoke.py evaluate_paired_adaptation."""
        from scripts import provider_live_smoke as smoke_mod

        base = {
            "goal": "Check wheelchair accessibility and pedestrian connectivity.",
            "provider": "groq",
            "model": "openai/gpt-oss-120b",
            "requested_execution_mode": "model_assisted_multiturn",
            "provider_status": "inference_succeeded",
            "inference_provenance": "validated_live_inference",
            "final_model_synthesis_accepted": True,
            "steps": [{"tool": "evaluate_accessibility", "execution_status": "succeeded", "observation_status": "complete"}],
            "model_decisions_after_observation": 1,
            "final_assessment": {"grounding_status": "verified_model_grounded"},
            "stopping_reason": "goal_satisfied",
            "objective_outcomes": {"accessibility": "satisfied"},
            "unresolved_objectives": {},
            "investigation_trace": {"actual_http_attempts": 2},
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-1"]},
                {"source": "model", "action": "call_tool", "tool_name": "evaluate_accessibility", "after_observation": True, "observation_ids": ["OBS-1"]},
            ],
        }

        # 1. Identical model decisions with different stopping reasons
        r1_b = {**base, "stopping_reason": "budget_exhausted"}
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r1_b)["adaptive_behaviour_verified"])
        r1_b2 = {**base, "stopping_reason": "insufficient_evidence"}
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r1_b2)["adaptive_behaviour_verified"])

        # 2. Identical model decisions with different deterministic outcomes & missing-evidence count
        r2_b = {**base, "objective_outcomes": {"accessibility": "blocked_missing_evidence"}, "missing_evidence": [{"requirement_id": "R1"}]}
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r2_b)["adaptive_behaviour_verified"])

        # 3. Budget exhaustion in one investigation
        r3_b = {
            **base,
            "stopping_reason": "budget_exhausted",
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-2"]},
                {"source": "model", "action": "request_evidence", "requirement_id": "REQ-ACCESS", "after_observation": True, "observation_ids": ["OBS-2"]},
            ],
        }
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r3_b)["adaptive_behaviour_verified"])

        # 4. Provider failure in one investigation
        r4_b = {**r3_b, "stopping_reason": "insufficient_evidence", "provider_status": "inference_failed"}
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r4_b)["adaptive_behaviour_verified"])

        # 5. Different irrelevant tool choices
        r5_b = {
            **base,
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-2"]},
                {"source": "model", "action": "call_tool", "tool_name": "unrelated_weather_lookup", "after_observation": True, "observation_ids": ["OBS-2"]},
            ],
        }
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r5_b)["adaptive_behaviour_verified"])

        # 6. Genuine model-selected missing evidence investigation after observation
        r6_b = {
            **base,
            "stopping_reason": "insufficient_evidence",
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-2"]},
                {"source": "model", "action": "request_evidence", "requirement_id": "REQ-ACCESS-GEOM", "after_observation": True, "observation_ids": ["OBS-2"]},
            ],
        }
        res6 = smoke_mod.evaluate_paired_adaptation(base, r6_b)
        self.assertTrue(res6["adaptive_behaviour_verified"])
        self.assertEqual(res6["status"], "passed")

        # 7. Genuine model-selected conflict investigation (different relevant tool / plan revision)
        r7_b = {
            **base,
            "model_decisions": [
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-3"]},
                {"source": "model", "action": "call_tool", "tool_name": "evaluate_utility_impacts", "after_observation": True, "observation_ids": ["OBS-3"]},
            ],
        }
        res7 = smoke_mod.evaluate_paired_adaptation(base, r7_b)
        self.assertTrue(res7["adaptive_behaviour_verified"])
        self.assertEqual(res7["status"], "passed")

        # 8. Different decisions made BEFORE observing changed evidence
        r8_b = {
            **base,
            "model_decisions": [
                {"source": "model", "action": "request_evidence", "requirement_id": "REQ-ACCESS-GEOM", "after_observation": False},
                {"source": "tool", "event": "tool_observation", "observation_ids": ["OBS-2"]},
            ],
        }
        self.assertFalse(smoke_mod.evaluate_paired_adaptation(base, r8_b)["adaptive_behaviour_verified"])

        # 9. Missing or incomplete model decision records -> unverified
        r9_b = {**base, "model_decisions": []}
        res9 = smoke_mod.evaluate_paired_adaptation(base, r9_b)
        self.assertFalse(res9["adaptive_behaviour_verified"])
        self.assertEqual(res9["status"], "unverified")

    # =========================================================================
    # P1-6: Server Provider Allowlist & Resume Forwarding
    # =========================================================================
    def test_p1_6_provider_allowlist_and_resume_forwarding(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_GROQ"
        os.environ["GEMINI_API_KEY"] = "gem_DUMMY_GEM"
        os.environ["PLOTLINE_ALLOWED_PROVIDERS"] = "groq"

        info = ai_mod.get_provider_info()
        self.assertIn("groq", info.get("authorized_providers", []))
        self.assertIn("deterministic_fallback", info.get("authorized_providers", []))
        self.assertNotIn("gemini", info.get("authorized_providers", []))

        # Disallowed provider rejected with HTTP 403 on investigate
        r_dis = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
            json={"goal": "Check water", "execution_mode": "model_assisted_multiturn", "provider": "gemini"},
        )
        self.assertEqual(r_dis.status_code, 403)

        # Unknown provider still rejected with HTTP 422
        r_unk = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
            json={"goal": "Check water", "execution_mode": "model_assisted_multiturn", "provider": "unknown_xyz"},
        )
        self.assertEqual(r_unk.status_code, 422)

        # Create an offline run, then resume with disallowed provider (403) and with max_model_calls=0 (0 HTTP)
        r_base = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
            json={"goal": "Check water utility conflicts", "execution_mode": "offline_deterministic"},
        ).json()
        run_id = r_base["id"]

        r_res_dis = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/agent/runs/{run_id}/resume",
            json={"execution_mode": "model_assisted_multiturn", "provider": "gemini"},
        )
        self.assertEqual(r_res_dis.status_code, 403)

        hits = {"n": 0}
        real_handle = httpx.HTTPTransport.handle_request

        def _fake_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            hits["n"] += 1
            return _groq_json_resp(json.dumps({"action": "finish_investigation", "rationale": "ok"}))

        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            r_res_0 = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/runs/{run_id}/resume",
                json={"execution_mode": "model_assisted_multiturn", "provider": "groq", "max_model_calls": 0},
            ).json()
        self.assertEqual(hits["n"], 0)
        self.assertEqual(r_res_0["investigation_trace"]["actual_http_attempts"], 0)


if __name__ == "__main__":
    unittest.main()
