"""Plotline M13B — Regression Tests for Grounding Compatibility, Historical Contradictions,
Multi-Provider Adapters (Groq & Gemini), Credential Isolation, Request Budgets & Traces.

All external HTTP calls are intercepted/mocked. Zero real network requests or credentials.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from backend import agent_eval as eval_mod
from backend import agent_grounding as ground_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


def _make_mock_http_response(status_code: int, json_body: dict, headers: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.json.return_value = json_body
    if status_code >= 400:
        req = httpx.Request("POST", "https://example.invalid")
        raw_resp = httpx.Response(status_code, headers=headers or {}, json=json_body, request=req)
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}", request=req, response=raw_resp
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


class AgenticM13BRegressionTests(unittest.TestCase):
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

    def _make_custom_project(self, name: str, geom: dict, rev_code: str = "R01") -> str:
        pid = self.client.post("/api/v2/projects/custom", json={"name": name}).json()["id"]
        self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": rev_code, "stated_description": "base", "site_geometry": geom},
        )
        return pid

    def _insert_response(
        self,
        pid: str,
        rid: str,
        *,
        title: str,
        discipline: str,
        drawing: str | None,
        revision: str | None,
        text: str,
        classification: str,
        target_finding_id: str | None = None,
    ) -> None:
        db_path = Path(self.tmp.name) / "plotline.sqlite3"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                """INSERT INTO v2_responses
                   (id, project_id, document_id, title, issuing_discipline, referenced_drawing,
                    referenced_revision, response_text, classification, extracted_conditions,
                    target_finding_id, recommended_state, explanation, is_fictional_demo,
                    inference_mode, created_at)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, '[]', ?, 'reassessment_required', 'test', 1, 'deterministic_fallback', '2026-01-01T00:00:00+00:00')""",
                (rid, pid, title, discipline, drawing, revision, text, classification, target_finding_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _run_al_safa_with_synthesis(self, synth_payload: dict) -> dict:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        def _mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "Synthesize a constrained structured" in system_prompt:
                return {"ok": True, "text": json.dumps(synth_payload), "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            data = json.loads(user_prompt)
            done = set((data.get("state") or {}).get("validated_tools") or [])
            for t in ("evaluate_utility_impacts", "evaluate_accessibility", "evaluate_pedestrian_connectivity"):
                if t not in done:
                    return {"ok": True, "text": json.dumps({"action": "call_tool", "tool_name": t, "tool_args": {}, "rationale": f"Inspect {t}."}), "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}
            return {"ok": True, "text": json.dumps({"action": "finish_investigation", "rationale": "Done."}), "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_mock):
            return self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            ).json()

    # =========================================================================
    # P0-1 (A-E): Structured Interpretation Compatibility Validation
    # =========================================================================
    def test_p0_1_a_to_e_interpretation_compatibility(self) -> None:
        from scripts import gemini_live_smoke as smoke_mod

        # A: Exact independent reproduction
        res_a = self._run_al_safa_with_synthesis({
            "interpretations": [{
                "interpretation_type": "review_utility_interaction",
                "observation_ids": ["OBS-1"],
                "domain": "emergency_access",
                "recommended_action_id": "review_emergency_corridor",
                "uncertainty_category": "missing_geometry_layer",
                "requirement_id": "REQ-FAKE",
                "alternative_id": "ALT-FAKE",
            }]
        })
        fa_a = res_a["final_assessment"]
        self.assertNotEqual(fa_a["grounding_status"], "verified_model_grounded", f"Incompatible interpretation passed: {fa_a}")
        self.assertFalse(res_a.get("final_model_synthesis_accepted"))
        self.assertTrue(len(smoke_mod.evaluate_agentic_execution_quality(res_a)) > 0)

        # B/C/D: Incompatible action, fake requirement_id, fake alternative_id, unsupported missing_geometry_layer
        for label, item in [
            ("incompatible_action", {"interpretation_type": "review_utility_interaction", "observation_ids": ["OBS-1"], "domain": "utilities_water", "recommended_action_id": "review_emergency_corridor"}),
            ("fake_req_id", {"interpretation_type": "review_utility_interaction", "observation_ids": ["OBS-1"], "domain": "utilities_water", "recommended_action_id": "request_invert_depth_survey", "requirement_id": "REQ-FAKE-999"}),
            ("fake_alt_id", {"interpretation_type": "review_utility_interaction", "observation_ids": ["OBS-1"], "domain": "utilities_water", "recommended_action_id": "request_invert_depth_survey", "alternative_id": "ALT-FAKE-999"}),
            ("unsupported_missing_geom", {"interpretation_type": "review_utility_interaction", "observation_ids": ["OBS-1"], "domain": "utilities_water", "recommended_action_id": "request_invert_depth_survey", "uncertainty_category": "missing_geometry_layer"}),
        ]:
            with self.subTest(case=label):
                r = self._run_al_safa_with_synthesis({"interpretations": [item]})
                self.assertNotEqual(r["final_assessment"]["grounding_status"], "verified_model_grounded", f"{label} passed")

        # E: Valid compatible interpretation
        res_e = self._run_al_safa_with_synthesis({
            "interpretations": [{
                "interpretation_type": "review_utility_interaction",
                "observation_ids": ["OBS-1"],
                "domain": "utilities_water",
                "priority": "high",
                "recommended_action_id": "request_invert_depth_survey",
                "uncertainty_category": "vertical_clearance_unverified",
            }]
        })
        self.assertEqual(res_e["final_assessment"]["grounding_status"], "verified_model_grounded")
        self.assertTrue(res_e.get("final_model_synthesis_accepted"))

    # =========================================================================
    # P0-2 (F-I): Historical Contradiction Handling
    # =========================================================================
    def test_p0_2_f_to_i_historical_contradiction_handling(self) -> None:
        # F: Exact independent reproduction — active R01 with two R00 correspondence records for F1
        pid = self._make_custom_project("Hist Contra M13B", make_base_site_geometry(9.0, 6.0), rev_code="R01")
        self._insert_response(pid, "HIST-A", title="Old Accept", discipline="roads", drawing="A-1", revision="R00", text="Accepted on R00.", classification="complete_response", target_finding_id="F1")
        self._insert_response(pid, "HIST-B", title="Old Reject", discipline="roads", drawing="A-1", revision="R00", text="Rejected on R00.", classification="negative_response", target_finding_id="F1")

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "retrieve_project_documents", "tool_args": {"query": "roads"}, "rationale": "Retrieve correspondence."}),
            json.dumps({"action": "identify_contradiction", "contradiction_evidence_ids": ["HIST-A", "HIST-B"], "rationale": "Check discrepancy."}),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
        ]
        ptr = {"n": 0}

        def _mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator"}
            txt = seq[min(ptr["n"], len(seq) - 1)]
            ptr["n"] += 1
            return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_mock):
            res = self.client.post(
                f"/api/v2/projects/{pid}/agent/investigate",
                json={"goal": "Check correspondence", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertEqual(fa.get("contradictory_evidence"), [], f"Historical R00 conflict became active R01 contradiction: {fa}")
        self.assertNotIn("contradictory_evidence", fa["authoritative_assessment"]["conclusion_categories"])
        self.assertTrue(any(r.get("reason") == "historical_contradiction" for r in (res.get("rejected_actions") or [])), res.get("rejected_actions"))

        # G, H, I direct checks on verify_evidence_contradiction()
        ev_reg = {
            "C-OK": {"evidence_id": "C-OK", "project_id": "P1", "source_type": "correspondence", "referenced_revision": "R01", "revision_id": "R01", "target_finding_id": "F1", "classification": "complete_response", "applicability": "current"},
            "C-NO": {"evidence_id": "C-NO", "project_id": "P1", "source_type": "correspondence", "referenced_revision": "R01", "revision_id": "R01", "target_finding_id": "F1", "classification": "negative_response", "applicability": "current"},
            "M-OK": {"evidence_id": "M-OK", "project_id": "P1", "source_type": "correspondence", "referenced_revision": None, "revision_id": None, "target_finding_id": "F1", "classification": "complete_response", "applicability": "current"},
            "M-NO": {"evidence_id": "M-NO", "project_id": "P1", "source_type": "correspondence", "referenced_revision": "R01", "revision_id": "R01", "target_finding_id": "F1", "classification": "negative_response", "applicability": "current"},
            "H-OK": {"evidence_id": "H-OK", "project_id": "P1", "source_type": "correspondence", "referenced_revision": "R00", "revision_id": "R00", "target_finding_id": "F1", "classification": "complete_response", "applicability": "historical_reference", "continuing_applicability": True},
            "H-NO": {"evidence_id": "H-NO", "project_id": "P1", "source_type": "correspondence", "referenced_revision": "R00", "revision_id": "R00", "target_finding_id": "F1", "classification": "negative_response", "applicability": "historical_reference", "continuing_applicability": True},
        }
        # G: Genuine current R01 contradiction
        self.assertEqual(ground_mod.verify_evidence_contradiction(["C-OK", "C-NO"], project_id="P1", active_revision_id="R01", observation_registry={}, evidence_registry=ev_reg)["status"], "confirmed_contradiction")
        # H: Missing referenced_revision -> insufficient_applicability_evidence
        self.assertEqual(ground_mod.verify_evidence_contradiction(["M-OK", "M-NO"], project_id="P1", active_revision_id="R01", observation_registry={}, evidence_registry=ev_reg)["status"], "insufficient_applicability_evidence")
        # I: Explicit continuing applicability allows active conflict detection
        self.assertEqual(ground_mod.verify_evidence_contradiction(["H-OK", "H-NO"], project_id="P1", active_revision_id="R01", observation_registry={}, evidence_registry=ev_reg)["status"], "confirmed_contradiction")

    # =========================================================================
    # J-Z: Multi-Provider, Credential Isolation, Errors, Budget & Context
    # =========================================================================
    def test_j_to_m_groq_gemini_adapters_and_credential_isolation(self) -> None:
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_GROQ_KEY_1234"
        os.environ["GEMINI_API_KEY"] = "gem_DUMMY_GEMINI_KEY_5678"
        os.environ["GROK_BUILD_API_KEY"] = "xai_DUMMY_BUILD_KEY_9999"

        # J: Groq adapter uses Bearer GROQ_API_KEY and openai/gpt-oss-120b
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        seen_groq = {}

        def _groq_post(self_client, url, *args, **kwargs):
            seen_groq["url"] = str(url)
            seen_groq["headers"] = dict(kwargs.get("headers") or {})
            seen_groq["json"] = kwargs.get("json")
            return _make_mock_http_response(
                200,
                {
                    "id": "req_groq_1",
                    "choices": [{"message": {"content": '{"action":"finish_investigation","rationale":"ok"}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                },
                headers={"x-request-id": "req_groq_1", "x-ratelimit-remaining-requests": "9", "x-ratelimit-remaining-tokens": "7980"},
            )

        with patch.object(httpx.Client, "post", new=_groq_post):
            r_groq = ai_mod._invoke_llm("sys", "usr", max_tokens=100, json_mode=True)
        self.assertTrue(r_groq["ok"])
        self.assertEqual(r_groq["provider"], "groq")
        self.assertEqual(r_groq["model"], "openai/gpt-oss-120b")
        # Un-scoped mocked httpx.Client.post must NOT be stamped validated_live_inference or genuine_external_http!
        self.assertEqual(r_groq["inference_provenance"], "external_http_unverified")
        self.assertIn("api.groq.com/openai/v1/chat/completions", seen_groq["url"])
        self.assertEqual(seen_groq["headers"].get("Authorization"), "Bearer gsk_DUMMY_GROQ_KEY_1234")
        self.assertEqual(r_groq["rate_limit_information"]["remaining_requests"], "9")

        # K: Gemini adapter uses x-goog-api-key header (NOT query string!)
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        seen_gem = {}

        def _gem_post(self_client, url, *args, **kwargs):
            seen_gem["url"] = str(url)
            seen_gem["headers"] = dict(kwargs.get("headers") or {})
            seen_gem["params"] = kwargs.get("params")
            return _make_mock_http_response(
                200,
                {
                    "candidates": [{"content": {"parts": [{"text": '{"ok":true}'}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
                },
            )

        with patch.object(httpx.Client, "post", new=_gem_post):
            r_gem = ai_mod._invoke_llm("sys", "usr", max_tokens=100, json_mode=True)
        self.assertTrue(r_gem["ok"])
        self.assertEqual(r_gem["provider"], "gemini")
        self.assertEqual(seen_gem["headers"].get("x-goog-api-key"), "gem_DUMMY_GEMINI_KEY_5678")
        self.assertFalse(seen_gem["params"] and "key" in seen_gem["params"], "Gemini API key must not be in URL params")

        # M: GROK_BUILD_API_KEY is NEVER exposed or used for inference
        info = ai_mod.get_provider_info()
        self.assertNotIn("xai_DUMMY_BUILD_KEY_9999", json.dumps(info))
        self.assertNotIn("gsk_DUMMY_GROQ_KEY_1234", json.dumps(info))
        self.assertNotIn("gem_DUMMY_GEMINI_KEY_5678", json.dumps(info))
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["GROQ_API_KEY"] = ""
        info_empty = ai_mod.get_provider_info()
        self.assertEqual(info_empty["status"], "not_configured")
        self.assertFalse(info_empty["credentials_available"]["groq"])

        # Offline discovery guard
        disc = ai_mod.discover_gemini_models(allow_live_discovery=False)
        self.assertFalse(disc["ok"])
        self.assertFalse(disc["inference_attempted"])

    def test_o_to_t_error_classification_and_reasoning_only(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_GROQ_KEY"

        # 401 -> authentication_error (no retry!)
        calls = {"n": 0}

        def _err_401(self_client, url, *args, **kwargs):
            calls["n"] += 1
            return _make_mock_http_response(401, {"error": {"message": "bad key"}})

        with patch.object(httpx.Client, "post", new=_err_401):
            r401 = ai_mod._invoke_llm("sys", "usr")
        self.assertFalse(r401["ok"])
        self.assertEqual(r401["error_category"], "authentication_error")
        self.assertEqual(calls["n"], 1)

        # 429 -> rate_limited with Retry-After
        def _err_429(self_client, url, *args, **kwargs):
            return _make_mock_http_response(429, {"error": {"message": "rate limit"}}, headers={"retry-after": "12"})

        with patch.object(httpx.Client, "post", new=_err_429):
            r429 = ai_mod._invoke_llm("sys", "usr")
        self.assertFalse(r429["ok"])
        self.assertEqual(r429["error_category"], "rate_limited")
        self.assertEqual(r429["rate_limit_information"]["retry_after"], "12")
        ai_mod.reset_provider_quota_state()

        # Truncated finish_reason=length
        def _trunc(self_client, url, *args, **kwargs):
            return _make_mock_http_response(200, {"choices": [{"message": {"content": '{"act'}, "finish_reason": "length"}]})

        with patch.object(httpx.Client, "post", new=_trunc):
            rtr = ai_mod._invoke_llm("sys", "usr")
        self.assertFalse(rtr["ok"])
        self.assertEqual(rtr["error_category"], "truncated_completion")

        # Reasoning-only output (empty content + reasoning)
        def _reasoning_only(self_client, url, *args, **kwargs):
            return _make_mock_http_response(200, {"choices": [{"message": {"content": "", "reasoning": "thinking..."}, "finish_reason": "stop"}]})

        with patch.object(httpx.Client, "post", new=_reasoning_only):
            rro = ai_mod._invoke_llm("sys", "usr")
        self.assertFalse(rro["ok"])
        self.assertEqual(rro["error_category"], "reasoning_only_output")

    def test_u_to_z_budget_fallback_scenarios_and_offline_isolation(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_GROQ_KEY"

        # U/V: Request budget strictly capped
        hits = {"n": 0}

        def _ok_post(self_client, url, *args, **kwargs):
            hits["n"] += 1
            return _make_mock_http_response(200, {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})

        with patch.object(httpx.Client, "post", new=_ok_post):
            with ai_mod.investigation_budget_scope(max_calls=2) as bud:
                r1 = ai_mod._invoke_llm("s", "u", call_kind="decision")
                r2 = ai_mod._invoke_llm("s", "u", call_kind="synthesis")
                r3 = ai_mod._invoke_llm("s", "u", call_kind="decision")
        self.assertTrue(r1["ok"])
        self.assertTrue(r2["ok"])
        self.assertFalse(r3["ok"])
        self.assertEqual(r3["error_category"], "budget_exhausted")
        self.assertEqual(hits["n"], 2)
        self.assertEqual(bud.snapshot()["total_calls"], 2)

        # Y: Explicit cross-provider fallback (Groq 500 -> Gemini 200)
        os.environ["GEMINI_API_KEY"] = "gem_DUMMY_KEY"
        os.environ["PLOTLINE_ALLOW_PROVIDER_FALLBACK"] = "1"
        os.environ["PLOTLINE_FALLBACK_PROVIDER"] = "gemini"

        def _fb_post(self_client, url, *args, **kwargs):
            if "api.groq.com" in str(url):
                return _make_mock_http_response(500, {"error": {"message": "server err"}})
            return _make_mock_http_response(200, {"candidates": [{"content": {"parts": [{"text": "fallback ok"}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2, "totalTokenCount": 5}})

        with patch.object(httpx.Client, "post", new=_fb_post):
            with ai_mod.investigation_budget_scope(max_calls=4):
                rfb = ai_mod._invoke_llm("s", "u")
        self.assertTrue(rfb["ok"])
        self.assertEqual(rfb["requested_provider"], "groq")
        self.assertEqual(rfb["actual_provider"], "gemini")

        # Z: Offline execution produces 0 HTTP calls even with keys set
        os.environ["PLOTLINE_ALLOW_PROVIDER_FALLBACK"] = "0"
        ext_calls = {"n": 0}
        real_post = httpx.Client.post

        def _guard(self_client, url, *args, **kwargs):
            s = str(url)
            if "testserver" in s or s.startswith("/"):
                return real_post(self_client, url, *args, **kwargs)
            ext_calls["n"] += 1
            raise AssertionError(f"Unexpected HTTP call: {s}")

        with patch.object(httpx.Client, "post", new=_guard):
            res_off = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "offline_deterministic"},
            ).json()
        self.assertEqual(ext_calls["n"], 0)
        self.assertEqual(res_off["execution_mode"], "offline_deterministic")
        self.assertIn("investigation_trace", res_off)

        # Verify selectable M13B scenarios A-E exist and run offline
        self.assertEqual(sorted(eval_mod.M13B_EVAL_SCENARIOS.keys()), ["A", "B", "C", "D", "E"])
        sc_a = eval_mod.evaluate_m13b_scenario("A", evaluation_mode="offline_deterministic")
        self.assertEqual(sc_a["scenario_id"], "A")
        self.assertFalse(sc_a["live_inference_occurred"])


if __name__ == "__main__":
    unittest.main()
