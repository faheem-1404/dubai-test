"""Independent resolution integrity & override validation tests (Phase 8)."""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.synthetic_project import PROJECT_ID


class ResolutionIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.prev_data = app_module.DATA
        app_module.DATA = Path(self.temp.name)
        self.ctx = TestClient(app_module.app)
        self.client = self.ctx.__enter__()
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        self.finding_id = ws["findings"][0]["id"]

    def tearDown(self):
        self.ctx.__exit__(None, None, None)
        app_module.DATA = self.prev_data
        self.temp.cleanup()

    def test_evidence_backed_resolution_rejects_missing_response(self):
        r = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{self.finding_id}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "engineer_note": "Trying to resolve without response evidence.",
                "confirmed": True,
            },
        )
        self.assertEqual(r.status_code, 422)

    def test_engineer_override_requires_explicit_reason(self):
        r_bad = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{self.finding_id}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "engineer_override",
                "engineer_note": "Overriding condition.",
                "confirmed": True,
            },
        )
        self.assertEqual(r_bad.status_code, 422)

        r_ok = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{self.finding_id}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "engineer_override",
                "engineer_note": "Override documented for design workshop.",
                "override_reason": "Temporary construction staging approved by senior lead engineer.",
                "confirmed": True,
            },
        )
        self.assertEqual(r_ok.status_code, 200)

    def test_whitespace_only_note_rejected(self):
        r = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{self.finding_id}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "engineer_override",
                "engineer_note": "          ",
                "override_reason": "Valid override reason here.",
                "confirmed": True,
            },
        )
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
