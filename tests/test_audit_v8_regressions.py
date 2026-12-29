"""Independent V8 regression tests reproducing all 6 reported V7 audit P0 defects.

Covers:
  1. P0-1: Model assistance disable switch enforced centrally with ZERO outbound HTTP requests
  2. P0-2: PlotBench offline provider isolation (ZERO outbound HTTP requests under live env)
  3. P0-3: Accessibility geometry width measurement & actual spatial connectivity (no 2.2m default)
  4. P0-4: Strict semantic tool output contracts (null/invalid status cannot satisfy objectives)
  5. P0-5: Genuine 3-way stale draft reconciliation preserving newer non-conflicting infrastructure
  6. P0-6: Fixed Gemini live smoke script (import, --help, no-auth, mocked success/failure, redaction)
"""
from __future__ import annotations

import contextlib
import copy
import importlib
import io
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import ai_provider as ai_mod
from backend import app as app_module
from backend import plotbench as pb_mod
from backend.agent import _build_toolbox, run_investigation
from backend.community_impact import evaluate_community_impact
from backend.synthetic_project import PROJECT_ID, make_base_site_geometry


class _CountingHttpClient:
    """Intercepts httpx.Client calls and counts every outbound HTTP request."""

    def __init__(self, counter: dict[str, int], mode: str = "gemini_ok"):
        self.counter = counter
        self.mode = mode

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url, **kwargs):
        self.counter["get"] += 1
        self.counter["total"] += 1
        self.counter["urls"].append(str(url))
        resp = MagicMock()
        if self.mode == "http_error":
            resp.raise_for_status.side_effect = RuntimeError("HTTP 500 simulated")
        else:
            resp.raise_for_status.return_value = None
            resp.json.return_value = {"name": "models/gemini-2.5-flash"}
        return resp

    def post(self, url, **kwargs):
        self.counter["post"] += 1
        self.counter["total"] += 1
        self.counter["urls"].append(str(url))
        resp = MagicMock()
        if self.mode == "http_error":
            resp.raise_for_status.side_effect = RuntimeError("HTTP 503 simulated")
            return resp
        if self.mode == "timeout":
            raise TimeoutError("simulated timeout")
        if self.mode == "bad_json":
            resp.raise_for_status.return_value = None
            resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "{not valid json"}]}}]}
            return resp
        if self.mode == "invalid_schema":
            resp.raise_for_status.return_value = None
            resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps({"wrong_key": 123})}]}}]}
            return resp
        resp.raise_for_status.return_value = None
        payload = kwargs.get("json") or {}
        sys_txt = json.dumps(payload).lower()
        if "selected_tools" in sys_txt or "objectives" in sys_txt:
            body_text = json.dumps({
                "objectives": ["utility", "accessibility"],
                "selected_tools": ["evaluate_utility_impacts", "evaluate_pedestrian_connectivity", "evaluate_accessibility"],
                "reasoning": "Mocked structured compound plan.",
            })
        elif "classification" in sys_txt:
            body_text = json.dumps({
                "classification": "conditional_response",
                "reasoning": "Approval depends on submitting the accessible ramp survey.",
            })
        else:
            body_text = "Mocked clarification request for synthetic utility review."
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": body_text}]}}],
            "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 20, "totalTokenCount": 60},
        }
        return resp


class AuditV8RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = dict(os.environ)
        os.environ["PLOTLINE_IGNORE_DOTENV"] = "1"
        ai_mod.reset_provider_quota_state()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = app_module.create_app(data_dir=Path(self.tmp.name))
        self.ctx = TestClient(self.app)
        self.client = self.ctx.__enter__()
        self.db_path = Path(self.tmp.name) / "plotline.sqlite3"

    def tearDown(self) -> None:
        self.ctx.__exit__(None, None, None)
        os.environ.clear()
        os.environ.update(self._env_backup)
        self.tmp.cleanup()

    def _open_db(self):
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return contextlib.closing(db)

    # =========================================================================
    # P0-1: Authoritative Model Assistance Disable Switch
    # =========================================================================
    def test_disabled_model_assist_produces_zero_outbound_requests_across_all_providers(self) -> None:
        for provider in ("gemini", "openai_compatible", "ollama"):
            for enable_val in ("0", None):
                with self.subTest(provider=provider, enable_val=enable_val):
                    os.environ["PLOTLINE_AI_PROVIDER"] = provider
                    os.environ["PLOTLINE_API_KEY"] = "dummy-secret-key-999"
                    if enable_val is None:
                        os.environ.pop("PLOTLINE_ENABLE_MODEL_ASSIST", None)
                    else:
                        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = enable_val

                    counter = {"get": 0, "post": 0, "total": 0, "urls": []}
                    with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter)):
                        draft = ai_mod.draft_clarification_message({"title": "Water check", "discipline": "utilities_water", "supporting_text": "DN300"})
                        interp = ai_mod.interpret_authority_response_text(
                            "Drawing A-101 revision REV-07 is approved subject to survey.",
                            issuing_discipline="accessibility",
                            active_revision_code="REV-07",
                            target_finding_discipline="accessibility",
                            expected_drawings=["A-101"],
                            use_llm=True,
                        )
                        plan = ai_mod.plan_investigation_with_llm("Check water and wheelchair access", ["evaluate_utility_impacts", "evaluate_accessibility"])
                        act = self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
                        self.assertEqual(act.status_code, 200)

                    self.assertEqual(counter["total"], 0, f"Disabled provider '{provider}' (enable={enable_val}) initiated {counter['total']} outbound HTTP calls: {counter['urls']}")
                    self.assertEqual(draft["inference_mode"], "deterministic_fallback")
                    self.assertEqual(draft.get("disabled_reason"), "model_assistance_disabled")
                    self.assertFalse(draft.get("inference_attempted", True))
                    self.assertEqual(interp["inference_mode"], "deterministic_fallback")
                    self.assertFalse(plan.get("model_plan_used"))

    def test_concurrent_instances_with_different_provider_policies_do_not_leak(self) -> None:
        policy_cls = getattr(ai_mod, "ProviderExecutionPolicy", None)
        self.assertIsNotNone(policy_cls, "ProviderExecutionPolicy missing from backend.ai_provider")
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "dummy-secret-key-999"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        counter_off = {"get": 0, "post": 0, "total": 0, "urls": []}
        with tempfile.TemporaryDirectory() as d_off, tempfile.TemporaryDirectory() as d_on:
            app_off = app_module.create_app(data_dir=Path(d_off), provider_policy=policy_cls(offline_only=True, model_assist_enabled=False, reason="instance_offline"))
            app_on = app_module.create_app(data_dir=Path(d_on), provider_policy=policy_cls(offline_only=False, model_assist_enabled=True))
            with TestClient(app_off) as c_off, TestClient(app_on) as c_on:
                with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter_off)):
                    r_off = c_off.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
                    self.assertEqual(r_off.status_code, 200)
                self.assertEqual(counter_off["total"], 0, "Offline instance leaked outbound HTTP calls")

                counter_on = {"get": 0, "post": 0, "total": 0, "urls": []}
                with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter_on)):
                    r_on = c_on.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": True})
                    self.assertEqual(r_on.status_code, 200)
                self.assertGreater(counter_on["total"], 0, "Explicitly enabled mocked instance did not invoke mocked provider")

    # =========================================================================
    # P0-2: Offline PlotBench Provider Isolation
    # =========================================================================
    def test_plotbench_makes_zero_outbound_provider_requests_even_when_gemini_enabled(self) -> None:
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_API_KEY"] = "dummy-secret-key-999"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"

        counter = {"get": 0, "post": 0, "total": 0, "urls": []}
        with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter)):
            res = pb_mod.run_plotbench(write_files=False)
        self.assertEqual(counter["total"], 0, f"PlotBench attempted {counter['total']} outbound provider requests: {counter['urls']}")
        self.assertEqual(res["overall_passed"], res["total_cases"])

        # After PlotBench completes, enabled mocked inference must still work without env corruption
        counter_after = {"get": 0, "post": 0, "total": 0, "urls": []}
        with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter_after)):
            draft_after = ai_mod.draft_clarification_message({"title": "Water check", "discipline": "utilities_water", "supporting_text": "DN300"})
        self.assertEqual(counter_after["total"], 1)
        self.assertEqual(draft_after["inference_mode"], "live_llm")

    # =========================================================================
    # P0-3: Accessibility Geometry Width & Actual Spatial Connectivity
    # =========================================================================
    def test_disconnected_0_6m_branch_never_reports_2_2m_continuous(self) -> None:
        g = make_base_site_geometry(9.0, 6.0)
        g["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[[41.0, 15.0], [41.6, 15.0], [41.6, 21.0], [41.0, 21.0], [41.0, 15.0]]],
            "bbox": [41.0, 15.0, 41.6, 21.0],
        }
        imp = evaluate_community_impact(g)
        acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
        self.assertNotEqual(acc["status"], "no_identified_issue")
        self.assertFalse(acc["metrics"]["route_continuous"], f"Disconnected branch marked continuous: {acc}")
        self.assertAlmostEqual(acc["metrics"]["available_width_m"], 0.6, places=2)
        self.assertEqual(acc["metrics"].get("width_evidence_source"), "geometrically_measured")
        self.assertNotIn("2.2 m", acc["summary"])

    def test_accessibility_rotated_narrow_contradictory_malformed_and_concave_bottleneck(self) -> None:
        # 1. Rotated 45-degree 1.2 m x 6.0 m branch
        base = make_base_site_geometry(9.0, 6.0)
        cx, cy = 26.0, 4.0
        half_l, half_w = 3.0, 0.6  # width = 1.2 m
        ang = math.radians(45.0)
        ca, sa = math.cos(ang), math.sin(ang)
        pts = [
            [round(cx + dx * ca - dy * sa, 4), round(cy + dx * sa + dy * ca, 4)]
            for dx, dy in [(-half_l, -half_w), (half_l, -half_w), (half_l, half_w), (-half_l, half_w), (-half_l, -half_w)]
        ]
        g_rot = copy.deepcopy(base)
        g_rot["accessible_route_branch"] = {"type": "Polygon", "coordinates": [pts]}
        acc_rot = next(d for d in evaluate_community_impact(g_rot)["domains"] if d["domain"] == "accessibility")
        self.assertAlmostEqual(acc_rot["metrics"]["measured_width_m"], 1.2, delta=0.05)

        # 2. Contradictory metadata (claims 3.0 m on a 0.8 m wide polygon)
        g_contra = copy.deepcopy(base)
        g_contra["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[[25.6, 1.75], [26.4, 1.75], [26.4, 10.0], [25.6, 10.0], [25.6, 1.75]]],
            "width_m": 3.0,
        }
        acc_contra = next(d for d in evaluate_community_impact(g_contra)["domains"] if d["domain"] == "accessibility")
        self.assertEqual(acc_contra["metrics"].get("width_evidence_source"), "contradictory_evidence")
        self.assertAlmostEqual(acc_contra["metrics"].get("measured_width_m"), 0.8, places=2)
        self.assertAlmostEqual(acc_contra["metrics"].get("documented_width_m"), 3.0, places=2)
        self.assertNotEqual(acc_contra["status"], "no_identified_issue")

        # 3. Malformed width metadata ("invalid", True, -2.0, NaN) must NEVER raise unhandled ValueError
        for bad_w in ("not-a-number", True, -2.0, float("nan")):
            g_bad = copy.deepcopy(base)
            g_bad["accessible_route_branch"]["width_m"] = bad_w
            acc_bad = next(d for d in evaluate_community_impact(g_bad)["domains"] if d["domain"] == "accessibility")
            self.assertIn(acc_bad["status"], ("manual_review_required", "invalid_geometry", "potential_impact_review_required"))

        # 4. Concave hourglass polygon (3.0 m ends narrowing to 0.9 m bottleneck at middle)
        g_neck = copy.deepcopy(base)
        g_neck["accessible_route_branch"] = {
            "type": "Polygon",
            "coordinates": [[
                [24.5, 1.75], [27.5, 1.75], [27.5, 4.5], [26.45, 5.5], [26.45, 6.5],
                [27.5, 7.5], [27.5, 10.0], [24.5, 10.0], [24.5, 7.5], [25.55, 6.5],
                [25.55, 5.5], [24.5, 4.5], [24.5, 1.75],
            ]],
        }
        acc_neck = next(d for d in evaluate_community_impact(g_neck)["domains"] if d["domain"] == "accessibility")
        self.assertLess(acc_neck["metrics"]["measured_width_m"], 1.5, f"Concave bottleneck not detected: {acc_neck['metrics']}")

    def test_missing_pedestrian_route_main_blocks_accessibility_and_agent_goal_satisfied(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "No Ped Network"}).json()["id"]
        g = make_base_site_geometry(9.0, 6.0)
        g.pop("pedestrian_route_main", None)
        up = self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "No ped route", "site_geometry": g})
        self.assertEqual(up.status_code, 201, up.text)

        imp = evaluate_community_impact(g)
        acc = next(d for d in imp["domains"] if d["domain"] == "accessibility")
        self.assertEqual(acc["status"], "insufficient_evidence", f"Missing pedestrian_route_main returned {acc['status']}")
        self.assertFalse(acc["metrics"].get("end_to_end_verified", True))

        with self._open_db() as db:
            res = run_investigation(db, pid, "R01", "Check wheelchair access")
        self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"Agent satisfied wheelchair access without pedestrian network: {res}")
        self.assertNotEqual(res.get("objective_outcomes", {}).get("accessibility"), "satisfied")

    # =========================================================================
    # P0-4: Semantically Invalid Tool Outputs
    # =========================================================================
    def test_null_or_unknown_status_tool_output_cannot_satisfy_objective(self) -> None:
        self.client.post(f"/api/v2/projects/{PROJECT_ID}/revisions/activate", json={"revision_id": "REV-07", "run_agent": False})
        orig_build = _build_toolbox

        bad_outputs = [
            {"status": None, "summary": "Unavailable", "evidence_ids": []},
            {"status": "unknown_fake_status", "summary": "Weird", "evidence_ids": []},
            {"status": 123, "summary": "Wrong type", "evidence_ids": []},
            {"status": "no_identified_issue", "summary": "", "evidence_ids": []},
            {"status": "no_identified_issue", "summary": "NaN metric", "evidence_ids": [], "metrics": {"gap": float("nan")}},
        ]
        for idx, bad_out in enumerate(bad_outputs):
            with self.subTest(case=idx, bad_out=bad_out):
                def _bad_tb(db, pid, rid, _o=bad_out):
                    tb = orig_build(db, pid, rid)
                    tb["evaluate_emergency_access"] = lambda: dict(_o)
                    return tb

                with patch("backend.agent._build_toolbox", side_effect=_bad_tb):
                    with self._open_db() as db:
                        res = run_investigation(db, PROJECT_ID, "REV-07", "Check emergency access")

                self.assertNotEqual(res["stopping_reason"], "goal_satisfied", f"Invalid output {bad_out} satisfied goal!")
                self.assertEqual(res.get("objective_outcomes", {}).get("emergency"), "failed")

    # =========================================================================
    # P0-5: Genuine 3-Way Stale Draft Reconciliation
    # =========================================================================
    def test_stale_draft_reconciliation_preserves_newer_water_corridor_and_blocks_conflicts(self) -> None:
        pid = self.client.post("/api/v2/projects/custom", json={"name": "Reconcile 3-Way"}).json()["id"]
        g_r01 = make_base_site_geometry(9.0, 6.0)
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R01", "stated_description": "Base", "site_geometry": g_r01}).status_code,
            201,
        )

        # Draft BRANCH modifies ONLY driveway (x=17.0 m)
        g_branch = copy.deepcopy(g_r01)
        g_branch["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "BRANCH", "stated_description": "Shift driveway", "save_as_draft": True, "site_geometry": g_branch}).status_code,
            201,
        )

        # R02 modifies ONLY water_corridor (shifted east to x=40..44)
        g_r02 = copy.deepcopy(g_r01)
        new_water = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0], "area_sqm": 80.0, "diameter_mm": 300}
        g_r02["water_corridor"] = new_water
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R02", "stated_description": "Relocate water main", "site_geometry": g_r02}).status_code,
            201,
        )

        # Preview reconciliation
        prev = self.client.get(f"/api/v2/projects/{pid}/revisions/BRANCH/reconcile-preview")
        self.assertEqual(prev.status_code, 200, prev.text)
        pdata = prev.json()
        self.assertIn("water_corridor", pdata["retained_from_current"])
        self.assertIn("driveway", pdata["applied_from_draft"])
        self.assertEqual(pdata["conflicts"], [])

        # Promote BRANCH with force_reconcile=True & all 4 preview preconditions -> MUST retain R02's newer water_corridor AND BRANCH's driveway!
        prom = self.client.post(
            f"/api/v2/projects/{pid}/revisions/BRANCH/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": pdata["current_revision_id"],
                "expected_active_fingerprint": pdata["current_active_fingerprint"],
                "expected_draft_revision_id": pdata["draft_revision_id"],
                "expected_draft_fingerprint": pdata["draft_fingerprint"],
                "expected_reconciliation_fingerprint": pdata["reconciliation_fingerprint"],
            },
        )
        self.assertEqual(prom.status_code, 200, prom.text)
        ws = self.client.get(f"/api/v2/projects/{pid}").json()
        active_geom = ws["active_revision"]["site_geometry"]
        self.assertEqual(active_geom["water_corridor"]["bbox"], [40.0, -8.0, 44.0, 12.0], "Reconciled promotion lost R02's newer water_corridor!")
        self.assertAlmostEqual(active_geom["driveway"]["center_x_m"], 17.0, places=2)

        # Conflicting edit: draft CONFLICT changes driveway to x=14.0 while current (BRANCH) has x=17.0 and R03 changes driveway to x=20.0
        g_conf_draft = copy.deepcopy(active_geom)
        g_conf_draft["driveway"] = make_base_site_geometry(14.0, 6.0)["driveway"]
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "CONFDRAFT", "stated_description": "Conflicting driveway", "save_as_draft": True, "site_geometry": g_conf_draft}).status_code,
            201,
        )
        g_r03 = copy.deepcopy(active_geom)
        g_r03["driveway"] = make_base_site_geometry(20.0, 6.0)["driveway"]
        self.assertEqual(
            self.client.post(f"/api/v2/projects/{pid}/upload-revision", json={"revision_code": "R03", "stated_description": "R03 driveway", "site_geometry": g_r03}).status_code,
            201,
        )
        # Promoting CONFDRAFT with force_reconcile=True WITHOUT explicit conflict_resolutions MUST return 409!
        c_prom = self.client.post(f"/api/v2/projects/{pid}/revisions/CONFDRAFT/promote", json={"confirmed": True, "force_reconcile": True})
        self.assertEqual(c_prom.status_code, 409, f"Expected 409 for unresolved driveway conflict, got {c_prom.status_code}: {c_prom.text}")

        # Explicit conflict resolution with reviewed preview preconditions succeeds
        c_prev = self.client.post(
            f"/api/v2/projects/{pid}/revisions/CONFDRAFT/reconcile-preview",
            json={"conflict_resolutions": {"driveway": "apply_draft"}, "replace_all_from_draft": False},
        ).json()
        c_prom_ok = self.client.post(
            f"/api/v2/projects/{pid}/revisions/CONFDRAFT/promote",
            json={
                "confirmed": True,
                "force_reconcile": True,
                "expected_active_revision_id": c_prev["current_revision_id"],
                "expected_active_fingerprint": c_prev["current_active_fingerprint"],
                "expected_draft_revision_id": c_prev["draft_revision_id"],
                "expected_draft_fingerprint": c_prev["draft_fingerprint"],
                "expected_reconciliation_fingerprint": c_prev["reconciliation_fingerprint"],
                "conflict_resolutions": {"driveway": "apply_draft"},
            },
        )
        self.assertEqual(c_prom_ok.status_code, 200, c_prom_ok.text)
        self.assertAlmostEqual(self.client.get(f"/api/v2/projects/{pid}").json()["active_revision"]["site_geometry"]["driveway"]["center_x_m"], 14.0, places=2)

    # =========================================================================
    # P0-6: Fixed Gemini Live Smoke Script (Mocked Only)
    # =========================================================================
    def test_gemini_smoke_script_import_help_no_auth_and_mocked_paths(self) -> None:
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "gemini_live_smoke.py"
        # 1. Subprocess without --authorize-live must not crash with ImportError
        proc = subprocess.run([sys.executable, str(script_path)], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Smoke script failed without --authorize-live: {proc.stderr}")
        self.assertIn("--authorize-live", proc.stdout)

        # 2. --help exits 0
        proc_help = subprocess.run([sys.executable, str(script_path), "--help"], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc_help.returncode, 0, proc_help.stderr)

        # 3. Direct import & mocked success/failure paths
        smoke_mod = importlib.import_module("scripts.gemini_live_smoke")

        # Missing credentials -> nonzero
        os.environ["PLOTLINE_AI_PROVIDER"] = "gemini"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        os.environ.pop("PLOTLINE_API_KEY", None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = smoke_mod.main(["--authorize-live"])
        self.assertNotEqual(rc, 0)

        # Disabled model assistance -> nonzero
        os.environ["PLOTLINE_API_KEY"] = "secret-smoke-key-XYZ"
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "0"
        with contextlib.redirect_stdout(io.StringIO()):
            rc_dis = smoke_mod.main(["--authorize-live"])
        self.assertNotEqual(rc_dis, 0)

        # Enabled + mocked success -> exit 0 + secret redacted
        os.environ["PLOTLINE_ENABLE_MODEL_ASSIST"] = "1"
        counter = {"get": 0, "post": 0, "total": 0, "urls": []}
        buf_ok = io.StringIO()
        with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(counter, mode="gemini_ok")):
            with contextlib.redirect_stdout(buf_ok):
                rc_ok = smoke_mod.main(["--authorize-live"])
        self.assertEqual(rc_ok, 0, buf_ok.getvalue())
        self.assertNotIn("secret-smoke-key-XYZ", buf_ok.getvalue())

        # Enabled + mocked HTTP error / bad JSON / invalid schema -> nonzero
        for fail_mode in ("http_error", "timeout", "bad_json", "invalid_schema"):
            with self.subTest(fail_mode=fail_mode):
                c_fail = {"get": 0, "post": 0, "total": 0, "urls": []}
                buf_f = io.StringIO()
                with patch("backend.ai_provider.httpx.Client", side_effect=lambda *a, **kw: _CountingHttpClient(c_fail, mode=fail_mode)):
                    with contextlib.redirect_stdout(buf_f):
                        rc_f = smoke_mod.main(["--authorize-live"])
                self.assertNotEqual(rc_f, 0, f"Expected nonzero exit for {fail_mode}: {buf_f.getvalue()}")
                self.assertNotIn("secret-smoke-key-XYZ", buf_f.getvalue())


if __name__ == "__main__":
    unittest.main()
