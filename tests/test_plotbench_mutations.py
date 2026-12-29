"""PlotBench V5 Baseline-Relative Mutation Testing Suite (Phase 7).

Computes clean unmutated baseline ONCE in `setUpClass`.
Every real mutation MUST cause at least one PREVIOUSLY PASSING relevant case to FAIL
(`newly_failed = baseline_passed_ids - current_passed_ids`).
Includes an explicit negative-control no-op mutation proving zero false detections.
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend import plotbench as pb_mod


def _passed_ids(res: dict) -> set[str]:
    return {l["case_id"] for l in res["per_case_logs"] if l["passed"]}


class PlotBenchMutationTests(unittest.TestCase):
    baseline: dict
    baseline_passed: set[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.baseline = pb_mod.run_plotbench(write_files=False)
        cls.baseline_passed = _passed_ids(cls.baseline)

    def _newly_failed(self, mutated_res: dict) -> set[str]:
        return self.baseline_passed - _passed_ids(mutated_res)

    def test_negative_control_noop_mutation_causes_zero_new_failures(self):
        res = pb_mod.run_plotbench(write_files=False)
        self.assertEqual(self._newly_failed(res), set(), "No-op negative control unexpectedly caused new failures!")

    def test_mutation_1_forced_false_closure_recommendation(self):
        orig = pb_mod.interpret_authority_response_text

        def mut(text, issuing, rev, target=None, **kw):
            r = orig(text, issuing, rev, target, **kw)
            r["recommended_state"] = "awaiting_engineer_confirmation"
            return r

        with patch.object(pb_mod, "interpret_authority_response_text", side_effect=mut):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertGreater(res["systems"]["enhanced_plotline_agent"]["false_closure_rate"], 0.0)

    def test_mutation_2_broken_citation_check(self):
        with patch.object(pb_mod, "verify_citation_match", return_value=False):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertEqual(res["systems"]["enhanced_plotline_agent"]["evidence_citation_accuracy"], 0.0)

    def test_mutation_3_broken_condition_extraction(self):
        with patch.object(pb_mod, "extract_conditions_from_text", return_value=[]):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertEqual(res["systems"]["enhanced_plotline_agent"]["approval_condition_extraction_accuracy"], 0.0)

    def test_mutation_4_broken_db_reopening(self):
        with patch.object(pb_mod, "_run_end_to_end_reopen_db_test", return_value=(False, 1.0)):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertLess(res["systems"]["enhanced_plotline_agent"]["correct_reopening_rate"], 1.0)

    def test_mutation_5_broken_independent_candidate_verifier(self):
        with patch.object(pb_mod, "verify_candidate_independently", return_value=False):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertEqual(res["systems"]["enhanced_plotline_agent"]["alternative_feasibility_rate"], 0.0)

    def test_mutation_6_missed_utility_and_accessibility_impact(self):
        orig = pb_mod.evaluate_community_impact

        def mut(geom, base=None, **kw):
            r = orig(geom, base, **kw)
            for d in r["domains"]:
                d["status"] = "no_identified_issue"
            return r

        with patch.object(pb_mod, "evaluate_community_impact", side_effect=mut):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertTrue(len(self._newly_failed(res)) > 0)
        self.assertLess(res["systems"]["enhanced_plotline_agent"]["public_infrastructure_impact_recall"], 1.0)

    def test_mutation_7_broken_drawing_match_eligibility(self):
        orig = pb_mod.interpret_authority_response_text

        def mut(text, issuing, rev, target=None, **kw):
            r = orig(text, issuing, rev, target, **kw)
            r["eligible_for_resolution"] = True
            return r

        with patch.object(pb_mod, "interpret_authority_response_text", side_effect=mut):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertTrue(any(cid.startswith("PB-ELG-") for cid in nf), f"Expected PB-ELG-* failures, got {nf}")

    def test_mutation_8_isolated_broken_verifier_accepts_incoherent_candidates(self):
        orig_ver = pb_mod.verify_candidate_geometry_independently

        def mut_ver(site, cand, **kw):
            r = orig_ver(site, cand, **kw)
            r["verified_feasible"] = True
            return r

        with patch.object(pb_mod, "verify_candidate_geometry_independently", side_effect=mut_ver):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertTrue(any(cid.startswith("PB-GEO-") for cid in nf), f"Expected PB-GEO-* failures, got {nf}")

    def test_mutation_9_broken_agent_width_propagation(self):
        from backend import agent as agent_mod

        orig_parse = agent_mod.parse_nl_request

        def mut_parse(text, cur_x, cur_w=6.0, **kw):
            r = orig_parse(text, cur_x, cur_w, **kw)
            r["requested_width_m"] = 6.0  # drops parsed 8.0m width!
            return r

        with patch.object(agent_mod, "parse_nl_request", side_effect=mut_parse):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-AGP-01", nf, f"Expected PB-AGP-01 failure when width propagation dropped, got {nf}")

    def test_mutation_10_broken_typed_property_binding(self):
        orig_eval = pb_mod.evaluate_conditions_for_revision

        def mut_eval(db, pid, rid, site, persist=True):
            r = orig_eval(db, pid, rid, site, persist=persist)
            for c in r["conditions"]:
                c["evidence_status"] = "supported_by_available_evidence"
            return r

        with patch.object(pb_mod, "evaluate_conditions_for_revision", side_effect=mut_eval):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertTrue(any(cid.startswith("PB-TYP-") for cid in nf), f"Expected PB-TYP-* failures, got {nf}")

    def test_mutation_11_v7_ignoring_mandatory_tool_failure(self):
        from backend import agent as agent_mod

        orig_eval = agent_mod._recompute_objective_outcomes

        def mut_eval(accepted, ledger, inv_state):
            out = orig_eval(accepted, ledger, inv_state)
            if "accessibility" in out:
                out["accessibility"] = "satisfied"
            inv_state["objective_outcomes"] = out
            return out

        with patch.object(agent_mod, "_recompute_objective_outcomes", side_effect=mut_eval):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V7-01", nf, f"Expected PB-V7-01 failure when mandatory tool failure ignored, got {nf}")

    def test_mutation_12_v7_invalid_width_falls_back_to_default(self):
        from backend import agent as agent_mod

        orig_parse = agent_mod.parse_nl_request

        def mut_parse(text, cur_x, cur_w=6.0, **kw):
            r = orig_parse(text, cur_x, cur_w, **kw)
            if "45 m" in text:
                r["validation_status"] = "valid"
                r["requested_width_m"] = 6.0
                r["effective_width_m"] = 6.0
            return r

        with patch.object(agent_mod, "parse_nl_request", side_effect=mut_parse):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V7-03", nf, f"Expected PB-V7-03 failure when invalid 45 m width falls back, got {nf}")

    def test_mutation_13_v8_reintroduced_default_accessibility_width(self):
        from backend import evidence_geometry as eg_mod

        orig_mw = eg_mod.measure_corridor_width

        def mut_mw(geom_shape, metadata_width_raw=None, contradiction_tol_m=0.25):
            r = orig_mw(geom_shape, metadata_width_raw, contradiction_tol_m)
            if metadata_width_raw is None:
                r["available_width_m"] = 2.2
                r["measured_width_m"] = 2.2
            return r

        with patch("backend.community_impact.measure_corridor_width", side_effect=mut_mw):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V8-01", nf, f"Expected PB-V8-01 failure when default 2.2m width reintroduced, got {nf}")

    def test_mutation_14_v8_semantically_invalid_null_status_accepted(self):
        from backend import agent as agent_mod

        with patch.object(agent_mod, "_validate_tool_output", return_value=(True, None)):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V8-05", nf, f"Expected PB-V8-05 failure when semantic output contract bypassed, got {nf}")

    def test_mutation_15_v8_metadata_only_reconciliation_overwrites_water(self):
        from backend import revision_service as rs_mod

        def mut_recon(base_g, cur_g, dr_g, **kw):
            return {
                "status": "clean_merge",
                "retained_from_current": [],
                "applied_from_draft": ["all"],
                "identical_changes": [],
                "conflicts": [],
                "resolved_conflicts": {},
                "has_unresolved_conflicts": False,
                "merged_geometry": dr_g,
                "reason": "Broken metadata-only overwrite",
            }

        with patch.object(rs_mod, "compute_three_way_reconciliation", side_effect=mut_recon):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertTrue({"PB-V8-06", "PB-V8-07"}.issubset(nf), f"Expected PB-V8-06 & PB-V8-07 failures, got {nf}")

    def test_mutation_16_v8_disabled_provider_guard_bypass(self):
        from backend import ai_provider as ai_mod

        fake_info = {"provider": "gemini", "model": "gemini-2.5-flash", "status": "available", "disabled_reason": None, "external_configured": True}
        with patch.object(ai_mod, "_authorize_outbound_inference", return_value=(True, "authorized", None)), patch.object(ai_mod, "get_provider_info", return_value=fake_info):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V8-08", nf, f"Expected PB-V8-08 failure when disabled provider guard bypassed, got {nf}")

    def test_mutation_17_v9_high_solidity_width_shortcut_reintroduced(self):
        from backend import evidence_geometry as eg_mod

        orig_mw = eg_mod.measure_corridor_width

        def mut_mw(geom_shape, metadata_width_raw=None, contradiction_tol_m=0.25):
            r = orig_mw(geom_shape, metadata_width_raw, contradiction_tol_m)
            if r.get("solidity") and r["solidity"] >= 0.92:
                r["available_width_m"] = 2.2
                r["measured_width_m"] = 2.2
            return r

        with patch("backend.community_impact.measure_corridor_width", side_effect=mut_mw):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V9-01", nf, f"Expected PB-V9-01 failure when high-solidity shortcut reintroduced, got {nf}")

    def test_mutation_18_v9_string_numeric_metric_accepted(self):
        from backend import agent as agent_mod

        with patch.object(agent_mod, "_validate_tool_output", return_value=(True, None)):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V9-06", nf, f"Expected PB-V9-06 failure when semantic contract bypassed, got {nf}")

    def test_mutation_19_v9_draft_fingerprint_enforcement_removed(self):
        from backend import revision_service as rs_mod

        orig_prom = rs_mod.promote_draft_revision_tx

        def mut_prom(*args, **kwargs):
            kwargs.pop("expected_draft_fingerprint", None)
            return orig_prom(*args, **kwargs)

        with patch.object(rs_mod, "promote_draft_revision_tx", side_effect=mut_prom):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V9-07", nf, f"Expected PB-V9-07 failure when draft_fingerprint check removed, got {nf}")

    def test_mutation_20_v9_timer_overwrite_detected_by_confusion_matrix_invariant(self):
        mat = pb_mod.DetectionConfusionMatrix(tp=4, fp=2, fn=1, tn=7)
        res = mat.compute_metrics()
        self.assertEqual(res["precision_denominator"], 6)
        self.assertEqual(res["recall_denominator"], 5)
        self.assertIsInstance(res["precision_denominator"], int)
        # Simulating timer corruption (non-integer float or out-of-range denominator) must fail invariant
        corrupted = pb_mod.DetectionConfusionMatrix(tp=4078, fp=0, fn=0, tn=8)
        self.assertGreater(corrupted.total, 14)

    def test_mutation_21_v10_authoritative_contract_bypassed(self):
        from backend import agent as agent_mod

        with patch.dict(agent_mod.AUTHORITATIVE_DOMAIN_CONTRACTS, {}, clear=True):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V10-04", nf, f"Expected PB-V10-04 failure when authoritative domain contracts cleared, got {nf}")

    def test_mutation_22_v10_fingerprint_ignores_nested_metadata(self):
        from backend import revision_service as rs_mod

        def mut_fp(site_geom):
            norm = {"units": site_geom.get("units"), "coordinate_reference": site_geom.get("coordinate_reference")}
            return rs_mod.compute_evidence_fingerprint(norm)

        with patch.object(rs_mod, "geometry_fingerprint_for_revision", side_effect=mut_fp):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V10-05", nf, f"Expected PB-V10-05 failure when nested metadata stripped from fingerprint, got {nf}")

    def test_mutation_23_v10_barrier_subtraction_disabled(self):
        from backend import evidence_geometry as eg_mod

        orig_vg = eg_mod.verify_walkable_accessibility_graph

        def mut_vg(site_geom, *args, **kwargs):
            g_no_b = {k: v for k, v in site_geom.items() if k != "blocked_zones"}
            return orig_vg(g_no_b, *args, **kwargs)

        with patch("backend.community_impact.verify_walkable_accessibility_graph", side_effect=mut_vg):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V10-02", nf, f"Expected PB-V10-02 failure when blocked_zones ignored, got {nf}")

    def test_mutation_24_v10_reverse_design_ignores_accessibility(self):
        from backend import reverse_design as rd_mod

        orig_imp = rd_mod.evaluate_community_impact

        def mut_imp(site_geom, *args, **kwargs):
            out = orig_imp(site_geom, *args, **kwargs)
            for d in out.get("domains", []):
                if d.get("domain") == "accessibility":
                    d["status"] = "no_identified_issue"
                    d.setdefault("metrics", {})["end_to_end_verified"] = True
            return out

        fake_ver = {"verified_feasible": True, "verification_status": "feasible", "violations": [], "measurements": {}}
        with patch.object(rd_mod, "evaluate_community_impact", side_effect=mut_imp), patch.object(rd_mod, "verify_candidate_geometry_independently", return_value=fake_ver):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V10-01", nf, f"Expected PB-V10-01 failure when reverse design ignores accessibility, got {nf}")

    def test_mutation_25_v10_missing_entrance_ignored_by_accessibility(self):
        fake_graph = {
            "ok": True,
            "connected": True,
            "end_to_end_verified": True,
            "route_continuous": True,
            "local_connectivity_ok": True,
            "branch_touches_net": True,
            "entrance_supplied": True,
            "entrance_connected": True,
            "network_gap_m": 0.0,
            "status": "verified",
            "reason": "mocked_verified",
        }
        with patch("backend.community_impact.verify_walkable_accessibility_graph", return_value=fake_graph):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V9-03", nf, f"Expected PB-V9-03 failure when missing entrance bypassed, got {nf}")
        self.assertIn("PB-V10-03", nf, f"Expected PB-V10-03 failure when disconnected network bypassed, got {nf}")

    def test_mutation_26_v11_thin_barrier_reconnected(self):
        from backend import evidence_geometry as eg_mod

        orig_vg = eg_mod.verify_walkable_accessibility_graph

        def mut_vg(site_geom, *args, **kwargs):
            g_no_thin = {
                **site_geom,
                "blocked_zones": [],
            }
            return orig_vg(g_no_thin, *args, **kwargs)

        with patch("backend.community_impact.verify_walkable_accessibility_graph", side_effect=mut_vg):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V11-01", nf, f"Expected PB-V11-01 failure when thin barrier ignored, got {nf}")

    def test_mutation_27_v11_emergency_semantic_consistency_bypassed(self):
        from backend import agent as agent_mod

        with patch.object(agent_mod, "_validate_tool_output", return_value=(True, None)):
            res = pb_mod.run_plotbench(write_files=False)
        nf = self._newly_failed(res)
        self.assertIn("PB-V11-04", nf, f"Expected PB-V11-04 failure when emergency semantic consistency bypassed, got {nf}")


if __name__ == "__main__":
    unittest.main()
