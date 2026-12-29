"""Independent tests for geometry-derived pedestrian & accessibility routing (Phase 6)."""
import unittest

from backend.community_impact import evaluate_community_impact
from backend.synthetic_project import make_base_site_geometry


class AccessibilityGraphTests(unittest.TestCase):
    def test_disconnected_route_returns_none_detour_not_fixed_18(self):
        g = make_base_site_geometry(26.0, 6.0)  # blocks accessible branch at x=26
        g["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[24, 1], [28, 1], [28, 9], [24, 9], [24, 1]]]}]
        res = evaluate_community_impact(g)
        ped = next(d for d in res["domains"] if d["domain"] == "pedestrian_connectivity")
        self.assertFalse(ped["metrics"]["crossing_route_continuous"])
        # Must NOT return hardcoded 18.0 when disconnected with no alternate path!
        self.assertIsNone(ped["metrics"]["estimated_detour_m"])

    def test_at_grade_crossing_without_blocked_zone_is_potential_conflict_not_disconnection(self):
        g = make_base_site_geometry(15.0, 6.0)  # crosses main pavement line only
        res = evaluate_community_impact(g)
        ped = next(d for d in res["domains"] if d["domain"] == "pedestrian_connectivity")
        self.assertEqual(ped["status"], "potential_impact_review_required")
        self.assertTrue(ped["metrics"]["crossing_route_continuous"])
        self.assertEqual(ped["metrics"]["estimated_detour_m"], 0.0)

    def test_geometry_derived_detour_with_alternate_path(self):
        g = make_base_site_geometry(9.0, 6.0)
        # Custom pedestrian network with direct path (10m) and detour path (24m)
        g["pedestrian_network"] = {
            "origin": [0.0, 2.0],
            "destination": [10.0, 2.0],
            "segments": [
                {"id": "direct", "coordinates": [[0.0, 2.0], [10.0, 2.0]]},
                {"id": "detour_a", "coordinates": [[0.0, 2.0], [0.0, 9.0]]},
                {"id": "detour_b", "coordinates": [[0.0, 9.0], [10.0, 9.0]]},
                {"id": "detour_c", "coordinates": [[10.0, 9.0], [10.0, 2.0]]},
            ],
        }
        g["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[4.0, 1.0], [6.0, 1.0], [6.0, 3.0], [4.0, 3.0], [4.0, 1.0]]]}]
        res = evaluate_community_impact(g)
        ped = next(d for d in res["domains"] if d["domain"] == "pedestrian_connectivity")
        self.assertTrue(ped["metrics"]["crossing_route_continuous"])
        self.assertAlmostEqual(ped["metrics"]["estimated_detour_m"], 14.0, places=1)


if __name__ == "__main__":
    unittest.main()
