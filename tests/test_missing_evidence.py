"""Independent missing-evidence and invalid-geometry tests (Phase 5)."""
import copy
import unittest

from backend.community_impact import evaluate_community_impact
from backend.reverse_design import evaluate_candidate
from backend.synthetic_project import make_base_site_geometry


class MissingEvidenceTests(unittest.TestCase):
    def test_removing_all_infrastructure_layers_never_returns_no_issue(self):
        g = make_base_site_geometry(9.0, 6.0)
        for key in (
            "accessible_route_branch",
            "water_corridor",
            "electrical_corridor",
            "emergency_corridor",
            "pedestrian_route_main",
            "pedestrian_crossing",
        ):
            g.pop(key, None)
        res = evaluate_community_impact(g)
        for d in res["domains"]:
            if d["domain"] != "sustainability_rework":
                self.assertNotEqual(
                    d["status"],
                    "no_identified_issue",
                    f"Domain {d['domain']} falsely reported no_identified_issue when layers were missing!",
                )
        # Disrupted index must NOT claim 0.0 when evidence is insufficient
        self.assertIsNone(res["transparent_comparison_index"]["value"])

    def test_missing_single_water_corridor_reports_insufficient_and_none_metric(self):
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("water_corridor")
        res = evaluate_community_impact(g)
        util = next(d for d in res["domains"] if d["domain"] == "public_utilities")
        self.assertIn(util["status"], ("insufficient_evidence", "partially_assessed"))
        self.assertIn("water_corridor", util["missing_layers"])
        self.assertIsNone(util["metrics"]["water_corridor_overlap_sqm"])

    def test_missing_driveway_marks_domains_insufficient(self):
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("driveway")
        res = evaluate_community_impact(g)
        for dom_name in ("pedestrian_connectivity", "accessibility", "public_utilities", "emergency_access"):
            d = next(x for x in res["domains"] if x["domain"] == dom_name)
            self.assertEqual(d["status"], "insufficient_evidence")

    def test_missing_units_and_crs_reported(self):
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("units", None)
        g.pop("coordinate_reference", None)
        res = evaluate_community_impact(g)
        util = next(d for d in res["domains"] if d["domain"] == "public_utilities")
        self.assertIn(util["status"], ("insufficient_evidence", "manual_review_required", "partially_assessed"))

    def test_invalid_polygon_returns_invalid_geometry(self):
        g = make_base_site_geometry(9.0, 6.0)
        # Self-intersecting bowtie polygon
        g["water_corridor"] = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [10, 10], [10, 0], [0, 10], [0, 0]]],
        }
        res = evaluate_community_impact(g)
        util = next(d for d in res["domains"] if d["domain"] == "public_utilities")
        self.assertEqual(util["status"], "invalid_geometry")

    def test_alternative_not_feasible_when_required_layer_missing(self):
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("water_corridor")
        cand = evaluate_candidate(g, 17.0, 6.0, 17.0)
        self.assertFalse(cand["feasible"])
        self.assertEqual(cand.get("feasibility_status"), "provisional_incomplete_evidence")


if __name__ == "__main__":
    unittest.main()
