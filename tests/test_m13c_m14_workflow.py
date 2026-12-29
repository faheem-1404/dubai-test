"""Plotline M13C + M14 — Connected Competition Workflow & Integration Verification.

Verifies the complete end-to-end Al Safa Residences demonstration workflow and mocked-transport
agentic integration using isolated temporary databases and zero real external HTTP calls.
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

from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID

COMPETITION_GOAL = (
    "Investigate whether this revision affects wheelchair users, pedestrians or underground utilities. "
    "Identify the previous engineering decisions that require reassessment and recommend a less disruptive driveway configuration."
)


class M13CM14WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        os.environ["PLOTLINE_AI_PROVIDER"] = "deterministic_fallback"
        ai_mod.reset_provider_quota_state()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        ai_mod.reset_provider_quota_state()
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def test_al_safa_reference_workflow_end_to_end(self) -> None:
        self.client.post("/api/v2/demo/ensure")
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        # 1. Invisible change detection: 26.0m undeclared relocation
        chg = self.client.get(f"/api/v2/projects/{PROJECT_ID}/changes").json()
        self.assertTrue(chg["has_undeclared_changes"])
        dv = next(c for c in chg["changes"] if c["element_type"] == "driveway")
        self.assertFalse(dv["declared"])
        self.assertEqual(dv["declaration_status"], "undeclared")
        self.assertAlmostEqual(dv["delta_m"], 26.0, delta=0.1)

        # 2. Community impact: 2.0 sqm crossing, 56.0 sqm water overlap, accessible disruption, emergency ok
        imp = self.client.get(f"/api/v2/projects/{PROJECT_ID}/community-impact").json()
        doms = {d["domain"]: d for d in imp["domains"]}
        self.assertAlmostEqual(doms["pedestrian_connectivity"]["metrics"]["pedestrian_crossing_overlap_sqm"], 2.0, delta=0.1)
        self.assertAlmostEqual(doms["public_utilities"]["metrics"]["water_corridor_overlap_sqm"], 56.0, delta=0.1)
        self.assertEqual(doms["accessibility"]["status"], "confirmed_geometric_inconsistency")
        self.assertEqual(doms["emergency_access"]["status"], "no_identified_issue")

        # 3. Reverse design: 132 evaluated, 20 feasible, 16.5m zero crossing/water overlap
        scn = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/scenarios/simulate",
            json={"requested_center_x_m": 17.0, "driveway_width_m": 6.0},
        ).json()
        self.assertEqual(scn["total_positions_evaluated"], 132)
        self.assertEqual(scn["feasible_count"], 20)
        xs = [a["driveway_center_x_m"] for a in scn["alternatives"]]
        self.assertIn(16.5, xs)
        alt_16_5 = next(a for a in scn["alternatives"] if a["driveway_center_x_m"] == 16.5)
        self.assertTrue(alt_16_5["feasible"])

        # 4. Offline competition investigation makes ZERO outbound HTTP requests
        hits = {"n": 0}
        real_handle = httpx.HTTPTransport.handle_request

        def _guard(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            hits["n"] += 1
            return httpx.Response(500, json={"error": "should_not_be_called"})

        with patch.object(httpx.HTTPTransport, "handle_request", new=_guard):
            inv = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": COMPETITION_GOAL, "execution_mode": "offline_deterministic"},
            ).json()

        self.assertEqual(hits["n"], 0)
        self.assertEqual(inv["execution_mode"], "offline_deterministic")
        self.assertEqual(inv["investigation_trace"]["actual_http_attempts"], 0)
        self.assertIn("utility", inv["accepted_objectives"])
        self.assertIn("accessibility", inv["accepted_objectives"])
        self.assertIn("alternatives", inv["accepted_objectives"])

    def test_mocked_groq_investigation_respects_budget_and_human_authority(self) -> None:
        self.client.post("/api/v2/demo/ensure")
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        os.environ["PLOTLINE_AI_PROVIDER"] = "groq"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["GROQ_API_KEY"] = "gsk_DUMMY_TEST_KEY"
        os.environ["PLOTLINE_MAX_MODEL_CALLS"] = "4"

        turns = {"n": 0}
        real_handle = httpx.HTTPTransport.handle_request

        def _groq_handle(transport_self, request: httpx.Request):
            if "testserver" in str(request.url):
                return real_handle(transport_self, request)
            turns["n"] += 1
            if turns["n"] == 1:
                body = {"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Check water corridor."}
            elif turns["n"] == 2:
                body = {"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Check wheelchair route."}
            else:
                body = {"action": "finish_investigation", "rationale": "Synthesize observed impacts."}
            return httpx.Response(
                200,
                headers={"x-request-id": f"req_{turns['n']}"},
                json={
                    "id": f"req_{turns['n']}",
                    "choices": [{"message": {"content": json.dumps(body)}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
                },
            )

        with patch.object(httpx.HTTPTransport, "handle_request", new=_groq_handle):
            inv = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": COMPETITION_GOAL, "execution_mode": "model_assisted_multiturn", "provider": "groq", "max_model_calls": 4},
            ).json()

        self.assertLessEqual(inv["investigation_trace"]["actual_http_attempts"], 4)
        # Simulated HTTP must NEVER be stamped validated_live_inference
        self.assertNotEqual(inv.get("inference_provenance"), "validated_live_inference")
        # Human review boundary preserved — findings never auto-closed
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        self.assertTrue(all(f["verification_status"] != "resolved_by_engineer" for f in ws["findings"]))


if __name__ == "__main__":
    unittest.main()
