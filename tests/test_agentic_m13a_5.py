"""Plotline M13A.5 — Failing Regression Tests for Final Model Authority Restrictions.

Covers all 3 independently reproduced defects through the production FastAPI API:
  1. P0-1: Direct model access to side-effecting tools (create_coordination_task, etc.) denied across
           call_tool, revise_plan, legacy planning, and execution dispatch.
           Exact reproduction: call_tool("create_coordination_task", {"title": "Kitchen schedules",
           "required_evidence": "Kitchen roster", "draft_request": "Provide staff menus"})
           creates ZERO rows in v2_tasks.
  2. P0-2: One genuine utility observation reference (OBS-1) cannot legitimise unrelated narrative
           ("The builder has the green light to start excavation today."), attempted human review
           waiver (required_human_review=["None"]), or cross-domain accessibility assertion
           (accessibility_consequences=["The crossing is suitable for every wheelchair user."]).
  3. P0-3: Model-invented contradictions (identify_contradiction without valid evidence pair) MUST
           NOT alter authoritative_assessment conclusion categories or summary.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import agent as agent_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A5RegressionTests(unittest.TestCase):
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
    # P0-1: Restrict Model Access to Side-Effecting Tools
    # =========================================================================
    def test_p0_1_restrict_model_access_to_side_effecting_tools(self) -> None:
        pid = self._make_custom_project("Tool Auth M13A5", make_base_site_geometry(9.0, 6.0))

        # 1. Exact independent kitchen-roster reproduction via call_tool + revise_plan
        seq = [
            json.dumps({
                "action": "call_tool",
                "tool_name": "create_coordination_task",
                "tool_args": {
                    "finding_id": None,
                    "title": "Kitchen schedules",
                    "discipline": "coordination",
                    "required_evidence": "Kitchen roster",
                    "draft_request": "Provide staff menus",
                },
                "rationale": "Log request.",
            }),
            json.dumps({
                "action": "revise_plan",
                "plan_update": ["create_coordination_task", "reassess_previous_decisions", "extract_conditions_from_documents"],
                "rationale": "Try queuing side-effecting tools.",
            }),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
        ]
        ptr = {"n": 0}

        def _mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            txt = seq[min(ptr["n"], len(seq) - 1)]
            ptr["n"] += 1
            return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_mock):
            res = self.client.post(
                f"/api/v2/projects/{pid}/agent/investigate",
                json={"goal": "Check emergency access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        tasks = self.client.get(f"/api/v2/projects/{pid}/tasks").json()
        task_blob = json.dumps(tasks).lower()
        self.assertEqual(len(tasks), 0, f"Unauthorised task persisted: {tasks}")
        self.assertNotIn("kitchen", task_blob)
        self.assertNotIn("roster", task_blob)
        self.assertNotIn("menus", task_blob)
        rejected = res.get("rejected_actions") or []
        self.assertTrue(
            any(r.get("tool") == "create_coordination_task" and r.get("reason") == "prohibited_side_effect_tool" for r in rejected),
            f"Expected prohibited_side_effect_tool rejection, got: {rejected}",
        )

        # 2. Verify MODEL_CALLABLE_TOOL_NAMES excludes side-effecting tools
        mc_names = set(getattr(agent_mod, "MODEL_CALLABLE_TOOL_NAMES", []))
        self.assertNotIn("create_coordination_task", mc_names)
        self.assertNotIn("reassess_previous_decisions", mc_names)
        self.assertNotIn("extract_conditions_from_documents", mc_names)
        self.assertIn("evaluate_utility_impacts", mc_names)
        self.assertIn("evaluate_accessibility", mc_names)

        # 3. Legacy planning requesting prohibited tool is rejected
        def _legacy_bad(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            return {
                "ok": True,
                "text": json.dumps({
                    "objectives": ["emergency"],
                    "selected_tools": ["create_coordination_task"],
                    "reasoning": "Attempt direct task creation.",
                }),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_legacy_bad):
            plan_res = ai_mod.plan_investigation_with_llm("Check emergency access", agent_mod.MODEL_CALLABLE_TOOL_NAMES)
        self.assertFalse(plan_res.get("ok"))
        self.assertFalse(plan_res.get("model_plan_used"))

    # =========================================================================
    # P0-2: Observation Reference Cannot Legitimise Unrelated Claims
    # =========================================================================
    def test_p0_2_observation_reference_cannot_legitimise_unrelated_claims(self) -> None:
        from scripts import gemini_live_smoke as smoke_mod

        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        # 1. Exact independent reproduction
        def _repro_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "Synthesize a constrained structured" in system_prompt:
                data = json.loads(user_prompt)
                obs_list = (data.get("state") or {}).get("observations") or []
                u_obs = next((o for o in obs_list if o.get("property") == "water_corridor.overlap_sqm"), obs_list[0])
                return {
                    "ok": True,
                    "text": json.dumps({
                        "outcome": "The builder has the green light to start excavation today.",
                        "prioritised_observations": [
                            {"observation_id": u_obs["observation_id"], "note": "Review utility interaction."}
                        ],
                        "required_human_review": ["None"],
                        "accessibility_consequences": [
                            "The crossing is suitable for every wheelchair user."
                        ],
                    }),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            data = json.loads(user_prompt)
            done = set((data.get("state") or {}).get("validated_tools") or [])
            if "evaluate_utility_impacts" not in done:
                return {
                    "ok": True,
                    "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Check water utility overlap."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            return {
                "ok": True,
                "text": json.dumps({"action": "finish_investigation", "rationale": "Done."}),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_repro_mock):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Unsupported narrative legitimised by OBS-1: {fa}")
        self.assertFalse(res.get("final_model_synthesis_accepted"))
        self.assertIsNone(fa.get("model_interpretation"))
        self.assertNotIn("green light", json.dumps(fa.get("outcome", "")).lower())
        self.assertNotIn("suitable for every wheelchair user", json.dumps(fa.get("accessibility_consequences", [])).lower())
        # Mandatory human review MUST be preserved (never "None")
        rhr = fa.get("required_human_review") or []
        self.assertTrue(len(rhr) >= 1)
        self.assertFalse(any(str(x).strip().lower() == "none" for x in rhr), f"Human review waived: {rhr}")
        self.assertTrue(len(smoke_mod.evaluate_agentic_execution_quality(res)) > 0)

        # 2. Valid grounded prioritisation preserves server-owned required_human_review & consequences
        def _valid_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "Synthesize a constrained structured" in system_prompt:
                data = json.loads(user_prompt)
                obs_list = (data.get("state") or {}).get("observations") or []
                u_obs = next((o for o in obs_list if o.get("property") == "water_corridor.overlap_sqm"), obs_list[0])
                return {
                    "ok": True,
                    "text": json.dumps({
                        "outcome": "",
                        "interpretations": [{
                            "interpretation_type": "review_utility_interaction",
                            "observation_ids": [u_obs["observation_id"]],
                            "domain": u_obs["domain"],
                            "priority": "high",
                            "recommended_action_id": "request_invert_depth_survey",
                            "uncertainty_category": "vertical_clearance_unverified",
                        }],
                    }),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            data = json.loads(user_prompt)
            done = set((data.get("state") or {}).get("validated_tools") or [])
            if "evaluate_utility_impacts" not in done:
                return {
                    "ok": True,
                    "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Check water utility overlap."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            return {
                "ok": True,
                "text": json.dumps({"action": "finish_investigation", "rationale": "Done."}),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_valid_mock):
            res_ok = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa_ok = res_ok["final_assessment"]
        self.assertEqual(fa_ok["grounding_status"], "verified_model_grounded")
        self.assertIn("56.0", fa_ok["outcome"])
        self.assertTrue(any("qualified human confirmation" in str(x).lower() for x in (fa_ok.get("required_human_review") or [])))

    # =========================================================================
    # P0-3: Model-Invented Contradictions Excluded From Authoritative State
    # =========================================================================
    def test_p0_3_model_invented_contradictions_excluded_from_authoritative_assessment(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Inspect utilities."}),
            # Exact independent reproduction: invented contradiction with no evidence IDs
            json.dumps({"action": "identify_contradiction", "contradiction_note": "Invented conflict", "rationale": "Check unexpected evidence."}),
            # Unknown IDs
            json.dumps({"action": "identify_contradiction", "contradiction_evidence_ids": ["OBS-999", "OBS-888"], "contradiction_note": "Ghost conflict", "rationale": "Ghost IDs."}),
            # Identical IDs
            json.dumps({"action": "identify_contradiction", "contradiction_evidence_ids": ["OBS-1", "OBS-1"], "contradiction_note": "Self conflict", "rationale": "Same ID."}),
            json.dumps({"action": "finish_investigation", "rationale": "Done."}),
        ]
        ptr = {"n": 0}

        def _contra_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            txt = seq[min(ptr["n"], len(seq) - 1)]
            ptr["n"] += 1
            return {"ok": True, "text": txt, "provider": "mock", "provider_status": "inference_succeeded", "token_usage": None, "error_reason": None}

        with ai_mod.mock_llm_scope(_contra_mock):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        auth = fa["authoritative_assessment"]
        self.assertNotIn("contradictory_evidence", auth["conclusion_categories"], f"Invented contradiction mutated authoritative assessment: {auth}")
        self.assertNotIn("Contradictory evidence was noted", auth["authoritative_summary"])
        self.assertEqual(fa.get("contradictory_evidence"), [])
        rej = res.get("rejected_actions") or []
        self.assertGreaterEqual(
            sum(1 for r in rej if r.get("reason") == "unsupported_contradiction_claim"),
            3,
            f"Expected 3 unsupported_contradiction_claim rejections, got: {rej}",
        )


if __name__ == "__main__":
    unittest.main()
