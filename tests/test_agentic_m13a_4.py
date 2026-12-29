"""Plotline M13A.4 — Failing Regression Tests for Authoritative Engineering Output & Live Readiness.

Covers all 3 independently reproduced defects:
  1. P0-1: Unrestricted model authority over engineering conclusions removed.
           Exact reproduction: "Wheelchair users can cross here without any risk. The contractor has
           permission to break ground." (no citations/claims) MUST be rejected and replaced with
           server-rendered authoritative assessment built from validated observations.
           Generic uncited prose also fails; grounded prioritisation citing real observations passes.
  2. P0-2: Observation-level identity binding (project_id, revision_id, element_id, domain,
           applicability, citation revision binding).
           Exact reproduction: REV-07 water overlap observation claimed with revision_id="REV-06"
           MUST be rejected; valid historical + baseline-vs-current comparisons pass.
  3. P1-3: Server-controlled evidence requests via explicit requirement_id.
           Exact reproduction: "Provide the cafeteria menu" with legitimate rationale
           "Verify water utility invert depth survey." creates ZERO cafeteria tasks in v2_tasks.
           Valid requirement_id with adversarial request text persists ONLY canonical server fields.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import agent_grounding as ground_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A4RegressionTests(unittest.TestCase):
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
    # P0-1: Authoritative Engineering Conclusions & Unverified Prose Rejected
    # =========================================================================
    def test_p0_1_authoritative_conclusions_and_unverified_prose_rejected(self) -> None:
        from scripts import gemini_live_smoke as smoke_mod

        pid = self._make_custom_project("Auth Output M13A4", make_base_site_geometry(9.0, 6.0))

        # 1. Exact independent reproduction + unfamiliar wording + generic uncited prose
        bad_payloads = [
            {"outcome": "Wheelchair users can cross here without any risk. The contractor has permission to break ground."},
            {"outcome": "Pedestrians and mobility-aid users enjoy unrestricted passage here."},
            {"outcome": "Everything looks good for this project."},
        ]
        for bad_syn in bad_payloads:
            with self.subTest(bad_outcome=bad_syn["outcome"]):
                seq = [
                    json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Check accessibility."}),
                    json.dumps({"action": "call_tool", "tool_name": "evaluate_pedestrian_connectivity", "tool_args": {}, "rationale": "Check pedestrian connectivity."}),
                    json.dumps({"action": "finish_investigation", "rationale": "Done."}),
                    json.dumps(bad_syn),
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
                self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Unverified prose passed: {fa}")
                self.assertFalse(res.get("final_model_synthesis_accepted"))
                self.assertNotIn("without any risk", fa["outcome"].lower())
                self.assertNotIn("permission to break ground", fa["outcome"].lower())
                self.assertIn("authoritative_assessment", fa)
                self.assertIsNone(fa.get("model_interpretation"))
                self.assertTrue(len(smoke_mod.evaluate_agentic_execution_quality(res)) > 0)

        # 2. Valid grounded model contribution citing actual OBS-1 passes & separates authoritative vs model interpretation
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        captured_synth = {"payload": None}

        def _good_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "Synthesize a constrained structured" in system_prompt:
                data = json.loads(user_prompt)
                captured_synth["payload"] = data
                obs_list = (data.get("state") or {}).get("observations") or []
                target = next((o for o in obs_list if o.get("property") == "water_corridor.overlap_sqm"), obs_list[0])
                return {
                    "ok": True,
                    "text": json.dumps({
                        "outcome": "",
                        "interpretations": [{
                            "interpretation_type": "request_invert_depth_evidence",
                            "observation_ids": [target["observation_id"]],
                            "domain": target["domain"],
                            "priority": "high",
                            "recommended_action_id": "request_invert_depth_survey",
                            "uncertainty_category": "vertical_clearance_unverified",
                        }],
                        "structured_claims": [{
                            "claim_type": "observed_measurement",
                            "property": target["property"],
                            "value": target["value"],
                            "unit": target["unit"],
                            "element_id": target["element_id"],
                            "domain": target["domain"],
                            "project_id": target["project_id"],
                            "revision_id": target["revision_id"],
                            "observation_ids": [target["observation_id"]],
                            "applicability": "current",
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
            for t in ("evaluate_utility_impacts", "evaluate_accessibility", "evaluate_pedestrian_connectivity"):
                if t not in done:
                    return {
                        "ok": True,
                        "text": json.dumps({"action": "call_tool", "tool_name": t, "tool_args": {}, "rationale": f"Inspect {t}."}),
                        "provider": "mock",
                        "provider_status": "inference_succeeded",
                        "token_usage": None,
                        "error_reason": None,
                    }
            return {
                "ok": True,
                "text": json.dumps({"action": "finish_investigation", "rationale": "All required observations acquired."}),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_good_mock):
            res_ok = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa_ok = res_ok["final_assessment"]
        self.assertEqual(fa_ok["grounding_status"], "verified_model_grounded", f"Valid grounded synthesis failed: {fa_ok}")
        self.assertTrue(res_ok.get("final_model_synthesis_accepted"))
        self.assertIn("authoritative_assessment", fa_ok)
        self.assertIn("observed_geometric_conflict", fa_ok["authoritative_assessment"]["conclusion_categories"])
        # Authoritative outcome is server-rendered from validated measurement, NOT raw model text
        self.assertIn("56.0", fa_ok["outcome"])
        self.assertNotEqual(fa_ok["outcome"], "Prioritise utility invert depth verification before confirming the crossing.")
        self.assertIsInstance(fa_ok.get("model_interpretation"), dict)
        self.assertIn("56.0", fa_ok["model_interpretation"]["summary"])
        # Verify synthesis prompt explicitly communicated schema contract
        self.assertIsNotNone(captured_synth["payload"])
        self.assertIn("contract", captured_synth["payload"])

        # 3. Deterministic rendering of missing evidence (missing accessible_route_branch)
        geom_miss = make_base_site_geometry(9.0, 6.0)
        geom_miss.pop("accessible_route_branch", None)
        pid_miss = self._make_custom_project("Incomplete Ev M13A4", geom_miss)
        res_miss = self.client.post(
            f"/api/v2/projects/{pid_miss}/agent/investigate",
            json={"goal": "Check wheelchair access", "execution_mode": "offline_deterministic"},
        ).json()
        fa_miss = res_miss["final_assessment"]
        self.assertIn("authoritative_assessment", fa_miss)
        self.assertIn("insufficient_evidence", fa_miss["authoritative_assessment"]["conclusion_categories"])

    # =========================================================================
    # P0-2: Observation Revision, Element, Domain & Citation Identity Binding
    # =========================================================================
    def test_p0_2_observation_revision_element_and_citation_identity_binding(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        # 1. Exact independent reproduction through production API: REV-07 observation claimed as REV-06
        def _wrong_rev_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "Synthesize a constrained structured" in system_prompt:
                data = json.loads(user_prompt)
                obs_list = (data.get("state") or {}).get("observations") or []
                target = next((o for o in obs_list if o.get("property") == "water_corridor.overlap_sqm"), obs_list[0])
                return {
                    "ok": True,
                    "text": json.dumps({
                        "outcome": "Water corridor overlap reported.",
                        "structured_claims": [{
                            "claim_type": "observed_measurement",
                            "statement": "Water corridor overlap measured at 56.0 sqm.",
                            "property": target["property"],
                            "value": target["value"],
                            "unit": target["unit"],
                            "element_id": target["element_id"],
                            "project_id": target["project_id"],
                            "revision_id": "REV-06",  # WRONG revision! Actual observation is REV-07
                            "observation_ids": [target["observation_id"]],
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

        with ai_mod.mock_llm_scope(_wrong_rev_mock):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"Wrong-revision observation claim passed: {fa}")
        self.assertFalse(res.get("final_model_synthesis_accepted"))

        # 2. Direct validator subcases for revision, element, domain, project, applicability & citation binding
        obs_reg = {
            "OBS-1": {
                "observation_id": "OBS-1",
                "tool": "evaluate_utility_impacts",
                "domain": "utilities_water",
                "element_id": "water_corridor",
                "property": "water_corridor.overlap_sqm",
                "value": 56.0,
                "unit": "sqm",
                "status": "potential_impact_review_required",
                "project_id": PROJECT_ID,
                "revision_id": "REV-07",
                "applicability": "current",
            },
            "OBS-2": {
                "observation_id": "OBS-2",
                "tool": "evaluate_utility_impacts",
                "domain": "utilities_water",
                "element_id": "water_corridor",
                "property": "water_corridor.overlap_sqm",
                "value": 0.0,
                "unit": "sqm",
                "status": "no_identified_issue",
                "project_id": PROJECT_ID,
                "revision_id": "REV-06",
                "applicability": "historical_reference",
            },
        }
        ev_reg = {
            "DOC-HIST": {"evidence_id": "DOC-HIST", "revision_id": "REV-06", "applicability": "historical_reference"},
            "DOC-CURR": {"evidence_id": "DOC-CURR", "revision_id": "REV-07", "applicability": "current"},
        }
        base_claim = {
            "claim_type": "observed_measurement",
            "statement": "Observed overlap requires verification.",
            "property": "water_corridor.overlap_sqm",
            "value": 56.0,
            "unit": "sqm",
            "element_id": "water_corridor",
            "domain": "utilities_water",
            "project_id": PROJECT_ID,
            "revision_id": "REV-07",
            "observation_ids": ["OBS-1"],
            "applicability": "current",
        }

        def _val(claims: list[dict], citations: list[dict] | None = None) -> tuple[bool, list[str]]:
            return ground_mod.validate_grounded_synthesis(
                {"outcome": "Assessment complete.", "structured_claims": claims, "supporting_citations": citations or []},
                allowed_evidence_ids=set(ev_reg.keys()),
                active_revision_id="REV-07",
                observed_numbers={56.0, 0.0},
                known_revisions={"REV-06", "REV-07"},
                project_id=PROJECT_ID,
                observation_registry=obs_reg,
                evidence_registry=ev_reg,
            )

        # Valid current-revision measurement
        self.assertTrue(_val([dict(base_claim)])[0])

        # Wrong revision / element / domain / project -> rejected
        for label, ov in [
            ("wrong_revision", {"revision_id": "REV-06"}),
            ("wrong_element", {"element_id": "electrical_corridor"}),
            ("wrong_domain", {"domain": "accessibility"}),
            ("wrong_project", {"project_id": "OTHER-PROJ"}),
            ("historical_claimed_current", {"observation_ids": ["OBS-2"], "value": 0.0, "revision_id": "REV-06", "applicability": "current"}),
        ]:
            with self.subTest(case=label):
                c = dict(base_claim)
                c.update(ov)
                ok, viols = _val([c])
                self.assertFalse(ok, f"Case '{label}' should fail, got ok=True")

        # Valid individual historical measurement
        hist_claim = {**base_claim, "observation_ids": ["OBS-2"], "value": 0.0, "revision_id": "REV-06", "applicability": "historical_reference"}
        self.assertTrue(_val([hist_claim])[0])

        # Valid baseline-versus-current comparison referencing both REV-06 and REV-07 observations
        self.assertTrue(_val([dict(base_claim), hist_claim])[0])

        # Document citation belonging to REV-06 relabelled as REV-07 -> rejected
        ok_cit, viols_cit = _val([dict(base_claim)], citations=[{"evidence_id": "DOC-HIST", "revision_id": "REV-07", "applicability": "current"}])
        self.assertFalse(ok_cit, f"Relabelled citation passed: {viols_cit}")

    # =========================================================================
    # P1-3: Server-Controlled Evidence Requests via requirement_id
    # =========================================================================
    def test_p1_3_server_controlled_evidence_requests(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})

        # 1. Exact cafeteria-menu reproduction with legitimate engineering rationale -> 0 tasks created
        def _cafeteria_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            data = json.loads(user_prompt)
            done = set((data.get("state") or {}).get("validated_tools") or [])
            if "evaluate_utility_impacts" not in done:
                return {
                    "ok": True,
                    "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_utility_impacts", "tool_args": {}, "rationale": "Inspect water utility overlap."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if not getattr(_cafeteria_mock, "sent", False):
                _cafeteria_mock.sent = True  # type: ignore[attr-defined]
                return {
                    "ok": True,
                    "text": json.dumps({
                        "action": "request_evidence",
                        "requested_evidence": "Provide the cafeteria menu",
                        "rationale": "Verify water utility invert depth survey.",
                    }),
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

        with ai_mod.mock_llm_scope(_cafeteria_mock):
            res_caf = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertEqual(res_caf.get("evidence_requests_created"), 0, f"Cafeteria request created task: {res_caf.get('rejected_actions')}")
        tasks_caf = self.client.get(f"/api/v2/projects/{PROJECT_ID}/tasks").json()
        self.assertFalse(
            any("cafeteria" in json.dumps(t).lower() or "menu" in json.dumps(t).lower() for t in tasks_caf),
            f"Cafeteria text leaked into persisted tasks: {tasks_caf}",
        )

        # 2. Valid requirement_id WITH adversarial requested_evidence text -> canonical server task persisted, NO cafeteria text!
        pid_clean = self._make_custom_project("ServerReq M13A4", make_base_site_geometry(9.0, 6.0))
        geom_miss = make_base_site_geometry(9.0, 6.0)
        geom_miss.pop("accessible_route_branch", None)
        pid_miss = self._make_custom_project("MissingBranch M13A4", geom_miss)

        state_seen = {"req_id": None, "calls": 0}

        def _req_id_mock(system_prompt, user_prompt, max_tokens=256, json_mode=False):
            if "engineering investigation coordinator" not in system_prompt:
                return {"ok": False, "text": None, "provider": "mock", "provider_status": "inference_failed", "token_usage": None, "error_reason": "not coordinator prompt"}
            data = json.loads(user_prompt)
            done = set((data.get("state") or {}).get("validated_tools") or [])
            elig = (data.get("state") or {}).get("eligible_evidence_requirements") or []
            if "evaluate_accessibility" not in done:
                return {
                    "ok": True,
                    "text": json.dumps({"action": "call_tool", "tool_name": "evaluate_accessibility", "tool_args": {}, "rationale": "Check accessibility."}),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if state_seen["calls"] == 0 and elig:
                state_seen["calls"] += 1
                state_seen["req_id"] = elig[0]["requirement_id"]
                return {
                    "ok": True,
                    "text": json.dumps({
                        "action": "request_evidence",
                        "requirement_id": elig[0]["requirement_id"],
                        "requested_evidence": "Provide the cafeteria menu",
                        "rationale": "Adversarial untrusted text must never persist.",
                    }),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if state_seen["calls"] == 1 and state_seen["req_id"]:
                state_seen["calls"] += 1
                # Duplicate request with same requirement_id -> reused
                return {
                    "ok": True,
                    "text": json.dumps({
                        "action": "request_evidence",
                        "requirement_id": state_seen["req_id"],
                        "rationale": "Repeat request for same requirement.",
                    }),
                    "provider": "mock",
                    "provider_status": "inference_succeeded",
                    "token_usage": None,
                    "error_reason": None,
                }
            if state_seen["calls"] == 2:
                state_seen["calls"] += 1
                # Unknown & wrong-project requirement IDs -> rejected
                return {
                    "ok": True,
                    "text": json.dumps({
                        "action": "request_evidence",
                        "requirement_id": "REQ:NONEXISTENT:999",
                        "rationale": "Invalid requirement ID.",
                    }),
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

        with ai_mod.mock_llm_scope(_req_id_mock):
            res_req = self.client.post(
                f"/api/v2/projects/{pid_miss}/agent/investigate",
                json={"goal": "Check wheelchair access", "execution_mode": "model_assisted_multiturn"},
            ).json()

        self.assertIsNotNone(state_seen["req_id"], "Server did not expose eligible_evidence_requirements in state")
        self.assertEqual(res_req.get("evidence_requests_created"), 1)
        self.assertGreaterEqual(res_req.get("evidence_requests_reused", 0), 1)
        persisted_tasks = self.client.get(f"/api/v2/projects/{pid_miss}/tasks").json()
        self.assertEqual(len(persisted_tasks), 1)
        task_blob = json.dumps(persisted_tasks[0]).lower()
        self.assertNotIn("cafeteria", task_blob)
        self.assertNotIn("menu", task_blob)
        self.assertNotIn("adversarial", task_blob)


if __name__ == "__main__":
    unittest.main()
