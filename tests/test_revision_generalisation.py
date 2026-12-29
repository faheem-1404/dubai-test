"""Independent multi-project & revision-lineage generalisation tests (Phase 7)."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.approval_dna import is_revision_superseded
from backend.migrations import migrate
from backend.synthetic_project import (
    make_project_b_config,
    make_project_c_config,
)


class RevisionGeneralisationTests(unittest.TestCase):
    def test_project_b_and_c_configs_differ_from_al_safa(self):
        pb = make_project_b_config()
        pc = make_project_c_config()
        self.assertNotEqual(pb["project_id"], "PLT-DXB-ASR-001")
        self.assertEqual(pb["plot_width_m"], 80.0)
        self.assertIn("R01", [r["id"] for r in pb["revisions"]])
        self.assertNotIn("water_corridor", pc["revisions"][0]["site_geometry"])
        self.assertIn("P03", [r["id"] for r in pc["revisions"]])

    def test_revision_lineage_uses_parent_graph_not_lexicographic_order(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn)
        conn.execute(
            "INSERT INTO v2_projects (id,name,location,description,active_revision_id,is_demo,is_synthetic,created_at,updated_at) VALUES ('P','P','L','', 'A',0,1,'2026-01-01','2026-01-01')"
        )
        # Deliberately non-lexicographic lineage: Z01 -> A02 -> B01
        cols = "(id,project_id,revision_code,label,stated_description,parent_revision_id,is_baseline,is_active,lifecycle_state,site_geometry,created_at)"
        conn.execute(f"INSERT INTO v2_revisions {cols} VALUES ('Z01','P','Z01','First','',NULL,1,0,'superseded','{{}}','2026-01-01')")
        conn.execute(f"INSERT INTO v2_revisions {cols} VALUES ('A02','P','A02','Second','','Z01',0,0,'superseded','{{}}','2026-01-02')")
        conn.execute(f"INSERT INTO v2_revisions {cols} VALUES ('B01','P','B01','Third','','A02',0,1,'active','{{}}','2026-01-03')")
        self.assertTrue(is_revision_superseded(conn, "P", "Z01", "B01"))
        self.assertTrue(is_revision_superseded(conn, "P", "A02", "B01"))
        self.assertFalse(is_revision_superseded(conn, "P", "B01", "B01"))
        self.assertFalse(is_revision_superseded(conn, "P", "B01", "Z01"))
        conn.close()


if __name__ == "__main__":
    unittest.main()
