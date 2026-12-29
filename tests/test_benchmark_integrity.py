"""Independent negative-control tests for PlotBench integrity (Phase 9)."""
import unittest

from backend.plotbench import (
    run_external_evaluation,
    run_plotbench,
    verify_candidate_independently,
    verify_citation_match,
)
from backend.synthetic_project import make_base_site_geometry


class BenchmarkIntegrityTests(unittest.TestCase):
    def test_bad_citation_fails_verification(self):
        expected = {"document_id": "DOC-NOC-RTA-06", "page": 1, "quote": "west of x=18.0 m"}
        good = {"document_id": "DOC-NOC-RTA-06", "page": 1, "quote": "Vehicle driveway centreline must remain west of x=18.0 m"}
        bad_doc = {"document_id": "DOC-WRONG", "page": 1, "quote": "west of x=18.0 m"}
        bad_page = {"document_id": "DOC-NOC-RTA-06", "page": 3, "quote": "west of x=18.0 m"}
        self.assertTrue(verify_citation_match(good, expected))
        self.assertFalse(verify_citation_match(bad_doc, expected))
        self.assertFalse(verify_citation_match(bad_page, expected))

    def test_independent_candidate_verifier_catches_infeasible_candidate(self):
        g = make_base_site_geometry(9.0, 6.0)
        self.assertTrue(verify_candidate_independently(g, center_x=17.0, width_m=6.0))
        # Overlaps DN300 water corridor (34..39)
        self.assertFalse(verify_candidate_independently(g, center_x=36.0, width_m=6.0))

    def test_plotbench_reports_denominators_and_latency_breakdown(self):
        res = run_plotbench(write_files=False)
        metrics = res["systems"]["enhanced_plotline_agent"]
        self.assertIn("latency_breakdown_ms", res)
        self.assertIn("denominators", res)
        self.assertIn("reopening_end_to_end_db", res["denominators"])
        self.assertGreater(res["denominators"]["citation_accuracy"], 0)
        self.assertIsNotNone(metrics["false_closure_rate"])

    def test_external_evaluation_accepts_negative_control_dataset(self):
        ext = [
            {
                "id": "EXT-NEG-01",
                "kind": "response",
                "text": "Not approved despite earlier discussion.",
                "issuing_discipline": "roads",
                "target_discipline": "roads",
                "active_rev": "R02",
                "expected_classification": "negative_response",
            },
        ]
        out = run_external_evaluation(ext)
        self.assertEqual(out["total_cases"], 1)
        self.assertEqual(out["passed"], 1)


if __name__ == "__main__":
    unittest.main()
