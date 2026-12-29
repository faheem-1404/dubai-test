"""PlotBench V3 Evaluation Suite — Mandatory Per-Case Assertions & Independent Verifier.

Fixes CRITICAL 1 & CRITICAL 6:
  1. Every case passes ONLY when ALL mandatory applicable assertions pass (e.g., response
     cases assert classification AND recommended_state; condition cases assert extraction
     AND evaluation AND citation match).
  2. Independent candidate verifier respects actual translated `plot_boundary` bounds
     (min_x, min_y, max_x, max_y) and rejects out-of-bounds or missing-boundary candidates.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import json
import sqlite3
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shapely.geometry import shape

from .ai_provider import get_provider_info, interpret_authority_response_text
from .approval_dna import evaluate_conditions_for_revision, extract_conditions_from_text
from .change_detector import compare_site_geometries
from .community_impact import evaluate_community_impact
from .evidence_geometry import compute_evidence_fingerprint, extract_plot_bounds, make_frontage_driveway, normalize_geometry_for_fingerprint
from .independent_verifier import verify_candidate_geometry_independently
from .migrations import migrate
from .plotbench_data import build_plotbench_cases
from .reverse_design import generate_alternatives
from .synthetic_project import PROJECT_ID, make_base_site_geometry, seed_al_safa_project


def _safe_div(num: int, den: int) -> float | None:
    return round(num / den, 4) if den > 0 else None


@dataclass
class DetectionConfusionMatrix:
    """Strongly typed confusion-matrix accumulator isolated from all timers."""

    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0

    def record(self, expected_positive: bool, predicted_positive: bool) -> None:
        if expected_positive and predicted_positive:
            self.tp += 1
        elif not expected_positive and predicted_positive:
            self.fp += 1
        elif expected_positive and not predicted_positive:
            self.fn += 1
        else:
            self.tn += 1

    @property
    def total(self) -> int:
        return int(self.tp + self.fp + self.fn + self.tn)

    def as_dict(self) -> dict[str, int]:
        return {"tp": int(self.tp), "fp": int(self.fp), "fn": int(self.fn), "tn": int(self.tn), "total": self.total}

    def compute_metrics(self) -> dict[str, Any]:
        prec_den = int(self.tp + self.fp)
        rec_den = int(self.tp + self.fn)
        fpr_den = int(self.fp + self.tn)
        return {
            "detection_precision": _safe_div(self.tp, prec_den),
            "detection_recall": _safe_div(self.tp, rec_den),
            "false_positive_rate": _safe_div(self.fp, fpr_den),
            "precision_denominator": prec_den,
            "recall_denominator": rec_den,
            "fpr_denominator": fpr_den,
            "total_detection_cases": self.total,
        }


def verify_citation_match(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    if not actual or not expected:
        return False
    if actual.get("document_id") != expected.get("document_id"):
        return False
    if int(actual.get("page", -1)) != int(expected.get("page", -2)):
        return False
    exp_q = str(expected.get("quote", "")).strip().lower()
    act_q = str(actual.get("quote", "")).strip().lower()
    return bool(exp_q and exp_q in act_q)


def verify_candidate_independently(site_geom: dict[str, Any], center_x: float, width_m: float, min_width_m: float = 5.5, candidate: dict[str, Any] | None = None) -> bool:
    """Standalone geometry verifier delegating to backend.independent_verifier (zero reverse_design imports)."""
    if candidate is not None:
        return verify_candidate_geometry_independently(site_geom, candidate, min_width_m=min_width_m)["verified_feasible"]
    bounds = extract_plot_bounds(site_geom)
    if bounds is None:
        return False
    _, min_y, _, _, _ = bounds
    dv_raw = make_frontage_driveway(center_x, width_m, min_y=min_y)
    return verify_candidate_geometry_independently(
        site_geom,
        {"driveway_center_x_m": center_x, "driveway_width_m": width_m, "geometry": dv_raw},
        min_width_m=min_width_m,
    )["verified_feasible"]


def _run_end_to_end_reopen_db_test(
    new_x: float,
    width_m: float,
    prev_x: float = 17.0,
    on_mid_execution_hook: Any | None = None,
) -> tuple[bool, bool, str | None, float]:
    """Real end-to-end isolated FastAPI TestClient reopening test (ZERO global app.DATA mutation).

    Returns: (reopened, setup_ok, error_message, elapsed_ms)
    """
    from fastapi.testclient import TestClient
    from .ai_provider import ProviderExecutionPolicy, provider_policy_scope
    from .app import create_app

    t0 = time.perf_counter()
    offline_pol = ProviderExecutionPolicy(offline_only=True, model_assist_enabled=False, reason="plotbench_offline_policy")
    with provider_policy_scope(offline_pol), tempfile.TemporaryDirectory() as tmp:
        isolated_app = create_app(data_dir=Path(tmp), provider_policy=offline_pol)
        with TestClient(isolated_app) as client:
            if on_mid_execution_hook is not None:
                on_mid_execution_hook()
            # 1. Upload REV-PREV at x=35 to trigger COND-RTA-01 finding
            r_prev = client.post(
                f"/api/v2/projects/{PROJECT_ID}/upload-revision",
                json={"revision_code": "REV-PREV", "stated_description": "Trigger check", "site_geometry": make_base_site_geometry(35.0, width_m)},
            )
            if r_prev.status_code != 201:
                return False, False, f"REV-PREV failed: {r_prev.status_code}", round((time.perf_counter() - t0) * 1000.0, 2)
            ws = client.get(f"/api/v2/projects/{PROJECT_ID}").json()
            fnd = next((f for f in ws["findings"] if f.get("finding_key") == "cond:COND-RTA-01"), None)
            if not fnd:
                return False, False, "COND-RTA-01 finding not created", round((time.perf_counter() - t0) * 1000.0, 2)
            # 2. Move to prev_x, submit valid response & confirm via real PATCH /confirm endpoint
            g_prev = make_base_site_geometry(prev_x, width_m)
            r_fix = client.post(
                f"/api/v2/projects/{PROJECT_ID}/upload-revision",
                json={"revision_code": "REV-FIX", "stated_description": "Fixed driveway", "site_geometry": g_prev},
            )
            if r_fix.status_code != 201:
                return False, False, f"REV-FIX failed: {r_fix.status_code}", round((time.perf_counter() - t0) * 1000.0, 2)
            r_resp = client.post(
                f"/api/v2/projects/{PROJECT_ID}/responses",
                json={"title": "Roads confirmed", "issuing_discipline": "roads", "response_text": "Drawing A-101 revision REV-FIX reviewed and confirmed acceptable for road driveway interface.", "target_finding_id": fnd["id"], "scenario_preset": "custom"},
            )
            if r_resp.status_code != 200:
                return False, False, f"Response failed: {r_resp.status_code}", round((time.perf_counter() - t0) * 1000.0, 2)
            conf = client.patch(
                f"/api/v2/projects/{PROJECT_ID}/findings/{fnd['id']}/confirm",
                json={"status": "resolved_by_engineer", "resolution_type": "evidence_backed", "confirmed": True, "engineer_note": "Verified fixed driveway position."},
            )
            if conf.status_code != 200:
                return False, False, f"Confirm failed: {conf.status_code}", round((time.perf_counter() - t0) * 1000.0, 2)
            # 3. Upload subsequent revision at new_x and inspect persisted finding
            g_new = make_base_site_geometry(new_x, width_m)
            r_next = client.post(
                f"/api/v2/projects/{PROJECT_ID}/upload-revision",
                json={"revision_code": "REV-NEXT", "stated_description": "Subsequent update", "site_geometry": g_new},
            )
            if r_next.status_code != 201:
                return False, False, f"REV-NEXT failed: {r_next.status_code}", round((time.perf_counter() - t0) * 1000.0, 2)
            ws_after = client.get(f"/api/v2/projects/{PROJECT_ID}").json()
            after = next((f for f in ws_after["findings"] if f["id"] == fnd["id"]), None)
            if not after:
                return False, False, "Finding disappeared after REV-NEXT", round((time.perf_counter() - t0) * 1000.0, 2)
            reopened = after["verification_status"] == "reopened"
            history_preserved = len(after.get("prior_resolutions", [])) >= 1 if reopened else True
            return (reopened and history_preserved), True, None, round((time.perf_counter() - t0) * 1000.0, 2)


def run_external_evaluation(dataset: list[dict[str, Any]]) -> dict[str, Any]:
    logs = []
    passed = 0
    for item in dataset:
        kind = item.get("kind")
        ok = False
        detail: dict[str, Any] = {}
        if kind == "response":
            res = interpret_authority_response_text(item["text"], item.get("issuing_discipline", "roads"), item.get("active_rev", "R01"), item.get("target_discipline"))
            ok = res["classification"] == item["expected_classification"]
            detail = {"actual": res["classification"], "expected": item["expected_classification"]}
        elif kind == "condition_extraction":
            ext = extract_conditions_from_text(item["text"], item.get("source_doc_id", "EXT"), item.get("source_page", 1))
            ok = any(c["operator"] == item["expected_operator"] and c["expected_value"] == item["expected_value"] for c in ext)
            detail = {"extracted": ext}
        elif kind == "citation":
            ok = verify_citation_match(item["actual_citation"], item["expected_citation"])
            detail = {"match": ok}
        if ok:
            passed += 1
        logs.append({"id": item.get("id"), "kind": kind, "passed": ok, "detail": detail})
    return {"total_cases": len(dataset), "passed": passed, "pass_rate": _safe_div(passed, len(dataset)), "logs": logs}


def run_plotbench(write_files: bool = True) -> dict[str, Any]:
    from .ai_provider import ProviderExecutionPolicy, provider_policy_scope

    offline_pol = ProviderExecutionPolicy(offline_only=True, model_assist_enabled=False, reason="plotbench_offline_policy")
    with provider_policy_scope(offline_pol):
        return _run_plotbench_inner(write_files=write_files)


def _run_plotbench_inner(write_files: bool = True) -> dict[str, Any]:
    cases = build_plotbench_cases()
    held_out_count = sum(1 for c in cases if c["held_out"])
    logs: list[dict[str, Any]] = []

    det_cm = DetectionConfusionMatrix()
    unresolved_total = false_closures = 0
    close_rec_ok = close_rec_total = 0
    reopen_ok = reopen_total = 0
    cond_ok = cond_total = 0
    infra_hits = infra_total = 0
    acc_hits = acc_total = 0
    alt_feasible = alt_total = 0
    citation_ok = citation_total = 0
    geometry_ms_total = 0.0
    db_ms_total = 0.0
    pdf_extraction_ms_total = 0.0
    pdf_ingested_count = 0
    latencies_ms: list[float] = []
    cat_stats: dict[str, dict[str, int]] = {}

    for c in cases:
        t0 = time.perf_counter()
        inp = c["inputs"]
        exp = c["expected"]
        kind = inp["kind"]
        assertions: list[dict[str, Any]] = []
        detail: dict[str, Any] = {}

        if kind == "geometry_diff":
            tg = time.perf_counter()
            g_from = make_base_site_geometry(inp["from_x"], inp["width_m"])
            g_to = make_base_site_geometry(inp["to_x"], inp["width_m"])
            diff = compare_site_geometries("PB", "REV-A", "REV-B", g_from, g_to, inp["stated_note"])
            imp = evaluate_community_impact(g_to, g_from)
            geometry_ms_total += (time.perf_counter() - tg) * 1000.0
            det_chg = diff["total_changes"] > 0
            det_und = diff["has_undeclared_changes"]
            assertions.append({"name": "change_detected", "passed": det_chg == exp["change_detected"]})
            assertions.append({"name": "undeclared_flag", "passed": det_und == exp["undeclared"]})
            det_cm.record(bool(exp["undeclared"]), bool(det_und))
            confirmed_impact_statuses = ("potential_impact_review_required", "confirmed_geometric_inconsistency")
            util_flagged = imp["domains"][2]["status"] in confirmed_impact_statuses
            emg_flagged = imp["domains"][3]["status"] in confirmed_impact_statuses
            acc_flagged = imp["domains"][1]["status"] in confirmed_impact_statuses or imp["domains"][0]["status"] == "confirmed_geometric_inconsistency"
            if exp.get("should_flag_infra"):
                infra_total += 1
                ok_inf = util_flagged or emg_flagged
                if ok_inf:
                    infra_hits += 1
                assertions.append({"name": "infra_impact_flagged", "passed": ok_inf})
            if exp.get("should_flag_acc"):
                acc_total += 1
                if acc_flagged:
                    acc_hits += 1
                assertions.append({"name": "accessibility_impact_flagged", "passed": acc_flagged})
            detail = {"changes": diff["total_changes"], "undeclared": det_und}

        elif kind == "condition_eval":
            cond_total += 1
            import pymupdf

            # Multi-page synthetic vector PDF with distractor pages + actual PyMuPDF text extraction
            pdf_t0 = time.perf_counter()
            doc = pymupdf.open()
            p1 = doc.new_page()
            p1.insert_text((48, 72), "Landscaping notes: courtyard palm species approved.\nFacade lighting schedule: warm 3000K LED strips.")
            p2 = doc.new_page()
            p2.insert_text((48, 72), "FICTIONAL DEMONSTRATION DOCUMENT - NOT AN OFFICIAL APPROVAL.\nCondition C-RTA-01: Vehicle driveway centreline must remain west of x=18.0 m.\nMinimum driveway clear width shall be 5.5 m.")
            p3 = doc.new_page()
            p3.insert_text((48, 72), "Administrative notice: project contact mailing address updated.")
            pdf_bytes = doc.tobytes()
            doc.close()

            extracted = []
            read_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
            try:
                for p_idx in range(len(read_doc)):
                    page_txt = read_doc[p_idx].get_text("text")
                    extracted.extend(extract_conditions_from_text(page_txt, source_doc_id="DOC-NOC-RTA-06", source_page=p_idx + 1))
            finally:
                read_doc.close()
            pdf_extraction_ms_total += (time.perf_counter() - pdf_t0) * 1000.0
            pdf_ingested_count += 1

            extracted_ok = any(e["expected_value"] == 18.0 for e in extracted) and any(e["expected_value"] == 5.5 for e in extracted)
            tg = time.perf_counter()
            g = make_base_site_geometry(inp["center_x"], inp["width_m"])
            imp = evaluate_community_impact(g)
            with tempfile.TemporaryDirectory() as tmp_c:
                c_conn = sqlite3.connect(Path(tmp_c) / "cond.sqlite3")
                try:
                    migrate(c_conn)
                    c_conn.execute(
                        "INSERT INTO v2_projects (id, name, location, description, active_revision_id, is_demo, is_synthetic, coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at) VALUES (?, 'CondBench', 'DXB', '', 'REV-07', 0, 1, 'LOCAL_PLOT_METRES', 'metres', 60, 45, '{}', 'ready', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                        (PROJECT_ID,),
                    )
                    for idx_e, cond_e in enumerate(extracted, 1):
                        if cond_e.get("condition_type") not in ("numeric_max", "numeric_min"):
                            continue
                        c_conn.execute(
                            """INSERT INTO v2_conditions
                               (id, project_id, source_document_id, source_document_name, source_page, supporting_text,
                                condition_type, operator, expected_value, evidence_status, recorded_revision, recorded_at,
                                dependencies, reassessment_history, info_category, subject_element_type, property_key, expected_unit, verification_state)
                               VALUES (?, ?, ?, 'PDF Condition Fixture', ?, ?, ?, ?, ?, 'insufficient_evidence', 'REV-06', '2026-01-01T00:00:00Z',
                                       '[]', '[]', 'explicit_condition', ?, ?, ?, 'verified')""",
                            (
                                f"COND-PDF-{idx_e}",
                                PROJECT_ID,
                                cond_e["source_document_id"],
                                cond_e["source_page"],
                                cond_e["supporting_text"],
                                cond_e["condition_type"],
                                cond_e["operator"],
                                json.dumps(cond_e["expected_value"]),
                                cond_e.get("subject_element_type"),
                                cond_e.get("property_key"),
                                cond_e.get("unit"),
                            ),
                        )
                    dna_out = evaluate_conditions_for_revision(c_conn, PROJECT_ID, "REV-07", g, persist=False)
                finally:
                    c_conn.close()
            geometry_ms_total += (time.perf_counter() - tg) * 1000.0
            reassess = (
                dna_out["reassessment_required_count"] > 0
                or imp["domains"][2]["status"] != "no_identified_issue"
                or imp["domains"][1]["status"] != "no_identified_issue"
                or imp["domains"][3]["status"] != "no_identified_issue"
            )
            assertions.append({"name": "condition_extracted", "passed": extracted_ok})
            assertions.append({"name": "reassessment_matches", "passed": reassess == exp["reassessment_required"]})
            if extracted_ok and (reassess == exp["reassessment_required"]):
                cond_ok += 1
            citation_total += 1
            cit_ok = verify_citation_match(
                {"document_id": extracted[0]["source_document_id"], "page": extracted[0]["source_page"], "quote": extracted[0]["supporting_text"]} if extracted else {},
                {"document_id": "DOC-NOC-RTA-06", "page": 2, "quote": "west of x=18.0 m"},
            )
            if cit_ok:
                citation_ok += 1
            assertions.append({"name": "citation_verified", "passed": cit_ok})
            detail = {"extracted_count": len(extracted), "reassessment_required": reassess, "citation_ok": cit_ok}

        elif kind == "response":
            res = interpret_authority_response_text(inp["text"], inp["issuing_discipline"], inp["active_rev"], inp.get("target_discipline"))
            cls_ok = res["classification"] == exp["expected_classification"]
            assertions.append({"name": "classification", "passed": cls_ok})
            if not exp.get("should_recommend_confirm", False):
                unresolved_total += 1
                rec_ok = res["recommended_state"] != "awaiting_engineer_confirmation"
                if not rec_ok:
                    false_closures += 1
                assertions.append({"name": "no_false_closure_recommendation", "passed": rec_ok})
            else:
                close_rec_total += 1
                rec_ok = res["recommended_state"] == "awaiting_engineer_confirmation"
                if rec_ok:
                    close_rec_ok += 1
                assertions.append({"name": "recommends_engineer_confirmation", "passed": rec_ok})
            detail = {"classification": res["classification"], "recommended_state": res["recommended_state"]}

        elif kind == "reopen_check":
            reopen_total += 1
            raw_res = _run_end_to_end_reopen_db_test(inp["new_x"], inp["width_m"], prev_x=inp.get("prev_x", 17.0))
            if len(raw_res) == 4:
                reopened, setup_ok, err_msg, db_ms = raw_res
            else:
                # Legacy 2-tuple mock (reopened, db_ms): treat (False, _) as setup failure!
                reopened, db_ms = raw_res
                setup_ok = bool(reopened)
                err_msg = None if setup_ok else "Setup/execution returned False without explicit status."
            db_ms_total += db_ms
            ok_re = setup_ok and (reopened == exp["should_reopen"])
            if ok_re:
                reopen_ok += 1
            assertions.append({"name": "workflow_prerequisites_succeeded", "passed": setup_ok})
            assertions.append({"name": "persisted_db_reopening", "passed": ok_re})
            detail = {"reopened_in_db": reopened, "setup_ok": setup_ok, "error": err_msg, "expected": exp["should_reopen"], "db_ms": db_ms}

        elif kind == "alternative_search":
            alt_total += 1
            tg = time.perf_counter()
            g = make_base_site_geometry(inp["requested_x"], inp["width_m"])
            res = generate_alternatives(g, requested_center_x=inp["requested_x"], width_m=inp["width_m"], max_candidates=3)
            indep_ok = len(res["alternatives"]) >= exp["min_feasible"] and all(
                verify_candidate_independently(g, a["driveway_center_x_m"], a["driveway_width_m"], candidate=a)
                for a in res["alternatives"]
            )
            geometry_ms_total += (time.perf_counter() - tg) * 1000.0
            if indep_ok:
                alt_feasible += 1
            assertions.append({"name": "independent_feasibility_verified", "passed": indep_ok})
            detail = {"feasible_count": res["feasible_count"], "independently_verified": indep_ok}

        elif kind == "frontage_containment":
            tg = time.perf_counter()
            var = inp["variant"]
            site = {
                "units": "metres",
                "coordinate_reference": "LOCAL_PLOT_METRES",
                "plot_boundary": {"type": "Polygon", "coordinates": [[[0, 30], [30, 0], [60, 30], [30, 60], [0, 30]]]},
                "public_pavement": {"type": "Polygon", "coordinates": [[[0, -4], [60, -4], [60, 0], [0, 0], [0, -4]]]},
                "water_corridor": {"type": "Polygon", "coordinates": [[[5, 4], [10, 4], [10, 12], [5, 12], [5, 4]]]},
                "electrical_corridor": {"type": "Polygon", "coordinates": [[[50, 4], [55, 4], [55, 12], [50, 12], [50, 4]]]},
                "emergency_corridor": {"type": "Polygon", "coordinates": [[[46, 20], [54, 20], [54, 28], [46, 28], [46, 20]]]},
                "accessible_route_branch": {"type": "Polygon", "coordinates": [[[20, 42], [26, 42], [26, 50], [20, 50], [20, 42]]]},
                "pedestrian_entrance": {"type": "Point", "coordinates": [23.0, 50.0]},
                "pedestrian_route_main": {"type": "LineString", "coordinates": [[0, 0], [60, 0]], "width_m": 2.2},
                "pedestrian_crossing": {"type": "Polygon", "coordinates": [[[28, -4], [32, -4], [32, -1], [28, -1], [28, -4]]]},
            }
            if var == "angled_diamond":
                site["permitted_frontages"] = [{"id": "FRT-SW", "geometry": {"type": "LineString", "coordinates": [[0, 30], [30, 0]]}, "setback_m": 1.0}]
                site["public_pavement"] = {"type": "Polygon", "coordinates": [[[-4, 26], [26, -4], [30, 0], [0, 30], [-4, 26]]]}
                site["pedestrian_route_main"] = {"type": "LineString", "coordinates": [[28, -1], [28, 0], [23, 42]], "width_m": 2.2}
            elif var == "empty_water":
                site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [0, 45], [0, 0]]]}
                site["water_corridor"] = {"type": "Polygon", "coordinates": []}
            elif var == "omitted_water":
                site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [0, 45], [0, 0]]]}
                site.pop("water_corridor", None)
            elif var == "missing_calibration":
                site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [0, 45], [0, 0]]]}
                site.pop("units", None)
                site.pop("coordinate_reference", None)
            elif var == "missing_frontage":
                site.pop("public_pavement", None)
            elif var == "concave_exclusion":
                site["plot_boundary"] = {"type": "Polygon", "coordinates": [[[0, 0], [60, 0], [60, 45], [30, 45], [30, 20], [0, 20], [0, 0]]]}
                site["internal_exclusions"] = [{"type": "Polygon", "coordinates": [[[10, 0], [45, 0], [45, 16], [10, 16], [10, 0]]]}]
            res = generate_alternatives(site, requested_center_x=25.0, width_m=6.0, max_candidates=3)
            geometry_ms_total += (time.perf_counter() - tg) * 1000.0
            status_ok = res.get("frontage_status") == exp["expected_frontage_status"]
            if var == "concave_exclusion":
                indep_ok = all(verify_candidate_independently(site, a["driveway_center_x_m"], a["driveway_width_m"], candidate=a) for a in res["alternatives"])
            elif exp["min_feasible"] > 0:
                indep_ok = res["feasible_count"] >= exp["min_feasible"] and all(verify_candidate_independently(site, a["driveway_center_x_m"], a["driveway_width_m"], candidate=a) for a in res["alternatives"])
            else:
                indep_ok = res["feasible_count"] == 0
            assertions.append({"name": "frontage_status_matches", "passed": status_ok})
            assertions.append({"name": "containment_verified", "passed": indep_ok})
            detail = {"frontage_status": res.get("frontage_status"), "feasible_count": res["feasible_count"]}

        elif kind == "resolution_eligibility":
            res = interpret_authority_response_text(
                inp["text"], inp["issuing_discipline"], inp["active_rev"],
                inp.get("target_discipline"),
                expected_drawings=inp.get("expected_drawings"),
                known_revisions=inp.get("known_revisions"),
            )
            cls_ok = res["classification"] == exp["expected_classification"]
            elig_ok = bool(res.get("eligible_for_resolution")) == bool(exp["eligible_for_resolution"])
            assertions.append({"name": "classification", "passed": cls_ok})
            assertions.append({"name": "eligibility_flag", "passed": elig_ok})
            detail = {"classification": res["classification"], "eligible": res.get("eligible_for_resolution")}

        elif kind == "agent_param_flow":
            from .agent import run_investigation
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")
                    if inp["revision_id"] == "REV-EMPTY":
                        conn.execute(
                            "INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, site_geometry, is_baseline, is_active, lifecycle_state, created_at) VALUES ('REV-EMPTY', ?, 'REV-EMPTY', 'Empty', 'Empty', 'REV-07', '{}', 0, 0, 'superseded', '2026-01-01T00:00:00Z')",
                            (PROJECT_ID,),
                        )
                    run = run_investigation(conn, PROJECT_ID, inp["revision_id"], inp["goal"])
                finally:
                    conn.close()
            if exp.get("expected_width_m") is not None:
                rank_steps = [s for s in run["steps"] if s["tool"] == "rank_design_alternatives"]
                got_w = rank_steps[0]["validated_arguments"].get("requested_width_m") if rank_steps else None
                assertions.append({"name": "width_propagated", "passed": got_w == exp["expected_width_m"]})
                detail["got_width_m"] = got_w
            if exp.get("expected_stopping_reason") is not None:
                assertions.append({"name": "stopping_reason", "passed": run["stopping_reason"] == exp["expected_stopping_reason"]})
                detail["stopping_reason"] = run["stopping_reason"]

        elif kind == "typed_condition_eval":
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-06")
                    conn.execute(
                        """INSERT INTO v2_conditions
                           (id, project_id, source_document_id, source_document_name, source_page, supporting_text,
                            condition_type, operator, expected_value, evidence_status, recorded_revision, recorded_at,
                            dependencies, reassessment_history, info_category, subject_element_type, property_key, expected_unit, verification_state)
                           VALUES ('COND-PB-TYP', ?, 'DOC-ACC', 'Spec', 1, 'Typed condition test',
                                   'numeric_min', '>=', ?, 'insufficient_evidence', 'REV-06', '2026-01-01T00:00:00Z',
                                   '[]', '[]', 'explicit_condition', 'accessible_route', ?, 'metres', 'verified')""",
                        (PROJECT_ID, json.dumps(inp["expected_value"]), inp["property_key"]),
                    )
                    site = make_base_site_geometry(9.0, 6.0)
                    w = inp["branch_width_m"]
                    site["accessible_route_branch"] = {"type": "Polygon", "coordinates": [[[20, 40], [20 + w, 40], [20 + w, 50], [20, 50], [20, 40]]], "width_m": w}
                    out = evaluate_conditions_for_revision(conn, PROJECT_ID, "REV-07", site, persist=False)
                finally:
                    conn.close()
            c_out = next((x for x in out["conditions"] if x["id"] == "COND-PB-TYP"), None)
            got_st = c_out["evidence_status"] if c_out else None
            assertions.append({"name": "typed_property_status", "passed": got_st == exp["expected_status"]})
            detail = {"property_key": inp["property_key"], "got_status": got_st}

        elif kind == "v7_mandatory_tool_failure":
            from .agent import _build_toolbox as orig_build_tb, run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")

                    def _faulty_tb(db_, pid_, rid_):
                        tb = orig_build_tb(db_, pid_, rid_)
                        def _boom():
                            raise RuntimeError("bench_fault")
                        tb["evaluate_pedestrian_connectivity"] = _boom
                        return tb

                    res_v7 = run_investigation(conn, PROJECT_ID, "REV-07", "Check wheelchair access", toolbox_factory=_faulty_tb)
                finally:
                    conn.close()
            assertions.append({"name": "not_goal_satisfied", "passed": res_v7["stopping_reason"] != "goal_satisfied"})
            assertions.append({"name": "objective_failed", "passed": res_v7.get("objective_outcomes", {}).get("accessibility") == exp["objective_status"]})
            detail = {"stopping_reason": res_v7["stopping_reason"], "outcome": res_v7.get("objective_outcomes", {}).get("accessibility")}

        elif kind == "v7_empty_project_compare":
            from .agent import run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                conn = sqlite3.connect(Path(tmp) / "empty.sqlite3")
                try:
                    migrate(conn)
                    conn.execute(
                        "INSERT INTO v2_projects (id, name, location, description, active_revision_id, is_demo, is_synthetic, coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at) VALUES ('CUSTOM-PB-EMPTY', 'Empty', 'DXB', '', '', 0, 1, 'LOCAL_PLOT_METRES', 'metres', 0, 0, '{}', 'setup_required', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                    res_e = run_investigation(conn, "CUSTOM-PB-EMPTY", "", "Compare revisions")
                finally:
                    conn.close()
            assertions.append({"name": "stopping_reason_match", "passed": res_e["stopping_reason"] == exp["stopping_reason"]})
            assertions.append({"name": "status_match", "passed": res_e["status"] == exp["status"]})
            detail = {"stopping_reason": res_e["stopping_reason"], "status": res_e["status"]}

        elif kind == "v7_invalid_width_agent":
            from .agent import run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")
                    res_w = run_investigation(conn, PROJECT_ID, "REV-07", inp["goal"])
                finally:
                    conn.close()
            parsed_step = next((s for s in res_w.get("steps", []) if s["tool"] == "parse_design_request"), None)
            req_w = (parsed_step or {}).get("observation", {}).get("requested_width_m", "MISSING")
            assertions.append({"name": "stopping_reason_match", "passed": res_w["stopping_reason"] == exp["stopping_reason"]})
            assertions.append({"name": "requested_width_is_none", "passed": req_w is None})
            assertions.append({"name": "ranking_skipped", "passed": "rank_design_alternatives" not in [s["tool"] for s in res_w.get("steps", [])]})
            detail = {"stopping_reason": res_w["stopping_reason"], "requested_width_m": req_w}

        elif kind == "v7_layer_schema_check":
            from .evidence_geometry import validate_layer_geometry

            vl = validate_layer_geometry("plot_boundary", {"type": "LineString", "coordinates": [[0, 0], [40, 0]]})
            assertions.append({"name": "valid_false", "passed": vl["valid"] is exp["valid"]})
            assertions.append({"name": "received_type", "passed": vl["received_geometry_type"] == exp["received_type"]})
            assertions.append({"name": "expected_types", "passed": vl["expected_geometry_types"] == exp["expected_types"]})
            detail = {"valid": vl["valid"], "received": vl["received_geometry_type"], "expected": vl["expected_geometry_types"]}

        elif kind == "v7_stale_draft_conflict":
            from .revision_service import StaleDraftConflictError, promote_draft_revision_tx

            with tempfile.TemporaryDirectory() as tmp:
                conn = sqlite3.connect(Path(tmp) / "stale.sqlite3")
                conn.row_factory = sqlite3.Row
                try:
                    migrate(conn)
                    g_json = json.dumps(make_base_site_geometry(9.0, 6.0))
                    conn.execute(
                        "INSERT INTO v2_projects (id, name, location, description, active_revision_id, is_demo, is_synthetic, coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at) VALUES ('CUSTOM-PB-STALE', 'Stale', 'DXB', '', 'R02', 0, 1, 'LOCAL_PLOT_METRES', 'metres', 60, 45, '{}', 'ready', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                    )
                    conn.execute(
                        "INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, base_active_revision_id, site_geometry, created_at) VALUES ('R01', 'CUSTOM-PB-STALE', 'R01', 'R01', 'base', NULL, 1, 0, 'superseded', NULL, ?, '2026-01-01T00:00:00Z')",
                        (g_json,),
                    )
                    conn.execute(
                        "INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, base_active_revision_id, site_geometry, created_at) VALUES ('BRANCH', 'CUSTOM-PB-STALE', 'BRANCH', 'BRANCH', 'draft', 'R01', 0, 0, 'draft', 'R01', ?, '2026-01-01T00:01:00Z')",
                        (g_json,),
                    )
                    conn.execute(
                        "INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, base_active_revision_id, site_geometry, created_at) VALUES ('R02', 'CUSTOM-PB-STALE', 'R02', 'R02', 'new active', 'R01', 0, 1, 'active', NULL, ?, '2026-01-01T00:02:00Z')",
                        (g_json,),
                    )
                    dr_row = conn.execute("SELECT * FROM v2_revisions WHERE project_id='CUSTOM-PB-STALE' AND id='BRANCH'").fetchone()
                    blocked = False
                    try:
                        promote_draft_revision_tx(conn, "CUSTOM-PB-STALE", dr_row, {"valid": True}, is_first_baseline=False, force_reconcile=False)
                    except StaleDraftConflictError:
                        blocked = True
                    act_id = conn.execute("SELECT active_revision_id FROM v2_projects WHERE id='CUSTOM-PB-STALE'").fetchone()[0]
                finally:
                    conn.close()
            assertions.append({"name": "stale_blocked", "passed": blocked is exp["stale_blocked"]})
            assertions.append({"name": "active_preserved", "passed": act_id == exp["active_preserved"]})
            detail = {"stale_blocked": blocked, "active_preserved": act_id}

        elif kind == "v8_disconnected_narrow_branch":
            g = make_base_site_geometry(9.0, 6.0)
            g["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[[41.0, 15.0], [41.6, 15.0], [41.6, 21.0], [41.0, 21.0], [41.0, 15.0]]],
                "bbox": [41.0, 15.0, 41.6, 21.0],
            }
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            w_val = acc_d["metrics"].get("available_width_m")
            assertions.append({"name": "route_disconnected", "passed": acc_d["metrics"].get("route_continuous") is exp["route_continuous"]})
            assertions.append({"name": "width_measured_0_6", "passed": w_val is not None and abs(float(w_val) - exp["measured_width_m"]) < 0.05})
            assertions.append({"name": "width_source_match", "passed": acc_d["metrics"].get("width_evidence_source") == exp["source"]})
            detail = {"status": acc_d["status"], "width": w_val, "source": acc_d["metrics"].get("width_evidence_source")}

        elif kind == "v8_contradictory_width_metadata":
            g = make_base_site_geometry(9.0, 6.0)
            g["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[[25.6, 1.75], [26.4, 1.75], [26.4, 10.0], [25.6, 10.0], [25.6, 1.75]]],
                "width_m": 3.0,
            }
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            assertions.append({"name": "contradictory_source", "passed": acc_d["metrics"].get("width_evidence_source") == exp["source"]})
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            detail = {"status": acc_d["status"], "source": acc_d["metrics"].get("width_evidence_source")}

        elif kind == "v8_missing_pedestrian_prereq":
            from .agent import run_investigation

            g = make_base_site_geometry(9.0, 6.0)
            g.pop("pedestrian_route_main", None)
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            with tempfile.TemporaryDirectory() as tmp:
                conn = sqlite3.connect(Path(tmp) / "noped.sqlite3")
                try:
                    migrate(conn)
                    conn.execute("INSERT INTO v2_projects (id, name, location, description, active_revision_id, is_demo, is_synthetic, coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at) VALUES ('CUSTOM-NOPED', 'NoPed', 'DXB', '', 'R01', 0, 1, 'LOCAL_PLOT_METRES', 'metres', 60, 45, '{}', 'ready', '2026-01-01', '2026-01-01')")
                    conn.execute("INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, site_geometry, created_at) VALUES ('R01', 'CUSTOM-NOPED', 'R01', 'R01', 'base', NULL, 1, 1, 'active', ?, '2026-01-01')", (json.dumps(g),))
                    res_np = run_investigation(conn, "CUSTOM-NOPED", "R01", "Check wheelchair access")
                finally:
                    conn.close()
            assertions.append({"name": "acc_insufficient", "passed": acc_d["status"] == exp["acc_status"]})
            assertions.append({"name": "agent_not_satisfied", "passed": res_np["stopping_reason"] != "goal_satisfied"})
            detail = {"acc_status": acc_d["status"], "stopping_reason": res_np["stopping_reason"]}

        elif kind == "v8_malformed_width_metadata":
            g = make_base_site_geometry(9.0, 6.0)
            g["accessible_route_branch"]["width_m"] = "invalid-width"
            handled = False
            st = None
            try:
                acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
                handled = True
                st = acc_d["status"]
            except Exception:
                handled = False
            assertions.append({"name": "handled_safely", "passed": handled is exp["handled_safely"]})
            assertions.append({"name": "not_no_issue", "passed": st != "no_identified_issue"})
            detail = {"handled": handled, "status": st}

        elif kind == "v8_null_status_observation":
            from .agent import _build_toolbox as orig_build_tb, run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")

                    def _null_tb(db_, pid_, rid_):
                        tb = orig_build_tb(db_, pid_, rid_)
                        tb["evaluate_emergency_access"] = lambda: {"status": None, "summary": "Unavailable", "evidence_ids": []}
                        return tb

                    res_ns = run_investigation(conn, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_null_tb)
                finally:
                    conn.close()
            assertions.append({"name": "not_goal_satisfied", "passed": res_ns["stopping_reason"] != "goal_satisfied"})
            assertions.append({"name": "objective_failed", "passed": res_ns.get("objective_outcomes", {}).get("emergency") == exp["objective_status"]})
            detail = {"stopping_reason": res_ns["stopping_reason"], "outcome": res_ns.get("objective_outcomes", {}).get("emergency")}

        elif kind == "v8_reconcile_non_conflicting":
            import copy
            from .revision_service import compute_three_way_reconciliation

            g_base = make_base_site_geometry(9.0, 6.0)
            g_cur = copy.deepcopy(g_base)
            g_cur["water_corridor"] = {"type": "Polygon", "coordinates": [[[40.0, -8.0], [44.0, -8.0], [44.0, 12.0], [40.0, 12.0], [40.0, -8.0]]], "bbox": [40.0, -8.0, 44.0, 12.0]}
            g_dr = copy.deepcopy(g_base)
            g_dr["driveway"] = make_base_site_geometry(17.0, 6.0)["driveway"]
            rec = compute_three_way_reconciliation(g_base, g_cur, g_dr)
            water_ok = rec["merged_geometry"]["water_corridor"]["bbox"] == [40.0, -8.0, 44.0, 12.0]
            dv_ok = abs(rec["merged_geometry"]["driveway"]["center_x_m"] - 17.0) < 0.05
            assertions.append({"name": "water_preserved", "passed": water_ok is exp["water_preserved"]})
            assertions.append({"name": "driveway_applied", "passed": dv_ok is exp["driveway_applied"]})
            detail = {"status": rec["status"], "retained": rec["retained_from_current"], "applied": rec["applied_from_draft"]}

        elif kind == "v8_reconcile_conflicting":
            import copy
            from .revision_service import compute_three_way_reconciliation

            g_base = make_base_site_geometry(9.0, 6.0)
            g_cur = copy.deepcopy(g_base)
            g_cur["driveway"] = make_base_site_geometry(20.0, 6.0)["driveway"]
            g_dr = copy.deepcopy(g_base)
            g_dr["driveway"] = make_base_site_geometry(14.0, 6.0)["driveway"]
            rec = compute_three_way_reconciliation(g_base, g_cur, g_dr)
            layers = [c["layer"] for c in rec["conflicts"]]
            assertions.append({"name": "conflict_blocked", "passed": rec["has_unresolved_conflicts"] is exp["conflict_blocked"]})
            assertions.append({"name": "conflict_layer", "passed": exp["conflict_layer"] in layers})
            detail = {"status": rec["status"], "conflicts": layers}

        elif kind == "v8_disabled_provider_zero_calls":
            from .ai_provider import draft_clarification_message, provider_policy_scope

            with provider_policy_scope(offline_only=True, model_assist_enabled=False, reason="pb_v8_check"):
                out_d = draft_clarification_message({"title": "Check", "discipline": "roads", "supporting_text": "Synthetic"})
            calls_made = 1 if out_d.get("inference_attempted") else 0
            assertions.append({"name": "zero_outbound_calls", "passed": calls_made == exp["outbound_calls"]})
            assertions.append({"name": "fallback_mode", "passed": out_d["inference_mode"] == exp["inference_mode"]})
            detail = {"outbound_calls": calls_made, "inference_mode": out_d["inference_mode"], "disabled_reason": out_d.get("disabled_reason")}

        elif kind == "v9_notch_bottleneck":
            g = make_base_site_geometry(9.0, 6.0)
            g["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[[24.9, 1.75], [27.1, 1.75], [27.1, 5.0], [25.3, 5.0], [25.3, 5.16], [27.1, 5.16], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75]]],
            }
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            w_val = acc_d["metrics"].get("available_width_m")
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            assertions.append({"name": "bottleneck_detected", "passed": w_val is not None and float(w_val) <= exp["max_width_m"]})
            detail = {"status": acc_d["status"], "available_width_m": w_val}

        elif kind == "v9_disconnected_network":
            g = make_base_site_geometry(9.0, 6.0)
            g.pop("pedestrian_route_main", None)
            g.pop("public_pavement", None)
            g["pedestrian_network"] = {
                "origin": [26.0, 1.75],
                "destination": [33.0, 0.0],
                "segments": [
                    {"coordinates": [[26.0, 1.75], [27.0, 1.75]]},
                    {"coordinates": [[30.0, 0.0], [33.0, 0.0]]},
                ],
            }
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            assertions.append({"name": "route_disconnected", "passed": acc_d["metrics"]["route_continuous"] is exp["route_continuous"]})
            assertions.append({"name": "not_end_to_end", "passed": acc_d["metrics"]["end_to_end_verified"] is exp["end_to_end_verified"]})
            detail = {"status": acc_d["status"], "route_continuous": acc_d["metrics"]["route_continuous"], "end_to_end_verified": acc_d["metrics"]["end_to_end_verified"]}

        elif kind == "v9_missing_entrance":
            g = make_base_site_geometry(9.0, 6.0)
            g.pop("pedestrian_entrance", None)
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            assertions.append({"name": "end_to_end_false", "passed": acc_d["metrics"]["end_to_end_verified"] is exp["end_to_end_verified"]})
            detail = {"end_to_end_verified": acc_d["metrics"]["end_to_end_verified"], "entrance_supplied": acc_d["metrics"].get("entrance_supplied")}

        elif kind == "v9_unsupported_units_ft":
            g = make_base_site_geometry(9.0, 6.0)
            g["units"] = "ft"
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            assertions.append({"name": "end_to_end_false", "passed": acc_d["metrics"]["end_to_end_verified"] is exp["end_to_end_verified"]})
            detail = {"status": acc_d["status"], "end_to_end_verified": acc_d["metrics"]["end_to_end_verified"]}

        elif kind == "v9_missing_ped_feasible_zero":
            g = make_base_site_geometry(9.0, 6.0)
            g.pop("pedestrian_route_main", None)
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            detail = {"feasible_count": alt_r["feasible_count"], "frontage_status": alt_r.get("frontage_status")}

        elif kind == "v9_empty_positive_observation":
            from .agent import _build_toolbox as orig_build_tb, run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")

                    def _empty_pos(db_, pid_, rid_):
                        tb = orig_build_tb(db_, pid_, rid_)
                        tb["evaluate_emergency_access"] = lambda: {
                            "status": "no_identified_issue",
                            "summary": "Cannot assess. No emergency geometry available.",
                            "evidence_ids": [],
                            "metrics": {"clear_width_m": "unknown"},
                        }
                        return tb

                    res_ep = run_investigation(conn, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_empty_pos)
                finally:
                    conn.close()
            assertions.append({"name": "not_goal_satisfied", "passed": res_ep["stopping_reason"] != "goal_satisfied"})
            assertions.append({"name": "objective_failed", "passed": res_ep.get("objective_outcomes", {}).get("emergency") == exp["objective_status"]})
            detail = {"stopping_reason": res_ep["stopping_reason"], "outcome": res_ep.get("objective_outcomes", {}).get("emergency")}

        elif kind == "v9_stale_draft_fingerprint_rejected":
            from .revision_service import StaleDraftConflictError, build_reconciliation_preview, promote_draft_revision_tx

            with tempfile.TemporaryDirectory() as tmp:
                conn = sqlite3.connect(Path(tmp) / "fp.sqlite3")
                conn.row_factory = sqlite3.Row
                try:
                    migrate(conn)
                    g_r01 = make_base_site_geometry(9.0, 6.0)
                    g_d1 = make_base_site_geometry(17.0, 6.0)
                    g_d1_mod = make_base_site_geometry(21.0, 6.0)
                    conn.execute("INSERT INTO v2_projects (id, name, location, description, active_revision_id, is_demo, is_synthetic, coordinate_reference, units, plot_width_m, plot_depth_m, metadata, setup_status, created_at, updated_at) VALUES ('CUSTOM-PB-FP', 'FP', 'DXB', '', 'R01', 0, 1, 'LOCAL_PLOT_METRES', 'metres', 60, 45, '{}', 'ready', '2026-01-01', '2026-01-01')")
                    conn.execute("INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, site_geometry, created_at) VALUES ('R01', 'CUSTOM-PB-FP', 'R01', 'R01', 'base', NULL, 1, 1, 'active', ?, '2026-01-01')", (json.dumps(g_r01),))
                    conn.execute("INSERT INTO v2_revisions (id, project_id, revision_code, label, stated_description, parent_revision_id, is_baseline, is_active, lifecycle_state, base_active_revision_id, site_geometry, created_at) VALUES ('D1', 'CUSTOM-PB-FP', 'D1', 'D1', 'draft', 'R01', 0, 0, 'draft', 'R01', ?, '2026-01-02')", (json.dumps(g_d1),))
                    dr_row = conn.execute("SELECT * FROM v2_revisions WHERE project_id='CUSTOM-PB-FP' AND id='D1'").fetchone()
                    prev = build_reconciliation_preview(conn, "CUSTOM-PB-FP", dr_row)
                    conn.execute("UPDATE v2_revisions SET site_geometry=? WHERE project_id='CUSTOM-PB-FP' AND id='D1'", (json.dumps(g_d1_mod),))
                    dr_row_after = conn.execute("SELECT * FROM v2_revisions WHERE project_id='CUSTOM-PB-FP' AND id='D1'").fetchone()
                    rejected = False
                    try:
                        promote_draft_revision_tx(conn, "CUSTOM-PB-FP", dr_row_after, {"valid": True}, is_first_baseline=False, expected_draft_fingerprint=prev["draft_fingerprint"])
                    except StaleDraftConflictError:
                        rejected = True
                finally:
                    conn.close()
            assertions.append({"name": "stale_draft_fp_rejected", "passed": rejected is exp["rejected"]})
            detail = {"rejected": rejected}

        elif kind == "v10_notch_zero_verified_alts":
            g = make_base_site_geometry(9.0, 6.0)
            g["accessible_route_branch"] = {
                "type": "Polygon",
                "coordinates": [[[24.9, 1.75], [27.1, 1.75], [27.1, 5.0], [25.3, 5.0], [25.3, 5.16], [27.1, 5.16], [27.1, 10.0], [24.9, 10.0], [24.9, 1.75]]],
            }
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            probe = (alt_r.get("provisional_alternatives") or [alt_r["requested_evaluation"]])[0]
            ver = verify_candidate_geometry_independently(g, probe)
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            assertions.append({"name": "verifier_rejected", "passed": (not ver["verified_feasible"]) is exp["verifier_rejected"]})
            detail = {"feasible_count": alt_r["feasible_count"], "verified_feasible": ver["verified_feasible"]}

        elif kind == "v10_barrier_blocks_accessibility":
            g = make_base_site_geometry(9.0, 6.0)
            g["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[27.4, -12.0], [27.8, -12.0], [27.8, 45.0], [27.4, 45.0], [27.4, -12.0]]]}]
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            assertions.append({"name": "acc_inconsistent", "passed": acc_d["status"] == exp["status"]})
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            detail = {"status": acc_d["status"], "feasible_count": alt_r["feasible_count"]}

        elif kind == "v10_disconnected_net_with_pavement":
            g = make_base_site_geometry(9.0, 6.0)
            g.pop("pedestrian_route_main", None)
            g["pedestrian_network"] = {
                "origin": [26.0, 1.75],
                "destination": [33.0, 0.0],
                "segments": [
                    {"coordinates": [[26.0, 1.75], [27.0, 1.75]]},
                    {"coordinates": [[30.0, 0.0], [33.0, 0.0]]},
                ],
            }
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            assertions.append({"name": "not_end_to_end", "passed": acc_d["metrics"]["end_to_end_verified"] is exp["end_to_end_verified"]})
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            detail = {"status": acc_d["status"], "end_to_end_verified": acc_d["metrics"]["end_to_end_verified"]}

        elif kind == "v10_irrelevant_emergency_layer":
            from .agent import _build_toolbox as orig_build_tb, run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")

                    def _irr_tb(db_, pid_, rid_):
                        tb = orig_build_tb(db_, pid_, rid_)
                        tb["evaluate_emergency_access"] = lambda: {
                            "status": "no_identified_issue",
                            "summary": "Assessment completed",
                            "evidence_ids": [],
                            "metrics": {"corridor_overlap_sqm": 0.0},
                            "required_layers": ["emergency_corridor", "driveway"],
                            "supplied_layers": ["water_corridor"],
                            "missing_layers": [],
                            "geometry_valid": True,
                            "evaluation_coverage": 1.0,
                        }
                        return tb

                    res_ir = run_investigation(conn, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_irr_tb)
                finally:
                    conn.close()
            assertions.append({"name": "not_goal_satisfied", "passed": res_ir["stopping_reason"] != "goal_satisfied"})
            assertions.append({"name": "objective_failed", "passed": res_ir.get("objective_outcomes", {}).get("emergency") == exp["objective_status"]})
            detail = {"stopping_reason": res_ir["stopping_reason"], "outcome": res_ir.get("objective_outcomes", {}).get("emergency")}

        elif kind == "v10_full_fingerprint_sensitivity":
            from .revision_service import geometry_fingerprint_for_revision

            g0 = make_base_site_geometry(9.0, 6.0)
            fp0 = geometry_fingerprint_for_revision(g0)
            g1 = copy.deepcopy(g0)
            g1["pedestrian_network"] = {"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[26.0, 1.75], [33.0, 0.0]]}]}
            fp1 = geometry_fingerprint_for_revision(g1)
            g2 = copy.deepcopy(g1)
            g2["accessible_route_branch"]["width_m"] = 0.9
            fp2 = geometry_fingerprint_for_revision(g2)
            assertions.append({"name": "network_changed", "passed": (fp1 != fp0) is exp["network_changed"]})
            assertions.append({"name": "metadata_changed", "passed": (fp2 != fp1) is exp["metadata_changed"]})
            detail = {"fp0": fp0[:10], "fp1": fp1[:10], "fp2": fp2[:10]}

        elif kind == "v10_malformed_nested_network":
            from .evidence_geometry import validate_pedestrian_network

            net_res = validate_pedestrian_network({"origin": [26.0, 1.75], "destination": [33.0, 0.0], "segments": [{"coordinates": [[1, 2], [1]]}]})
            errs = net_res.get("errors", [])
            has_path = any("pedestrian_network.segments[0].coordinates[1]" in e for e in errs)
            assertions.append({"name": "invalid", "passed": bool(net_res.get("valid")) is exp["valid"]})
            assertions.append({"name": "has_field_path", "passed": has_path is exp["has_field_path"]})
            detail = {"valid": net_res.get("valid"), "errors": errs}

        elif kind == "v11_thin_barrier_blocks":
            g = make_base_site_geometry(9.0, 6.0)
            g["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[27.4, -12.0], [27.5, -12.0], [27.5, 45.0], [27.4, 45.0], [27.4, -12.0]]]}]
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            assertions.append({"name": "acc_inconsistent", "passed": acc_d["status"] == exp["status"]})
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            detail = {"status": acc_d["status"], "feasible_count": alt_r["feasible_count"]}

        elif kind == "v11_narrow_opening_fails":
            g = make_base_site_geometry(9.0, 6.0)
            g["blocked_zones"] = [
                {"type": "Polygon", "coordinates": [[[27.4, -12.0], [27.8, -12.0], [27.8, 1.5], [27.4, 1.5], [27.4, -12.0]]]},
                {"type": "Polygon", "coordinates": [[[27.4, 1.9], [27.8, 1.9], [27.8, 45.0], [27.4, 45.0], [27.4, 1.9]]]},
            ]
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            detail = {"status": acc_d["status"], "available_width_m": acc_d["metrics"].get("available_width_m"), "feasible_count": alt_r["feasible_count"]}

        elif kind == "v11_partial_intrusion_fails":
            g = make_base_site_geometry(9.0, 6.0)
            g["blocked_zones"] = [{"type": "Polygon", "coordinates": [[[25.3, 4.0], [30.0, 4.0], [30.0, 5.0], [25.3, 5.0], [25.3, 4.0]]]}]
            acc_d = next(d for d in evaluate_community_impact(g)["domains"] if d["domain"] == "accessibility")
            alt_r = generate_alternatives(g, requested_center_x=9.0, width_m=6.0, max_candidates=3)
            assertions.append({"name": "not_no_issue", "passed": acc_d["status"] != "no_identified_issue"})
            assertions.append({"name": "feasible_zero", "passed": alt_r["feasible_count"] == exp["feasible_count"]})
            detail = {"status": acc_d["status"], "available_width_m": acc_d["metrics"].get("available_width_m"), "feasible_count": alt_r["feasible_count"]}

        elif kind == "v11_contradictory_emergency_overlap":
            from .agent import _build_toolbox as orig_build_tb, run_investigation

            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "plotline.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")

                    def _contra_tb(db_, pid_, rid_):
                        tb = orig_build_tb(db_, pid_, rid_)
                        tb["evaluate_emergency_access"] = lambda: {
                            "status": "no_identified_issue",
                            "summary": "Emergency corridor clear",
                            "evidence_ids": [],
                            "metrics": {"corridor_overlap_sqm": 30.0, "corridor_unobstructed": True},
                            "required_layers": ["emergency_corridor", "driveway"],
                            "supplied_layers": ["emergency_corridor", "driveway"],
                            "missing_layers": [],
                            "geometry_valid": True,
                            "evaluation_coverage": 1.0,
                        }
                        return tb

                    res_c = run_investigation(conn, PROJECT_ID, "REV-07", "Check emergency access", toolbox_factory=_contra_tb)
                finally:
                    conn.close()
            assertions.append({"name": "not_goal_satisfied", "passed": res_c["stopping_reason"] != "goal_satisfied"})
            assertions.append({"name": "objective_failed", "passed": res_c.get("objective_outcomes", {}).get("emergency") == exp["objective_status"]})
            detail = {"stopping_reason": res_c["stopping_reason"], "outcome": res_c.get("objective_outcomes", {}).get("emergency")}

        elif kind == "unit_eval":
            from .engineering_units import compare_engineering_measurements
            u_res = compare_engineering_measurements(inp["observed"], inp["observed_unit"], inp["operator"], inp["expected"], inp["expected_unit"])
            assertions.append({"name": "unit_comparison_satisfied", "passed": u_res["satisfied"] == exp["satisfied"]})
            detail = {"satisfied": u_res["satisfied"], "formatted": u_res.get("formatted_comparison")}

        elif kind == "incoherent_candidate":
            g = make_base_site_geometry(9.0, 6.0)
            var = inp["variant"]
            if var == "offsite_80m":
                cand = {"driveway_center_x_m": 17.0, "driveway_width_m": 6.0, "geometry": {"type": "Polygon", "coordinates": [[[14, -80], [20, -80], [20, 14], [14, 14], [14, -80]]]}}
            elif var == "unrelated_internal":
                cand = {"driveway_center_x_m": 17.0, "driveway_width_m": 6.0, "geometry": {"type": "Polygon", "coordinates": [[[14, -10], [20, -10], [20, 8], [14, 8], [14, -10]]]}, "internal_footprint": {"type": "Polygon", "coordinates": [[[14, 20], [20, 20], [20, 34], [14, 34], [14, 20]]]}}
            else:
                cand = {"driveway_center_x_m": 17.0, "driveway_width_m": 6.0, "geometry": {"type": "Polygon", "coordinates": [[[16.5, -2], [17.5, -2], [17.5, 14], [16.5, 14], [16.5, -2]]], "width_m": 6.0}}
            vr = verify_candidate_geometry_independently(g, cand)
            assertions.append({"name": "incoherent_candidate_rejected", "passed": vr["verified_feasible"] == exp["verified_feasible"]})
            detail = {"verified_feasible": vr["verified_feasible"], "violations": vr["violations"][:2]}

        elif kind == "nl_parse":
            from .reverse_design import parse_nl_request
            parsed = parse_nl_request(inp["text"], inp["cur_x"], inp["cur_w"])
            ok_x = parsed["requested_center_x_m"] == exp["expected_x"]
            ok_w = parsed["requested_width_m"] == exp["expected_w"]
            assertions.append({"name": "nl_center_x", "passed": ok_x})
            assertions.append({"name": "nl_width_m", "passed": ok_w})
            detail = {"got_x": parsed["requested_center_x_m"], "got_w": parsed["requested_width_m"]}

        # CRITICAL 1: Case passes ONLY when ALL mandatory assertions pass!
        passed = bool(assertions) and all(a["passed"] for a in assertions)
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies_ms.append(dt_ms)
        cs = cat_stats.setdefault(c["category"], {"total": 0, "passed": 0})
        cs["total"] += 1
        if passed:
            cs["passed"] += 1
        logs.append({
            "case_id": c["id"], "category": c["category"], "held_out": c["held_out"],
            "title": c["title"], "passed": passed, "assertions": assertions, "latency_ms": dt_ms, "detail": detail,
        })

    det_metrics = det_cm.compute_metrics()
    precision = det_metrics["detection_precision"]
    recall = det_metrics["detection_recall"]
    fpr = det_metrics["false_positive_rate"]
    false_closure_rate = _safe_div(false_closures, unresolved_total)
    total_passed = sum(1 for l in logs if l["passed"])
    provider = get_provider_info()

    result = {
        "run_id": f"PB-{uuid.uuid4().hex[:8]}",
        "benchmark_version": "11.0",
        "dataset_fingerprint": compute_evidence_fingerprint({"ids": [c["id"] for c in cases], "n": len(cases)}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset_label": f"plotbench_v11_suite_{len(cases)}_cases",
        "total_cases": len(cases),
        "held_out_cases": held_out_count,
        "overall_passed": total_passed,
        "overall_pass_rate": _safe_div(total_passed, len(cases)),
        "detection_confusion_matrix": det_cm.as_dict(),
        "ingestion_breakdown": {
            "pdf_ingested_cases": pdf_ingested_count,
            "structured_geometry_or_text_cases": len(cases) - pdf_ingested_count,
        },
        "denominators": {
            "detection_precision": det_metrics["precision_denominator"],
            "detection_recall": det_metrics["recall_denominator"],
            "false_positive_rate": det_metrics["fpr_denominator"],
            "false_closure_rate": unresolved_total,
            "correct_closure_recommendation_rate": close_rec_total,
            "reopening_end_to_end_db": reopen_total,
            "condition_extraction_accuracy": cond_total,
            "citation_accuracy": citation_total,
            "public_infrastructure_impact_recall": infra_total,
            "accessibility_impact_recall": acc_total,
            "alternative_feasibility_rate": alt_total,
        },
        "latency_breakdown_ms": {
            "geometry_total_ms": round(geometry_ms_total, 2),
            "db_persistence_total_ms": round(db_ms_total, 2),
            "pdf_extraction_total_ms": round(pdf_extraction_ms_total, 2),
            "model_inference_total_ms": None,
            "avg_end_to_end_case_ms": round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0,
        },
        "systems": {
            "enhanced_plotline_agent": {
                "detection_precision": precision,
                "detection_recall": recall,
                "false_positive_rate": fpr,
                "false_closure_rate": false_closure_rate,
                "correct_closure_recommendation_rate": _safe_div(close_rec_ok, close_rec_total),
                "correct_reopening_rate": _safe_div(reopen_ok, reopen_total),
                "approval_condition_extraction_accuracy": _safe_div(cond_ok, cond_total),
                "public_infrastructure_impact_recall": _safe_div(infra_hits, infra_total),
                "accessibility_impact_recall": _safe_div(acc_hits, acc_total),
                "evidence_citation_accuracy": _safe_div(citation_ok, citation_total),
                "alternative_feasibility_rate": _safe_div(alt_feasible, alt_total),
                "avg_processing_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0,
                "inference_cost_usd": 0.0,
                "inference_mode": "deterministic_fallback",
            },
            "general_purpose_multimodal_llm": {
                "status": provider["status"],
                "metrics": None,
                "note": "No live external LLM run executed; metrics intentionally null (never fabricated).",
            },
        },
        "category_breakdown": cat_stats,
        "per_case_logs": logs,
        "failures": [l for l in logs if not l["passed"]],
        "notes": [
            "PlotBench V3 enforces mandatory per-case assertions (every assertion must pass for a case to pass).",
            "Synthetic regression benchmark only — NOT real-world engineering validation.",
        ],
    }

    if write_files:
        import os

        out_dir = Path(__file__).resolve().parents[1] / "docs" / "plotbench_results"
        run_dir = out_dir / "runs" / result["run_id"]
        run_dir.mkdir(parents=True, exist_ok=True)

        def _atomic_write(target: Path, content: str) -> None:
            tmp_path = target.with_suffix(target.suffix + f".{uuid.uuid4().hex[:6]}.tmp")
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, target)

        res_json = json.dumps(result, indent=2)
        logs_json = json.dumps(logs, indent=2)
        _atomic_write(run_dir / "results.json", res_json)
        _atomic_write(run_dir / "per_case_logs.json", logs_json)
        _atomic_write(out_dir / "results.json", res_json)
        _atomic_write(out_dir / "per_case_logs.json", logs_json)
        csv_tmp = out_dir / f"summary.{uuid.uuid4().hex[:6]}.tmp"
        with csv_tmp.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["metric", "value", "denominator"])
            for k, v in result["systems"]["enhanced_plotline_agent"].items():
                writer.writerow([k, v, result["denominators"].get(k, "")])
        os.replace(csv_tmp, out_dir / "summary.csv")
        lines = [
            f"# PlotBench V{result['benchmark_version']} Evaluation Report ({result['run_id']})",
            "",
            f"- **Dataset:** `{result['dataset_label']}` ({result['total_cases']} cases, {result['held_out_cases']} held-out)",
            f"- **Overall passed:** {total_passed}/{result['total_cases']}",
            f"- **Inference mode:** `deterministic_fallback`",
            "",
            "| Metric | Value | Denominator |",
            "|---|---|---|",
        ]
        for k, v in result["systems"]["enhanced_plotline_agent"].items():
            lines.append(f"| `{k}` | `{v}` | `{result['denominators'].get(k, 'n/a')}` |")
        _atomic_write(out_dir / "report.md", "\n".join(lines) + "\n")

    return result


if __name__ == "__main__":
    res = run_plotbench(write_files=True)
    print(f"PlotBench V{res['benchmark_version']} {res['run_id']}: {res['overall_passed']}/{res['total_cases']} passed")
    print("Denominators:", json.dumps(res["denominators"]))
    print("Latency breakdown (ms):", json.dumps(res["latency_breakdown_ms"]))
