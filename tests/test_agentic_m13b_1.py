"""Plotline M13B.1 — Failing Regression Tests for Production Provider Enforcement,
Truthful Inference Provenance, Token Budgets, Health Auth, Ledger & Scenario D.

Covers items A-Z through the real FastAPI endpoints and production engineering functions.
Zero real external HTTP traffic or genuine credentials.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import agent_eval as eval_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID


def _groq_json_resp(content: str, prompt_tokens: int = 100, completion_tokens: int = 40, req_id: str = "req_1") -> httpx.Response:
    return httpx.Response(
        200,
        headers={"x-request-id": req_id, "x-ratelimit-remaining-requests": "9", "x-ratelimit-remaining-tokens": "7860"},
        json={
            "id": req_id,
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
        },
    )


def _gemini_json_resp(text: str, prompt_tokens: int = 12, completion_tokens: int = 8) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": prompt_tokens, "candidatesTokenCount": completion_tokens, "totalTokenCount": prompt_tokens + completion_tokens},
        },
    )


class AgenticM13B1RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        os.environ["PLOTLINE_ALLOW_PROVIDER_FALLBACK"] = "0"
        for k in ("PLOTLINE_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "GROK_BUILD_API_KEY", "PLOTLINE_FALLBACK_PROVIDER", "PLOTLINE_MAX_MODEL_CALLS"):
            os.environ.pop(k, None)
        if hasattr(ai_mod, "reset_provider_quota_state"):
            ai_mod.reset_provider_quota_state()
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
    # A-G: Production Investigation Budget Enforcement
    # =========================================================================
    def test_a_b_c_d_e_production_budget_enforcement(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        hits = {"n": 0}
        real_handle = httpx.HTTPTransport.handle_request

        def _fake_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            hits["n"] += 1
            return _groq_json_resp(json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Check water utility."}))

        # A: Server max_model_calls=1 -> at most 1 actual HTTP attempt
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()
        self.assertLessEqual(hits["n"], 1, f"Budget=1 allowed {hits['n']} actual HTTP requests!")
        self.assertEqual(res["investigation_trace"]["actual_http_attempts"], hits["n"])
        # K: Un-scoped monkeypatched HTTPTransport MUST NOT be labelled validated_live_inference or genuine_external_http!
        self.assertNotIn(res.get("inference_provenance"), ("validated_live_inference", "genuine_external_http"), f"Simulated HTTP falsely stamped live: {res.get('inference_provenance')}")

        # B: Server max_model_calls=0 -> 0 outbound model, health & discovery attempts
        hits["n"] = 0
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "0"
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            res0 = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()
            with ai_mod.investigation_budget_scope(max_calls=0):
                h_res = ai_mod.check_provider_health(allow_active_check=True)
                d_res = ai_mod.discover_gemini_models(allow_live_discovery=True)
        self.assertEqual(hits["n"], 0, f"Budget=0 allowed {hits['n']} outbound HTTP calls!")
        self.assertFalse(h_res.get("inference_attempted"))
        self.assertFalse(d_res.get("inference_attempted"))
        self.assertEqual(res0["investigation_trace"]["actual_http_attempts"], 0)

        # C & D: Client can reduce (1 < 4) but NEVER increase (10 > 2) server ceiling
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "2"
        hits["n"] = 0
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn", "max_model_calls": 10},
            )
        self.assertLessEqual(hits["n"], 2, f"Client raised server budget=2 to {hits['n']}!")

        # E: Nested investigation_budget_scope cannot expand parent allowance
        hits["n"] = 0
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            with ai_mod.investigation_budget_scope(max_calls=1):
                with ai_mod.investigation_budget_scope(max_calls=10):
                    ai_mod._invoke_llm("s", "u")
                    ai_mod._invoke_llm("s", "u")
        self.assertEqual(hits["n"], 1, f"Nested scope bypassed parent budget=1: {hits['n']} calls")

    # =========================================================================
    # H-J: Input & Output Token Budgets + No Fabricated Zero Usage
    # =========================================================================
    def test_h_i_j_token_budgets_and_missing_usage(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"

        seen = {"n": 0, "max_tokens": None}
        real_handle = httpx.HTTPTransport.handle_request

        def _fake_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            seen["n"] += 1
            body = json.loads(request.content.decode("utf-8"))
            seen["max_tokens"] = body.get("max_tokens")
            return _groq_json_resp("ok", prompt_tokens=10, completion_tokens=5)

        # H: Tiny input budget rejects oversized prompt BEFORE dispatch
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=2, max_output_tokens=100):
                r_tiny = ai_mod._invoke_llm("system prompt here", "A" * 400, max_tokens=50)
        self.assertFalse(r_tiny["ok"])
        self.assertEqual(r_tiny["error_category"], "input_token_budget_exceeded")
        self.assertEqual(seen["n"], 0, "Oversized prompt was dispatched despite tiny input budget!")

        # I: Output token limit clamped to remaining output capacity
        with patch.object(httpx.HTTPTransport, "handle_request", new=_fake_handle):
            with ai_mod.investigation_budget_scope(max_calls=4, max_input_tokens=4000, max_output_tokens=64):
                r_clamp = ai_mod._invoke_llm("s", "u", max_tokens=500)
        self.assertTrue(r_clamp["ok"])
        self.assertLessEqual(seen["max_tokens"], 64, f"Output tokens not clamped: {seen['max_tokens']}")

        # J: Missing usage metadata leaves None (no fabricated zeros)
        def _no_usage_handle(transport_self, request: httpx.Request):
            return httpx.Response(200, json={"id": "req_nu", "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

        with patch.object(httpx.HTTPTransport, "handle_request", new=_no_usage_handle):
            with ai_mod.investigation_budget_scope(max_calls=4):
                r_nu = ai_mod._invoke_llm("s", "u", max_tokens=64)
        self.assertIsNone(r_nu["input_tokens"])
        self.assertIsNone(r_nu["output_tokens"])
        self.assertIsNone(r_nu["total_tokens"])

    # =========================================================================
    # K-N: Unified Live Smoke Positive Predicates
    # =========================================================================
    def test_k_l_m_n_smoke_evaluator_positive_predicates(self) -> None:
        from scripts import provider_live_smoke as smoke_mod

        fake_inv = {
            "provider_status": "unknown_status",
            "inference_provenance": "simulated_http_transport",
            "final_model_synthesis_accepted": True,
            "steps": [{"tool": "evaluate_utility_impacts", "execution_status": "failed", "observation_status": "tool_error"}],
            "model_decisions_after_observation": 1,
            "final_assessment": {"grounding_status": "verified_model_grounded"},
            "stopping_reason": "goal_satisfied",
            "objective_outcomes": {"utility": "satisfied"},
            "unresolved_objectives": {},
            "investigation_trace": {},
        }
        res = smoke_mod.evaluate_live_smoke_dimensions(fake_inv, max_calls=4)
        dims = res["dimensions"]
        self.assertEqual(dims["provider_authenticated"]["status"], "failed")
        self.assertEqual(dims["genuine_inference_provenance"]["status"], "failed")
        self.assertEqual(dims["real_tool_execution"]["status"], "failed")
        self.assertEqual(dims["observation_dependent_behaviour"]["status"], "unverified")
        self.assertEqual(dims["budget_compliance"]["status"], "failed")
        self.assertFalse(res["overall_passed"])

    # =========================================================================
    # O-S, U-V, X: Provider Selection, Health Auth, Ledger Tokens & Scenario D
    # =========================================================================
    def test_o_p_r_s_u_v_x_provider_selection_health_ledger_and_scenario_d(self) -> None:
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_GROQ"
        os.environ["GEMINI_API_KEY"] = "gem_DUMMY_GEM"
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "2"

        # P: Unknown provider -> HTTP 422
        r_bad = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
            json={"goal": "Check water", "execution_mode": "model_assisted_multiturn", "provider": "nonexistent_prov"},
        )
        self.assertEqual(r_bad.status_code, 422)

        # O & U & V: Explicit provider="groq" routes to Groq and normalizes prompt/completion tokens
        seen_urls: list[str] = []
        seen_headers: list[dict] = []
        real_handle = httpx.HTTPTransport.handle_request

        def _multi_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            seen_urls.append(str(request.url))
            seen_headers.append(dict(request.headers))
            if "api.groq.com" in str(request.url):
                if request.method == "GET":
                    return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-120b"}]})
                return _groq_json_resp(json.dumps({"action": "finish_investigation", "rationale": "ok"}), prompt_tokens=30, completion_tokens=12)
            if "generativelanguage.googleapis.com" in str(request.url):
                if request.method == "GET":
                    return httpx.Response(200, json={"name": "models/gemini-2.5-flash"})
                return _gemini_json_resp(json.dumps({"action": "finish_investigation", "rationale": "ok"}), prompt_tokens=20, completion_tokens=9)
            return httpx.Response(404, json={})

        with patch.object(httpx.HTTPTransport, "handle_request", new=_multi_handle):
            # O: Request groq
            res_g = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn", "provider": "groq"},
            ).json()
            # R & S: Health checks for groq & gemini (no Gemini key in URL!)
            hg = ai_mod.check_provider_health(allow_active_check=True, provider_override="groq")
            hm = ai_mod.check_provider_health(allow_active_check=True, provider_override="gemini")

        self.assertTrue(any("api.groq.com" in u for u in seen_urls), seen_urls)
        self.assertEqual(hg["status"], "available")
        self.assertEqual(hm["status"], "available")
        gem_urls = [u for u in seen_urls if "generativelanguage.googleapis.com" in u]
        self.assertTrue(all("key=" not in u for u in gem_urls), f"Gemini key leaked in URL: {gem_urls}")
        # Ledger token normalization (no 0 input alongside non-zero total!)
        tu = res_g["investigation_trace"]["token_usage"]
        self.assertIsNotNone(tu)
        self.assertEqual(tu["input_tokens"], 30)
        self.assertEqual(tu["output_tokens"], 12)
        self.assertEqual(tu["total_tokens"], 42)
        self.assertTrue(len(res_g.get("invocation_ledger") or []) >= 1)

        # W: Persisted trace survives reload via GET /runs
        runs = self.client.get(f"/api/v2/projects/{PROJECT_ID}/agent/runs").json()
        self.assertTrue(any(r["id"] == res_g["id"] and r.get("invocation_ledger") for r in runs))

        # X: Shared prepare_m13b_scenario_db() genuinely removes accessible_route_branch for Scenario D
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            conn = sqlite3.connect(p / "sc_d.sqlite3")
            try:
                from backend.migrations import migrate
                migrate(conn)
                meta = eval_mod.prepare_m13b_scenario_db(conn, p, "D")
                self.assertTrue(meta["preconditions_verified"])
                row = conn.execute("SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id='REV-07'", (PROJECT_ID,)).fetchone()
                geom = json.loads(row[0])
                self.assertNotIn("accessible_route_branch", geom)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
