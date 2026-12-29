"""Independent tests for goal-driven agent planning (Phase 4)."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.agent import run_investigation
from backend.migrations import migrate
from backend.synthetic_project import PROJECT_ID, seed_al_safa_project


class AgentPlanningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp.name)
        self.db = sqlite3.connect(self.data_dir / "plotline.sqlite3")
        migrate(self.db)
        seed_al_safa_project(self.db, self.data_dir, active_revision="REV-07")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _tools_for(self, goal: str) -> list[str]:
        run = run_investigation(self.db, PROJECT_ID, "REV-07", goal=goal)
        return [s.get("selected_tool") or s.get("tool") for s in run["steps"]]

    def test_different_goals_produce_different_tool_sequences(self):
        goals = {
            "utility": "Investigate only utility conflicts.",
            "accessibility": "Check the accessible pedestrian route.",
            "alternatives": "Find alternative positions for the driveway.",
            "reopened": "Explain why the earlier review was reopened.",
            "missing": "Identify missing supporting documents.",
            "correspondence": "Review the most recent authority correspondence.",
            "compare": "Compare the current design against Revision 06.",
            "emergency": "Investigate whether the latest modification affects emergency access.",
        }
        seqs = {k: self._tools_for(g) for k, g in goals.items()}
        # Distinct goals must NOT all run the identical canned sequence
        unique_seqs = {tuple(v) for v in seqs.values()}
        self.assertGreaterEqual(len(unique_seqs), 6, f"Expected >=6 distinct tool plans, got: {seqs}")
        self.assertIn("evaluate_utility_impacts", seqs["utility"])
        self.assertNotIn("rank_design_alternatives", seqs["utility"])
        self.assertIn("evaluate_accessibility", seqs["accessibility"])
        self.assertNotIn("evaluate_utility_impacts", seqs["accessibility"])
        self.assertIn("evaluate_emergency_access", seqs["emergency"])
        self.assertNotIn("rank_design_alternatives", seqs["emergency"])

    def test_step_records_include_structured_planning_fields(self):
        run = run_investigation(self.db, PROJECT_ID, "REV-07", goal="Investigate only utility conflicts.")
        step = run["steps"][0]
        for field in (
            "goal", "required_evidence", "selected_tool", "validated_arguments",
            "observable_action", "execution_status", "evidence_ids", "next_action",
        ):
            self.assertIn(field, step, f"Missing planning field: {field}")
        self.assertIn("stopping_reason", run)

    def test_repeated_investigation_does_not_duplicate_tasks(self):
        run_investigation(self.db, PROJECT_ID, "REV-07", goal="Investigate only utility conflicts.")
        c1 = self.db.execute("SELECT COUNT(*) FROM v2_tasks WHERE project_id=?", (PROJECT_ID,)).fetchone()[0]
        run_investigation(self.db, PROJECT_ID, "REV-07", goal="Investigate only utility conflicts.")
        c2 = self.db.execute("SELECT COUNT(*) FROM v2_tasks WHERE project_id=?", (PROJECT_ID,)).fetchone()[0]
        self.assertEqual(c1, c2)


if __name__ == "__main__":
    unittest.main()
