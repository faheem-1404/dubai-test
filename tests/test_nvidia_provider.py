"""NVIDIA's adapter must obey the existing shared budget, offline and transport policy."""
import json
import os
import unittest
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from unittest.mock import patch
import httpx
from backend import ai_provider as ai


class NvidiaAdapterTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "PLOTLINE_IGNORE_DOTENV": "1", "PLOTLINE_AI_PROVIDER": "nvidia",
            "PLOTLINE_ENABLE_MODEL_ASSIST": "1", "NVIDIA_API_KEY": "test-only-nvidia", "PLOTLINE_TEST_FIXTURES":"1",
            "GROQ_API_KEY": "test-only-groq", "PLOTLINE_BASE_URL": "https://wrong.invalid",
            "PLOTLINE_ALLOW_PROVIDER_FALLBACK": "1",
        }, clear=True)
        self.env.start()
        ai.reset_provider_quota_state()
        self.addCleanup(self.env.stop)
        self.addCleanup(ai.reset_provider_quota_state)

    def test_endpoint_credential_budget_and_provenance(self):
        requests = []
        def simulate(req):
            requests.append(req)
            self.assertEqual(str(req.url), "https://integrate.api.nvidia.com/v1/chat/completions")
            self.assertEqual(req.headers.get("Authorization"), "Bearer test-only-nvidia")
            body = json.loads(req.content)
            self.assertEqual(body["model"], "nvidia/nemotron-3-ultra-550b-a55b")
            self.assertEqual((body["temperature"],body["top_p"],body["stream"]),(0.2,0.7,False))
            self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
            self.assertNotIn("reasoning_effort", body)
            self.assertNotIn("response_format", body)
            self.assertIn("JSON object", body["messages"][0]["content"])
            return httpx.Response(200, json={"id":"test", "choices":[{"finish_reason":"stop","message":{"content":'{"status":"ok"}'}}], "usage":{"prompt_tokens":15,"completion_tokens":5,"total_tokens":20}})
        with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)), ai.investigation_budget_scope(max_calls=1):
            r=ai._invoke_llm("JSON", "Synthetic", 128, True)
            self.assertTrue(r["ok"], r.get("error_category"))
            self.assertEqual(r["inference_provenance"], "simulated_http_transport")
            self.assertEqual(r["total_tokens"], 20)
            self.assertFalse(ai._invoke_llm("JSON", "Synthetic", 128, True)["ok"])
            self.assertFalse(ai._invoke_llm("JSON", "Second synthetic step", 128, True)["ok"])
        self.assertEqual(len(requests), 1)

    def test_no_live_dispatch_without_scope_or_offline(self):
        with patch("httpx.Client.post") as post:
            self.assertFalse(ai._invoke_llm("JSON", "Synthetic", 128, True)["ok"])
            with ai.live_inference_scope(authorized=True), ai.provider_policy_scope(offline_only=True):
                self.assertFalse(ai._invoke_llm("JSON", "Synthetic", 128, True)["ok"])
            post.assert_not_called()

    def test_missing_nvidia_key_does_not_borrow_other_credentials(self):
        os.environ.pop("NVIDIA_API_KEY")
        self.assertFalse(ai.get_provider_info()["credentials_available"]["nvidia"])
        with ai.live_inference_scope(authorized=True), patch("httpx.Client.post") as post:
            self.assertFalse(ai._invoke_llm("JSON", "Synthetic", 128, True)["ok"])
            post.assert_not_called()

    def test_incompatible_response_does_not_retry(self):
        requests = []
        def simulate(req):
            requests.append(req)
            return httpx.Response(400, json={"error":"synthetic incompatible response"})
        with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)), ai.investigation_budget_scope(max_calls=5):
            self.assertFalse(ai._invoke_llm("JSON", "Synthetic", 128, True)["ok"])
            self.assertFalse(ai._invoke_llm("JSON", "Second synthetic step", 128, True)["ok"])
        self.assertEqual(len(requests), 1)

    def test_http_failure_diagnostics_are_safe_and_specific(self):
        for status, category in [(400, "http_error"), (401, "authentication_error"),
                                 (403, "authentication_error"), (404, "model_or_endpoint_not_found"),
                                 (405, "http_error"), (408, "http_error"), (410, "endpoint_gone"), (413, "http_error"),
                                 (415, "http_error"), (422, "http_error"), (429, "rate_limited"),
                                 (500, "provider_server_error"), (502, "provider_server_error"),
                                 (503, "provider_server_error"), (504, "provider_server_error")]:
            with self.subTest(status=status):
                ai.reset_provider_quota_state()
                def simulate(req):
                    return httpx.Response(status, headers={"x-request-id":"synthetic-id"},
                                          json={"error":{"message":"DO_NOT_EXPOSE_SECRET","param":"temperature","code":"invalid_value"}})
                with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)), ai.investigation_budget_scope(max_calls=1):
                    result = ai._invoke_llm("JSON", "Synthetic", 128, True)
                self.assertFalse(result["ok"])
                self.assertEqual(result["http_status"], status)
                self.assertEqual(result["error_category"], category)
                self.assertEqual(result["provider_error_parameter"], "temperature")
                self.assertEqual(result["provider_error_code"], "invalid_value")
                self.assertEqual(result["inference_provenance"], "none")
                self.assertNotIn("DO_NOT_EXPOSE_SECRET", str(result))


    def test_invalid_nvidia_json_is_not_usable(self):
        def simulate(req):
            return httpx.Response(200, json={"choices":[{"finish_reason":"stop","message":{"content":"Not a JSON object"}}]})
        with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)), ai.investigation_budget_scope(max_calls=1):
            r=ai._invoke_llm("JSON", "Synthetic", 128, True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error_category"], "invalid_structured_output")
        self.assertFalse(r["structured_output_valid"])

    def test_synthetic_route_uses_fresh_fixture_and_requires_opt_in(self):
        from backend.app import create_app
        from backend.synthetic_project import PROJECT_ID
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp))) as client:
            body = {"revision_id": "REV-07", "goal": "accessibility", "authorize_live": True}
            with patch.object(ai, "_invoke_llm") as invoke:
                self.assertEqual(client.post("/api/v2/demo/nvidia-investigate", json=body).status_code, 403)
                invoke.assert_not_called()
            os.environ["PLOTLINE_ENABLE_NVIDIA_SYNTHETIC_DEMO"] = "1"
            self.assertEqual(client.post("/api/v2/demo/nvidia-investigate", json={**body, "goal":"untrusted text"}).status_code, 422)
            self.assertEqual(client.post("/api/v2/demo/nvidia-investigate", json={**body, "authorize_live":False}).status_code, 422)
            before = client.get("/api/v2/projects").json()
            requests = []
            def simulate(req):
                requests.append(req)
                payload = json.loads(req.content)
                # Model-selected accessibility investigation via real tools. Simulated,
                # never claimed as genuine external inference.
                goal = json.loads(payload["messages"][-1]["content"])
                obs = goal.get("recent_observations") or []
                if not any(o.get("tool") == "evaluate_accessibility" for o in obs):
                    result={"action":"call_tool","tool_name":"evaluate_accessibility","tool_args":{},"rationale":"Assess synthetic accessibility"}
                else:
                    result={"action":"finish_investigation","rationale":"Synthetic observation reviewed"}
                return httpx.Response(200, json={"choices":[{"finish_reason":"stop","message":{"content":json.dumps(result)}}]})
            with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)):
                resp=client.post("/api/v2/demo/nvidia-investigate",json=body)
            self.assertEqual(resp.status_code,200,resp.text)
            run=resp.json()
            self.assertTrue(run["synthetic_isolated_demo"])
            self.assertFalse(run["persisted_in_workspace"])
            self.assertIn("evaluate_accessibility",[s["tool"] for s in run["steps"]])
            self.assertGreater(len(requests),0)
            self.assertEqual(run["investigation_trace"]["actual_http_attempts"],len(requests))
            self.assertLessEqual(len(requests),4)
            self.assertEqual(client.get("/api/v2/projects").json(), before)

    def test_initial_validation_stops_after_failed_probe(self):
        from scripts.provider_live_smoke import initial_nvidia_validation
        requests = []
        def simulate(req):
            requests.append(req)
            return httpx.Response(401, json={"error":"synthetic unauthorised"})
        with ai.simulated_http_transport_scope(httpx.MockTransport(simulate)):
            report=initial_nvidia_validation(15)
        self.assertEqual(len(requests),1)
        self.assertEqual(report["budget"]["actual_http_attempts"],1)
        self.assertEqual(set(report["phases"]),{"probe"})
        self.assertFalse(report["full_agent_verification_passed"])

    def test_one_call_probe_stops_on_success(self):
        from unittest.mock import patch
        from scripts import provider_live_smoke as smoke
        probe = dict(ok=True,text='{"status":"ok"}',inference_provenance="validated_live_inference")
        with patch.object(smoke,"_invoke_llm",return_value=probe), patch.object(smoke,"run_investigation") as run:
            result=smoke.initial_nvidia_validation(1)
            self.assertTrue(result["phases"]["probe"]["passed"])
            run.assert_not_called()
