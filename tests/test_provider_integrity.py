"""Independent tests for AI provider integrity & truthfulness (Phase 3)."""
import os
import unittest
from unittest.mock import MagicMock, patch

from backend.ai_provider import (
    check_provider_health,
    draft_clarification_message,
    get_provider_info,
)


class ProviderIntegrityTests(unittest.TestCase):
    def setUp(self):
        self._env_backup = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env_backup)

    def test_unconfigured_gemini_never_reports_live_llm(self):
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ.pop("PLOTLINE_API_KEY", None)
        info = get_provider_info()
        self.assertEqual(info["status"], "not_configured")
        self.assertEqual(info["inference_mode"], "deterministic_fallback")

    def test_configured_gemini_is_unverified_not_live_succeeded(self):
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "fake-test-secret-do-not-leak"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        info = get_provider_info()
        self.assertEqual(info["status"], "configured_unverified")
        # Must NEVER leak API key in returned metadata
        self.assertNotIn("fake-test-secret-do-not-leak", str(info))

    @patch("backend.ai_provider.httpx.Client")
    def test_gemini_failure_reports_deterministic_fallback_truthfully(self, mock_client_cls):
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "fake-test-key"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        instance = MagicMock()
        instance.__enter__.return_value = instance
        instance.post.side_effect = RuntimeError("network down")
        mock_client_cls.return_value = instance

        out = draft_clarification_message({"title": "Water check", "discipline": "utilities_water", "supporting_text": "DN300"})
        self.assertEqual(out["inference_mode"], "deterministic_fallback")
        self.assertEqual(out["provider_status"], "inference_failed")
        self.assertTrue(out.get("fallback_reason"))

    @patch("backend.ai_provider.httpx.Client")
    def test_gemini_mocked_success_reports_inference_succeeded_and_usage(self, mock_client_cls):
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "fake-test-key"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Please confirm DN300 crossing clearance."}]}}],
            "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 8, "totalTokenCount": 50},
        }
        instance = MagicMock()
        instance.__enter__.return_value = instance
        instance.post.return_value = mock_resp
        mock_client_cls.return_value = instance

        out = draft_clarification_message({"title": "Water check", "discipline": "utilities_water", "supporting_text": "DN300"})
        self.assertEqual(out["inference_mode"], "live_llm")
        self.assertEqual(out["provider_status"], "inference_succeeded")
        self.assertEqual(out["token_usage"]["total_tokens"], 50)
        self.assertNotIn("fake-test-key", str(out))

    def test_health_check_when_unconfigured(self):
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        h = check_provider_health()
        self.assertEqual(h["status"], "not_configured")


if __name__ == "__main__":
    unittest.main()
