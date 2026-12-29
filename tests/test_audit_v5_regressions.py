"""Independent V5 regression tests reproducing all reported V4 audit defects."""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as app_module
from backend.agent import run_investigation
from backend.approval_dna import evaluate_conditions_for_revision
from backend.independent_verifier import verify_candidate_geometry_independently
from backend.reverse_design import parse_nl_request
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class AuditV5RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.prev_data = app_module.DATA
        app_module.DATA = Path(self.tmp.name)
        self.ctx = TestClient(app_module.app)
        self.client = self.ctx.__enter__()
        self.db_path = app_module.DATA / "plotline.sqlite3"

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        app_module.DATA = self.prev_data
        self.tmp.cleanup()

    def _activate_rev07_and_get_acc_finding(self) -> tuple[str, str]:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
        ws = self.client.get(f"/api/v2/projects/{PROJECT_ID}").json()
        acc = next((f for f in ws["findings"] if f["discipline"] == "accessibility"), ws["findings"][0])
        return acc["id"], acc["discipline"]

    # --- Group 1: Resolution & Revision Integrity ---
    def test_nonexistent_future_revision_rev99_rejected(self) -> None:
        fid, disc = self._activate_rev07_and_get_acc_finding()
        r = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={
                "title": "Nonexistent revision letter",
                "issuing_discipline": disc,
                "response_text": "Drawing A-101 revision REV-99 is approved. The accessible route is confirmed acceptable.",
                "target_finding_id": fid,
                "scenario_preset": "custom",
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertNotEqual(data["classification"], "complete_response", f"REV-99 falsely classified as {data['classification']}")
        confirm = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{fid}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "confirmed": True,
                "linked_response_id": data["id"],
                "engineer_note": "Trying nonexistent REV-99 response.",
            },
        )
        self.assertEqual(confirm.status_code, 422, f"Expected 422 for REV-99, got {confirm.status_code}: {confirm.text}")

    def test_facade_lighting_scope_cannot_resolve_accessibility(self) -> None:
        fid, disc = self._activate_rev07_and_get_acc_finding()
        r = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={
                "title": "Facade lighting approval",
                "issuing_discipline": disc,
                "response_text": "Drawing A-101 revision REV-07 is approved for facade lighting.",
                "target_finding_id": fid,
                "scenario_preset": "custom",
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertNotEqual(data["classification"], "complete_response", f"Facade lighting falsely complete_response for {disc}")
        confirm = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{fid}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "confirmed": True,
                "linked_response_id": data["id"],
                "engineer_note": "Trying facade lighting approval on accessibility.",
            },
        )
        self.assertEqual(confirm.status_code, 422, f"Expected 422 for facade lighting, got {confirm.status_code}: {confirm.text}")

    def test_older_approval_blocked_by_newer_rejection(self) -> None:
        fid, disc = self._activate_rev07_and_get_acc_finding()
        r1 = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={
                "title": "Earlier approval",
                "issuing_discipline": disc,
                "response_text": "Drawing A-101 revision REV-07 is approved. The accessible route is confirmed acceptable.",
                "target_finding_id": fid,
                "scenario_preset": "custom",
            },
        ).json()
        r2 = self.client.post(
            f"/api/v2/projects/{PROJECT_ID}/responses",
            json={
                "title": "Newer rejection",
                "issuing_discipline": disc,
                "response_text": "Drawing A-101 revision REV-07 is rejected. The accessible route is not approved.",
                "target_finding_id": fid,
                "scenario_preset": "custom",
            },
        ).json()
        self.assertEqual(r2["classification"], "negative_response")
        confirm = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/findings/{fid}/confirm",
            json={
                "status": "resolved_by_engineer",
                "resolution_type": "evidence_backed",
                "confirmed": True,
                "linked_response_id": r1["id"],
                "engineer_note": "Attempting to confirm using superseded older approval.",
            },
        )
        self.assertIn(confirm.status_code, (409, 422), f"Older approval bypassed newer rejection: {confirm.status_code} {confirm.text}")

    # --- Group 2: Approval DNA Verification & Rejected Conditions ---
    def test_extracted_conditions_persisted_as_unverified_in_sqlite(self) -> None:
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            run_investigation(db, PROJECT_ID, "REV-07", "Identify missing evidence")
            db.commit()
            rows = db.execute("SELECT id, verification_state FROM v2_conditions WHERE project_id=? AND id LIKE 'EXT-%'", (PROJECT_ID,)).fetchall()
        self.assertTrue(len(rows) > 0, "Expected extracted EXT-% conditions")
        for cid, vstate in rows:
            self.assertEqual(vstate, "unverified_extracted", f"{cid} persisted with verification_state={vstate}")

    def test_rejected_condition_does_not_fire_or_create_active_finding(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        patch_res = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/conditions/COND-RTA-01",
            json={"verification_state": "rejected"},
        )
        self.assertEqual(patch_res.status_code, 200, patch_res.text)
        act = self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False}).json()
        c_rta = next(c for c in act["approval_dna"]["conditions"] if c["id"] == "COND-RTA-01")
        self.assertNotEqual(c_rta["evidence_status"], "reassessment_required")
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            f_row = db.execute(
                "SELECT verification_status FROM v2_findings WHERE project_id=? AND finding_key='cond:COND-RTA-01'",
                (PROJECT_ID,),
            ).fetchone()
        if f_row:
            self.assertEqual(f_row[0], "superseded")

    def test_material_condition_edit_requires_reverification(self) -> None:
        p = self.client.patch(
            f"/api/v2/projects/{PROJECT_ID}/conditions/COND-RTA-01",
            json={"expected_value": 20.0},
        )
        self.assertEqual(p.status_code, 200, p.text)
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            vstate = db.execute(
                "SELECT verification_state FROM v2_conditions WHERE project_id=? AND id='COND-RTA-01'",
                (PROJECT_ID,),
            ).fetchone()[0]
        self.assertEqual(vstate, "pending_review")

    # --- Group 3: Engineering Units & Comparison Operators ---
    def test_unit_conversions_and_equality_operator(self) -> None:
        site = make_base_site_geometry(9.0, 6.0)
        cases = [
            ("COND-U1", "=", 8.0, "metres", "reassessment_required"),
            ("COND-U2", "=", 6000.0, "mm", "supported_by_available_evidence"),
            ("COND-U3", ">=", 5500.0, "mm", "supported_by_available_evidence"),
            ("COND-U4", "<=", 5000.0, "mm", "reassessment_required"),
            ("COND-U5", ">=", 5.0, "m2", "insufficient_evidence"),
            ("COND-U6", "~=", 6.0, "metres", "insufficient_evidence"),
        ]
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            for cid, op, val, unit, _ in cases:
                db.execute(
                    """INSERT INTO v2_conditions
                       (id, project_id, source_document_id, source_document_name, source_page, supporting_text,
                        condition_type, operator, expected_value, evidence_status, recorded_revision, recorded_at,
                        dependencies, reassessment_history, info_category, subject_element_type, property_key, expected_unit, verification_state)
                       VALUES (?, ?, 'DOC-TEST', 'Unit test', 1, 'Width check', 'numeric_min', ?, ?, 'insufficient_evidence',
                               'REV-06', '2026-01-01T00:00:00Z', '[]', '[]', 'explicit_condition', 'driveway', 'driveway.clear_width_m', ?, 'verified')""",
                    (cid, PROJECT_ID, op, json.dumps(val), unit),
                )
            out = evaluate_conditions_for_revision(db, PROJECT_ID, "REV-06", site, persist=False)
        by_id = {c["id"]: c for c in out["conditions"]}
        for cid, op, val, unit, expected_status in cases:
            with self.subTest(cid=cid, op=op, val=val, unit=unit):
                self.assertEqual(by_id[cid]["evidence_status"], expected_status, f"{cid}: {by_id[cid]['assessment_summary']}")

    # --- Group 4: Coherent Physical Geometry Verifier ---
    def test_80m_offsite_driveway_without_internal_footprint_rejected(self) -> None:
        site = make_base_site_geometry(9.0, 6.0)
        cand = {
            "driveway_center_x_m": 17.0,
            "driveway_width_m": 6.0,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[14, -80], [20, -80], [20, 14], [14, 14], [14, -80]]],
            },
        }
        res = verify_candidate_geometry_independently(site, cand)
        self.assertFalse(res["verified_feasible"], f"80m off-site driveway accepted: {res}")

    def test_unrelated_internal_footprint_polygon_rejected(self) -> None:
        site = make_base_site_geometry(9.0, 6.0)
        cand = {
            "driveway_center_x_m": 17.0,
            "driveway_width_m": 6.0,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[14, -10], [20, -10], [20, 8], [14, 8], [14, -10]]],
            },
            "internal_footprint": {
                "type": "Polygon",
                "coordinates": [[[14, 20], [20, 20], [20, 34], [14, 34], [14, 20]]],
            },
        }
        res = verify_candidate_geometry_independently(site, cand)
        self.assertFalse(res["verified_feasible"], f"Unrelated internal footprint accepted: {res}")

    def test_1m_wide_geometry_claiming_6m_metadata_rejected(self) -> None:
        site = make_base_site_geometry(9.0, 6.0)
        cand = {
            "driveway_center_x_m": 17.0,
            "driveway_width_m": 6.0,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[16.5, -2], [17.5, -2], [17.5, 14], [16.5, 14], [16.5, -2]]],
                "width_m": 6.0,
            },
        }
        res = verify_candidate_geometry_independently(site, cand)
        self.assertFalse(res["verified_feasible"], f"1m geometry claiming 6m accepted: {res}")

    # --- Group 5: Custom Project Lifecycle & Template Upload ---
    def test_custom_project_endpoints_and_template_upload_without_404_or_409(self) -> None:
        c = self.client.post("/api/v2/projects/custom", json={"name": "V5 Custom Test"})
        self.assertEqual(c.status_code, 201, c.text)
        pid = c.json()["id"]

        for ep in (f"/api/v2/projects/{pid}/changes", f"/api/v2/projects/{pid}/community-impact", f"/api/v2/projects/{pid}/approval-dna"):
            r = self.client.get(ep)
            self.assertEqual(r.status_code, 200, f"{ep} returned {r.status_code}: {r.text}")
            self.assertEqual(r.json().get("setup_status"), "setup_required")

        bad_up = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={"revision_code": "BAD", "stated_description": "Invalid", "site_geometry": {"unknown": True}},
        )
        self.assertEqual(bad_up.status_code, 422, f"Expected 422 for invalid baseline, got {bad_up.status_code}: {bad_up.text}")

        tpl = self.client.get("/api/v2/templates/custom-project").json()
        good_up = self.client.post(
            f"/api/v2/projects/{pid}/upload-revision",
            json={
                "revision_code": tpl["revision_code"],
                "stated_description": tpl["description"],
                "input_mode": "imported_structured_geometry",
                "site_geometry": tpl["site_geometry"],
            },
        )
        self.assertEqual(good_up.status_code, 201, f"Template upload failed: {good_up.status_code} {good_up.text}")
        self.assertTrue(good_up.json()["is_baseline"])

    # --- Group 6: Span-Disjoint Natural Language Request Parsing ---
    def test_nl_widen_to_8m_preserves_center_x(self) -> None:
        p = parse_nl_request("Widen to 8 m", current_center_x=35.0, current_width_m=6.0)
        self.assertEqual(p["requested_center_x_m"], 35.0)
        self.assertEqual(p["requested_width_m"], 8.0)

    def test_nl_width_before_wide_and_mm_units(self) -> None:
        p1 = parse_nl_request("Find an alternative driveway 8 metres wide at x=25 m", 35.0, 6.0)
        self.assertEqual(p1["requested_center_x_m"], 25.0)
        self.assertEqual(p1["requested_width_m"], 8.0)

        p2 = parse_nl_request("Compare three entrances with a width of 6500 mm", 17.0, 6.0)
        self.assertEqual(p2["requested_center_x_m"], 17.0)
        self.assertEqual(p2["requested_width_m"], 6.5)
        self.assertEqual(p2["num_candidates"], 3)

        p3 = parse_nl_request("Move the entrance 4 metres east without changing the width", 12.0, 6.0)
        self.assertEqual(p3["requested_center_x_m"], 16.0)
        self.assertEqual(p3["requested_width_m"], 6.0)

    # --- Group 7: Transport-Mocked Model-Assisted Agent Planning ---
    def test_model_assisted_agent_planning_and_allowlist_validation(self) -> None:
        good_mock = {
            "ok": True,
            "provider": "gemini",
            "model": "gemini-2.0-flash",
            "provider_status": "inference_succeeded",
            "text": json.dumps({
                "objectives": ["utility", "accessibility"],
                "selected_tools": ["evaluate_utility_impacts", "evaluate_accessibility"],
                "reasoning": "Focus on water and wheelchair route impacts.",
            }),
            "token_usage": {"prompt_tokens": 20, "completion_tokens": 15, "total_tokens": 35},
            "latency_ms": 15.0,
            "error_reason": None,
        }
        bad_tool_mock = {
            **good_mock,
            "text": json.dumps({
                "objectives": ["utility"],
                "selected_tools": ["drop_database"],
                "reasoning": "Unauthorized tool.",
            }),
        }
        with patch.dict(os.environ, {"PLOTLINE_AI_PROVIDER": "gemini", "PLOTLINE_API_KEY": "test-key", "PLOTLINE_ENABLE_MODEL_ASSIST": "1"}):
            with contextlib.closing(sqlite3.connect(self.db_path)) as db:
                with patch("backend.ai_provider._invoke_llm", return_value=good_mock):
                    run_ok = run_investigation(db, PROJECT_ID, "REV-07", "Check utility and accessibility")
                with patch("backend.ai_provider._invoke_llm", return_value=bad_tool_mock):
                    run_bad = run_investigation(db, PROJECT_ID, "REV-07", "Check utility")
        self.assertTrue(run_ok.get("model_plan_used"), f"Expected model_plan_used=True, got {run_ok.get('inference_mode')}")
        # Mocked _invoke_llm patch must report mocked provenance, never live_llm.
        self.assertEqual(run_ok.get("inference_mode"), "mocked_llm")
        self.assertEqual(run_ok.get("inference_provenance"), "mocked_adapter")
        self.assertFalse(run_bad.get("model_plan_used", False))
        self.assertEqual(run_bad.get("inference_mode"), "deterministic_fallback")


if __name__ == "__main__":
    unittest.main()
