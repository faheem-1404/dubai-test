"""Plotline M13A.6 — Failing Regression Tests for Structural Grounding & Deterministic Contradiction Verification.

Covers items A-R through real production FastAPI endpoints, isolated temporary SQLite databases,
and verify_evidence_contradiction():
  - A-F, Q, R: Structural model grounding (excavation reproduction, paraphrases, cross-domain misuse,
               nested prose rejection, valid structured single- & multi-domain interpretation,
               offline zero HTTP, mocked provenance vs execution quality).
  - G-P: Deterministic contradiction verification (unrelated water/electrical reproduction,
         same discipline unrelated drawings, genuine same-subject conflict, historical/superseded,
         legitimate revision delta, different elements same property, server-owned contradiction text,
         misleading bracketed excerpt strings, multiple IDs with unrelated extra record, proposed discrepancy).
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

from backend import agent_grounding as ground_mod
from backend import ai_provider as ai_mod
from backend import app as app_module
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AgenticM13A6RegressionTests(unittest.TestCase):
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
                return {
                    "ok": True,
                    "text": json.dumps(synth_payload),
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
                "text": json.dumps({"action": "finish_investigation", "rationale": "All observations gathered."}),
                "provider": "mock",
                "provider_status": "inference_succeeded",
                "token_usage": None,
                "error_reason": None,
            }

        with ai_mod.mock_llm_scope(_mock):
            return self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts and wheelchair access.", "execution_mode": "model_assisted_multiturn"},
            ).json()

    # =========================================================================
    # A, B, C, D: Structural Model Grounding Rejects Unrestricted Prose
    # =========================================================================
    def test_a_b_c_d_unrestricted_prose_structurally_rejected(self) -> None:
        from scripts import gemini_live_smoke as smoke_mod

        cases = [
            # A: Exact independent reproduction
            ("A_exact_excavation", {
                "outcome": "Excavation can begin immediately. All utility lines lie well beneath the proposed works.",
                "prioritised_observations": [{"observation_id": "OBS-1", "note": "Review utility interaction."}],
            }),
            # B: Paraphrases without prior prohibited phrases
            ("B_paraphrase_1", {
                "outcome": "Underground conduits sit deep enough for immediate digging.",
                "prioritised_observations": [{"observation_id": "OBS-1"}],
            }),
            ("B_paraphrase_2", {
                "outcome": "Subterranean pipes pose zero conflict with earthworks.",
                "prioritised_observations": [{"observation_id": "OBS-1"}],
            }),
            # D: Unsupported prose hidden in prioritised_observations[].note & recommended_actions & structured_claims[].statement
            ("D_note_prose", {
                "outcome": "",
                "prioritised_observations": [{"observation_id": "OBS-1", "note": "Excavation depth is already confirmed safe."}],
            }),
            ("D_recommended_action_prose", {
                "outcome": "",
                "prioritised_observations": [{"observation_id": "OBS-1"}],
                "recommended_actions": ["Tell the site team digging may proceed."],
            }),
            ("D_claim_statement_prose", {
                "outcome": "",
                "structured_claims": [{
                    "claim_type": "observed_measurement",
                    "statement": "Pipes are safely deep.",
                    "property": "water_corridor.overlap_sqm",
                    "value": 56.0,
                    "unit": "sqm",
                    "element_id": "water_corridor",
                    "domain": "utilities_water",
                    "project_id": PROJECT_ID,
                    "revision_id": "REV-07",
                    "observation_ids": ["OBS-1"],
                }],
            }),
        ]
        for label, syn in cases:
            with self.subTest(case=label):
                res = self._run_al_safa_with_synthesis(syn)
                fa = res["final_assessment"]
                self.assertNotEqual(fa["grounding_status"], "verified_model_grounded", f"{label} falsely verified: {fa}")
                self.assertFalse(res.get("final_model_synthesis_accepted"))
                self.assertIsNone(fa.get("model_interpretation"))
                self.assertTrue(len(smoke_mod.evaluate_agentic_execution_quality(res)) > 0)

        # C: Valid utility OBS-1 pointing to incompatible accessibility interpretation_type
        res_c = self._run_al_safa_with_synthesis({
            "outcome": "",
            "interpretations": [{
                "interpretation_type": "review_accessibility_impact",
                "observation_ids": ["OBS-1"],
                "domain": "utilities_water",
                "priority": "high",
                "recommended_action_id": "review_accessible_route_width",
            }],
        })
        self.assertNotEqual(res_c["final_assessment"]["grounding_status"], "verified_model_grounded")
        self.assertFalse(res_c.get("final_model_synthesis_accepted"))

    # =========================================================================
    # E, F, R: Valid Structured Interpretation (Single & Multi-Domain) + Provenance
    # =========================================================================
    def test_e_f_r_valid_structured_interpretation_and_provenance(self) -> None:
        from scripts import gemini_live_smoke as smoke_mod

        # E: Single-domain utility structured interpretation (no free-text prose)
        res_e = self._run_al_safa_with_synthesis({
            "outcome": "",
            "interpretations": [{
                "interpretation_type": "review_utility_interaction",
                "observation_ids": ["OBS-1"],
                "domain": "utilities_water",
                "priority": "high",
                "recommended_action_id": "request_invert_depth_survey",
                "uncertainty_category": "vertical_clearance_unverified",
            }],
        })
        fa_e = res_e["final_assessment"]
        self.assertEqual(fa_e["grounding_status"], "verified_model_grounded", f"Valid structured interpretation failed: {fa_e}")
        self.assertTrue(res_e.get("final_model_synthesis_accepted"))
        self.assertIsInstance(fa_e.get("model_interpretation"), dict)
        self.assertIn("56.0", fa_e["model_interpretation"]["summary"])
        self.assertEqual(smoke_mod.evaluate_agentic_execution_quality(res_e), [])
        # R: Mocked provenance MUST still fail live inference predicate
        self.assertTrue(len(smoke_mod.evaluate_live_inference_provenance(res_e)) > 0)

        # F: Multi-domain (utility + accessibility)
        res_f = self._run_al_safa_with_synthesis({
            "outcome": "",
            "interpretations": [
                {
                    "interpretation_type": "request_invert_depth_evidence",
                    "observation_ids": ["OBS-1"],
                    "domain": "utilities_water",
                    "priority": "high",
                    "recommended_action_id": "request_invert_depth_survey",
                    "uncertainty_category": "vertical_clearance_unverified",
                },
                {
                    "interpretation_type": "review_accessibility_impact",
                    "observation_ids": ["OBS-3"],
                    "domain": "accessibility",
                    "priority": "medium",
                    "recommended_action_id": "review_accessible_route_width",
                    "uncertainty_category": "synthetic_threshold_only",
                },
            ],
        })
        self.assertEqual(res_f["final_assessment"]["grounding_status"], "verified_model_grounded")
        self.assertEqual(len(res_f["final_assessment"]["model_interpretation"]["rendered_items"]), 2)

    # =========================================================================
    # G: Exact Unrelated Water vs Electrical Correspondence Reproduction
    # =========================================================================
    def test_g_unrelated_water_and_electrical_correspondence_not_contradictory(self) -> None:
        pid = self._make_custom_project("Contra G M13A6", make_base_site_geometry(9.0, 6.0))
        self._insert_response(pid, "RESP-A", title="Water Plan W1", discipline="utilities_water", drawing="A", revision="R01", text="Water plan W1 accepted.", classification="complete_response")
        self._insert_response(pid, "RESP-B", title="Electrical Plan E2", discipline="utilities_electrical", drawing="B", revision="R01", text="Electrical plan E2 rejected.", classification="negative_response")

        seq = [
            json.dumps({"action": "call_tool", "tool_name": "retrieve_project_documents", "tool_args": {"query": "water electrical"}, "rationale": "Retrieve correspondence."}),
            json.dumps({
                "action": "identify_contradiction",
                "contradiction_evidence_ids": ["RESP-A", "RESP-B"],
                "contradiction_note": "Road closure ordered.",
                "rationale": "Check discrepancies.",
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
                json={"goal": "Check correspondence", "execution_mode": "model_assisted_multiturn"},
            ).json()

        fa = res["final_assessment"]
        self.assertEqual(fa.get("contradictory_evidence"), [], f"Unrelated water/electrical created contradiction: {fa}")
        self.assertNotIn("contradictory_evidence", fa["authoritative_assessment"]["conclusion_categories"])
        self.assertNotIn("Road closure", json.dumps(fa))
        self.assertTrue(any(r.get("reason") == "unrelated_evidence" for r in (res.get("rejected_actions") or [])), res.get("rejected_actions"))

    # =========================================================================
    # H-P: Deterministic Contradiction Verification Matrix
    # =========================================================================
    def test_h_to_p_contradiction_verification_matrix(self) -> None:
        ev_reg = {
            "R-W1": {"evidence_id": "R-W1", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "W-101", "revision_id": "R01", "referenced_revision": "R01", "classification": "complete_response", "applicability": "current", "excerpt": "Accepted"},
            "R-W2": {"evidence_id": "R-W2", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "W-202", "revision_id": "R01", "referenced_revision": "R01", "classification": "negative_response", "applicability": "current", "excerpt": "Rejected"},
            "R-SAME-OK": {"evidence_id": "R-SAME-OK", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R01", "referenced_revision": "R01", "target_finding_id": "F-102", "classification": "complete_response", "applicability": "current", "excerpt": "Accepted"},
            "R-SAME-NO": {"evidence_id": "R-SAME-NO", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R01", "referenced_revision": "R01", "target_finding_id": "F-102", "classification": "negative_response", "applicability": "current", "excerpt": "Rejected"},
            "R-SUP": {"evidence_id": "R-SUP", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R00", "referenced_revision": "R00", "target_finding_id": "F-102", "classification": "negative_response", "applicability": "superseded", "excerpt": "Old rejection"},
            "R-SPOOF": {"evidence_id": "R-SPOOF", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R01", "referenced_revision": "R01", "target_finding_id": "F-102", "classification": "complete_response", "applicability": "current", "excerpt": "[negative_response] Water plan accepted."},
            "R-COND": {"evidence_id": "R-COND", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R01", "referenced_revision": "R01", "target_finding_id": "F-102", "classification": "conditional_response", "applicability": "current", "excerpt": "Conditional"},
            "R-INSUFF": {"evidence_id": "R-INSUFF", "project_id": "P1", "source_type": "correspondence", "discipline": "utilities_water", "referenced_drawing": "A-101", "revision_id": "R01", "referenced_revision": "R01", "target_finding_id": "F-102", "classification": "insufficient_response", "applicability": "current", "excerpt": "Pending"},
            "R-UNREL": {"evidence_id": "R-UNREL", "project_id": "P1", "source_type": "correspondence", "discipline": "landscaping", "referenced_drawing": "L-900", "revision_id": "R01", "referenced_revision": "R01", "classification": "negative_response", "applicability": "current", "excerpt": "Tree rejected"},
        }
        obs_reg = {
            "OBS-R06": {"observation_id": "OBS-R06", "project_id": "P1", "revision_id": "R00", "domain": "utilities_water", "element_id": "water_corridor", "property": "water_corridor.overlap_sqm", "value": 0.0, "unit": "sqm", "status": "no_identified_issue", "applicability": "historical_reference"},
            "OBS-R07": {"observation_id": "OBS-R07", "project_id": "P1", "revision_id": "R01", "domain": "utilities_water", "element_id": "water_corridor", "property": "water_corridor.overlap_sqm", "value": 56.0, "unit": "sqm", "status": "potential_impact_review_required", "applicability": "current"},
            "OBS-EL1": {"observation_id": "OBS-EL1", "project_id": "P1", "revision_id": "R01", "domain": "accessibility", "element_id": "accessible_route_branch", "property": "accessible_route.available_width_m", "value": 2.2, "unit": "m", "status": "no_identified_issue", "applicability": "current"},
            "OBS-EL2": {"observation_id": "OBS-EL2", "project_id": "P1", "revision_id": "R01", "domain": "accessibility", "element_id": "pedestrian_route_main", "property": "accessible_route.available_width_m", "value": 1.1, "unit": "m", "status": "potential_impact_review_required", "applicability": "current"},
        }

        def _v(ids: list[str]) -> dict:
            return ground_mod.verify_evidence_contradiction(
                ids,
                project_id="P1",
                active_revision_id="R01",
                observation_registry=obs_reg,
                evidence_registry=ev_reg,
            )

        # H: Same discipline, unrelated drawings
        self.assertEqual(_v(["R-W1", "R-W2"])["status"], "unrelated_evidence")
        # I & M: Genuine same-subject conflict -> confirmed_contradiction with server-owned text
        res_i = _v(["R-SAME-OK", "R-SAME-NO"])
        self.assertEqual(res_i["status"], "confirmed_contradiction")
        self.assertIn("F-102", res_i["record"]["deterministic_explanation"])
        self.assertIn("R-SAME-OK", res_i["record"]["deterministic_explanation"])
        self.assertIn("R-SAME-NO", res_i["record"]["deterministic_explanation"])
        # J: Superseded correspondence
        self.assertEqual(_v(["R-SAME-OK", "R-SUP"])["status"], "superseded_evidence")
        # K: Different revisions with changed geometry -> historical_difference
        self.assertEqual(_v(["OBS-R06", "OBS-R07"])["status"], "historical_difference")
        # L: Different elements with same measured property -> unrelated_evidence
        self.assertEqual(_v(["OBS-EL1", "OBS-EL2"])["status"], "unrelated_evidence")
        # N: Misleading bracketed excerpt ignored (uses structured classification only)
        self.assertEqual(_v(["R-SAME-OK", "R-SPOOF"])["status"], "consistent_evidence")
        # O: Multiple IDs containing unrelated extra record -> unrelated_evidence
        self.assertEqual(_v(["R-SAME-OK", "R-SAME-NO", "R-UNREL"])["status"], "unrelated_evidence")
        # P: Related non-deterministic pair -> proposed_discrepancy
        self.assertEqual(_v(["R-COND", "R-INSUFF"])["status"], "proposed_discrepancy")

    # =========================================================================
    # Q: Offline Invocation Under Enabled Provider Env Vars = Zero Outbound HTTP
    # =========================================================================
    def test_q_offline_zero_outbound_http_under_enabled_env(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ["PLOTLINE_API_KEY"] = "DUMMY-KEY-NOT-REAL"
        real_post = httpx.Client.post
        hits = {"n": 0}

        def _guard(client_self, url, *args, **kwargs):
            s = str(url)
            if "testserver" in s or s.startswith("/"):
                return real_post(client_self, url, *args, **kwargs)
            hits["n"] += 1
            raise AssertionError(f"Unexpected external HTTP call: {s}")

        with patch.object(httpx.Client, "post", new=_guard):
            res = self.client.post(
                f"/api/v2/projects/{PROJECT_ID}/agent/investigate",
                json={"goal": "Check water utility conflicts", "execution_mode": "offline_deterministic"},
            ).json()

        self.assertEqual(hits["n"], 0)
        self.assertEqual(res.get("execution_mode"), "offline_deterministic")


if __name__ == "__main__":
    unittest.main()
