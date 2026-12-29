"""Plotline V3 — Adaptive, Observation-Dependent Multi-Objective Coordination Agent.

Fixes:
  1. Multi-objective goal decomposition: compound goals like
     "Check water and wheelchair access." or "Find alternative driveway positions that avoid water pipes."
     preserve ALL requested objectives instead of collapsing to one mutually exclusive intent.
  2. Genuine observation-dependent branching:
       - If utility overlap is detected -> dynamically enqueue dependency trace + missing evidence check.
       - If no utility overlap is detected -> skip unnecessary utility follow-ups.
       - If accessibility is disrupted -> dynamically enqueue Approval DNA reassessment.
       - If any required evidence is missing -> mark stopping_reason = "insufficient_evidence".
  3. Accurate stopping reasons: never reports `goal_satisfied` when an objective failed or lacked evidence.
  4. Persists extracted conditions into Approval DNA & memory graph via `persist_extracted_conditions`.
  5. Idempotent task creation across repeated runs.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from .ai_provider import (
    decide_next_agent_action,
    draft_clarification_message,
    get_active_budget,
    get_provider_info,
    investigation_budget_scope,
    is_mock_llm_active,
    plan_investigation_with_llm,
    provider_policy_scope,
    synthesize_investigation_with_llm,
)

EXECUTION_MODES = ("offline_deterministic", "model_assisted_multiturn", "legacy_single_plan")

_REQ_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "can", "could", "will", "would", "please", "send", "provide", "submit",
    "request", "need", "needed", "additional", "updated", "missing", "layer",
    "document", "documents", "evidence", "review", "check", "item", "about",
    "have", "has", "been", "into", "over", "under", "current", "active",
}


def _req_tokens(text: str) -> set[str]:
    import re as _re
    return {w for w in _re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if w not in _REQ_STOPWORDS}


def _collect_eligible_evidence_requirements(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    inv_state: dict[str, Any],
    steps: list[dict[str, Any]],
    accepted_objectives: list[str],
    domain_statuses: dict[str, str],
    observation_registry: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Server-owned registry of eligible engineering evidence requirements with canonical task content."""
    reqs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    obs_reg = observation_registry or {}

    def _find_obs_id(dom: str) -> str | None:
        for oid, o in obs_reg.items():
            if o.get("domain") == dom:
                return oid
        return None

    def _add(
        req_id: str,
        *,
        discipline: str,
        required_evidence_type: str,
        canonical_title: str,
        canonical_required_evidence: str,
        reason: str,
        source_observation_id: str | None = None,
        source_finding_id: str | None = None,
        lifecycle_status: str = "open",
    ) -> None:
        if req_id in seen_ids:
            return
        seen_ids.add(req_id)
        reqs.append({
            "requirement_id": req_id,
            "source_observation_id": source_observation_id,
            "source_finding_id": source_finding_id,
            "project_id": project_id,
            "revision_id": revision_id,
            "discipline": discipline,
            "required_evidence_type": required_evidence_type,
            "canonical_title": canonical_title[:120],
            "canonical_required_evidence": canonical_required_evidence,
            "canonical_request": (
                f"[DRAFT — FOR ENGINEER REVIEW] Regarding {canonical_title} "
                f"(project {project_id}, revision {revision_id}): please provide {canonical_required_evidence}."
            ),
            "reason": reason,
            "applicability": "current",
            "lifecycle_status": lifecycle_status,
        })

    # 1. Domain-specific survey / missing-layer requirements from validated tool observations
    for dom, st in domain_statuses.items():
        obs_id = _find_obs_id(dom)
        if st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
            label = dom.replace("_", " ")
            _add(
                f"REQ:{project_id}:{revision_id}:{dom}:missing_evidence",
                discipline=dom,
                required_evidence_type="missing_geometry_or_survey",
                canonical_title=f"Missing {label} evidence ({revision_id})",
                canonical_required_evidence=f"Complete validated geometry layer or supporting survey for {label} on {revision_id}",
                reason=f"Tool assessment for {label} returned '{st}'.",
                source_observation_id=obs_id,
            )
        elif st in ("potential_impact_review_required", "confirmed_geometric_inconsistency"):
            if dom in ("utilities_water", "utilities_electrical"):
                label = "water utility" if dom == "utilities_water" else "electrical utility"
                _add(
                    f"REQ:{project_id}:{revision_id}:{dom}:invert_depth_survey",
                    discipline=dom,
                    required_evidence_type="subsurface_invert_depth_survey",
                    canonical_title=f"Subsurface invert depth survey ({label}, {revision_id})",
                    canonical_required_evidence=f"Surveyed subsurface invert depth and vertical clearance confirmation for the {label} crossing on {revision_id}",
                    reason=f"2D corridor overlap detected for {label}; vertical separation remains unverified.",
                    source_observation_id=obs_id,
                )
            elif dom == "accessibility":
                _add(
                    f"REQ:{project_id}:{revision_id}:accessibility:route_verification_survey",
                    discipline="accessibility",
                    required_evidence_type="accessible_route_survey",
                    canonical_title=f"Accessible route clear-width survey ({revision_id})",
                    canonical_required_evidence=f"Verified step-free accessible route width and kerb-ramp details for {revision_id}",
                    reason=f"Accessibility assessment returned '{st}'.",
                    source_observation_id=obs_id,
                )

    # 2. Explicit missing-evidence items reported during investigation
    for miss_txt in inv_state.get("missing_evidence") or []:
        toks = _req_tokens(str(miss_txt))
        if not toks:
            continue
        disc = "accessibility" if any(k in toks for k in ("access", "accessible", "wheelchair", "pedestrian", "route", "ramp", "entrance")) else (
            "utilities_water" if any(k in toks for k in ("water", "pipe", "utility", "invert", "dn300")) else (
                "utilities_electrical" if any(k in toks for k in ("electrical", "cable", "11kv", "power")) else (
                    "emergency_access" if any(k in toks for k in ("emergency", "fire", "hydrant")) else "coordination"
                )
            )
        )
        _add(
            f"REQ:{project_id}:{revision_id}:{disc}:missing_evidence",
            discipline=disc,
            required_evidence_type="missing_geometry_or_survey",
            canonical_title=f"Missing {disc.replace('_', ' ')} evidence ({revision_id})",
            canonical_required_evidence=str(miss_txt)[:240],
            reason=str(miss_txt)[:240],
            source_observation_id=_find_obs_id(disc),
        )

    # 3. Open / reopened findings relevant to the active project
    open_rows = db.execute(
        "SELECT id, payload FROM v2_findings WHERE project_id=? AND verification_status IN ('reassessment_required', 'reopened', 'awaiting_corrected_document')",
        (project_id,),
    ).fetchall()
    for fid, p_raw in open_rows:
        try:
            fdata = json.loads(p_raw or "{}")
        except Exception:
            fdata = {}
        disc = str(fdata.get("discipline") or "coordination")
        title = str(fdata.get("title") or fdata.get("condition_id") or fid)
        rec = str(fdata.get("recommended_action") or f"Updated supporting evidence for {title}")
        _add(
            f"REQ:{project_id}:{revision_id}:finding:{fid}",
            discipline=disc,
            required_evidence_type="finding_reassessment_evidence",
            canonical_title=f"Coordinate {title}",
            canonical_required_evidence=rec[:240],
            reason=f"Open finding {fid} requires supporting evidence on {revision_id}.",
            source_finding_id=fid,
        )

    return reqs


def _match_evidence_request_to_requirement(
    req_txt: str,
    rationale: str,
    eligible_reqs: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Match a model-proposed evidence request against actual eligible engineering requirements."""
    if not eligible_reqs:
        return None
    q_toks = _req_tokens(f"{req_txt} {rationale}")
    if not q_toks:
        return None
    best: dict[str, Any] | None = None
    best_score = 0
    for req in eligible_reqs:
        if req["requirement_id"].lower() in (req_txt or "").lower():
            return req
        score = len(q_toks & req["keywords"])
        if score > best_score:
            best_score = score
            best = req
    # Require at least 2 overlapping engineering terms (or 1 exact high-signal domain match when single-word gap)
    if best is not None and best_score >= 2:
        return best
    return None
from .agent_grounding import (
    build_authoritative_assessment,
    build_deterministic_synthesis,
    render_verified_model_interpretation,
    retrieve_grounded_evidence,
    validate_grounded_synthesis,
    verify_evidence_contradiction,
)
from .evidence_geometry import compute_evidence_fingerprint
from .approval_dna import (
    evaluate_conditions_for_revision,
    extract_conditions_from_text,
    persist_extracted_conditions,
)
from .change_detector import compare_site_geometries
from .community_impact import evaluate_community_impact
from .independent_verifier import verify_candidate_geometry_independently
from .memory_graph import EngineeringMemoryGraph
from .reverse_design import generate_alternatives, parse_nl_request

MAX_STEPS = 14
MAX_DURATION_S = 180.0
MAX_REPEATED_FAILURES = 2
MAX_TRANSIENT_RETRIES_PER_TOOL = 1
MAX_MODEL_DECISION_TURNS = 12
MAX_TOOL_EXECUTIONS = 24
MAX_OUTPUT_CORRECTIONS = 2

TOOL_OUTPUT_CONTRACTS: dict[str, tuple[str, ...]] = {
    "retrieve_project_documents": ("document_count", "summary"),
    "retrieve_stored_entities": ("element_count", "summary"),
    "extract_conditions_from_documents": ("extracted_count", "persisted_new", "summary"),
    "compare_drawing_revisions": ("comparison_status", "changes", "summary"),
    "detect_undeclared_changes": ("comparison_status", "undeclared_count", "summary"),
    "evaluate_pedestrian_connectivity": ("status", "summary"),
    "evaluate_accessibility": ("status", "summary"),
    "evaluate_utility_impacts": ("status", "summary"),
    "evaluate_emergency_access": ("status", "summary"),
    "trace_engineering_dependencies": ("summary",),
    "inspect_reopening_history": ("summary",),
    "review_latest_correspondence": ("summary",),
    "reassess_previous_decisions": ("findings_created", "findings_reopened", "summary"),
    "identify_missing_evidence": ("summary",),
    "parse_design_request": ("validation_status", "summary"),
    "rank_design_alternatives": ("feasible_count", "alternatives", "summary"),
    "verify_candidate_feasibility": ("total_checked", "verified_feasible_count", "verifications", "summary"),
    "create_coordination_task": ("task_id", "created", "summary"),
    "generate_impact_report": ("domain_statuses", "summary"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_rev_geom(db: sqlite3.Connection, project_id: str, revision_id: str) -> tuple[dict[str, Any], str]:
    if not revision_id:
        return {}, ""
    row = db.execute(
        "SELECT site_geometry, stated_description FROM v2_revisions WHERE project_id=? AND id=?",
        (project_id, revision_id),
    ).fetchone()
    if not row:
        return {}, ""
    return json.loads(row[0] or "{}"), row[1] or ""


def _get_baseline_rev_id(db: sqlite3.Connection, project_id: str) -> str:
    """Return ONLY a committed baseline revision ID, or '' if none exists (never falls back to drafts or arbitrary rows)."""
    row = db.execute(
        """SELECT id FROM v2_revisions
           WHERE project_id=? AND is_baseline=1
             AND lifecycle_state NOT IN ('draft', 'validation_failed', 'validated', 'archived')
           ORDER BY created_at ASC LIMIT 1""",
        (project_id,),
    ).fetchone()
    return row[0] if row else ""


def _is_committed_revision(db: sqlite3.Connection, project_id: str, revision_id: str) -> bool:
    if not revision_id:
        return False
    row = db.execute(
        """SELECT lifecycle_state FROM v2_revisions WHERE project_id=? AND id=?""",
        (project_id, revision_id),
    ).fetchone()
    if not row:
        return False
    return (row[0] or "active") not in ("draft", "validation_failed", "validated", "archived")


def _inspect_project_preconditions(db: sqlite3.Connection, project_id: str, revision_id: str) -> dict[str, Any]:
    """Check whether project has valid committed baseline and target revisions for engineering comparisons."""
    proj = db.execute("SELECT id, active_revision_id, setup_status FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    if not proj:
        return {"ok": False, "status": "project_not_found", "baseline_id": "", "target_id": "", "reason": f"Project '{project_id}' not found."}
    base_id = _get_baseline_rev_id(db, project_id)
    target_id = revision_id or (proj[1] or "")
    missing: list[str] = []
    if not base_id:
        missing.append("committed_baseline_revision")
    if not target_id or not _is_committed_revision(db, project_id, target_id):
        missing.append("committed_active_revision")
    if missing:
        return {
            "ok": False,
            "status": "setup_required",
            "baseline_id": base_id,
            "target_id": target_id if _is_committed_revision(db, project_id, target_id) else "",
            "missing": missing,
            "reason": "This project has no established baseline. Upload and validate a baseline before comparing revisions.",
        }
    return {"ok": True, "status": "ready", "baseline_id": base_id, "target_id": target_id, "missing": [], "reason": None}


VALID_IMPACT_STATUSES = {
    "no_identified_issue",
    "potential_impact_review_required",
    "confirmed_geometric_inconsistency",
    "insufficient_evidence",
    "partially_assessed",
    "invalid_geometry",
    "manual_review_required",
}

VALID_COMPARISON_STATUSES = {
    "setup_required",
    "incompatible_calibration",
    "invalid_geometry",
    "baseline_self_comparison",
    "identical_committed_revisions",
    "changes_detected",
}

NON_NEGATIVE_METRICS = {
    "corridor_overlap_sqm",
    "water_corridor_overlap_sqm",
    "electrical_corridor_overlap_sqm",
    "driveway_branch_overlap_sqm",
    "driveway_pavement_overlap_sqm",
    "pedestrian_crossing_overlap_sqm",
    "estimated_detour_m",
    "available_width_m",
    "measured_width_m",
    "modeled_min_width_m",
    "network_gap_m",
}

DOMAIN_EVAL_TOOLS = {
    "evaluate_pedestrian_connectivity",
    "evaluate_accessibility",
    "evaluate_utility_impacts",
    "evaluate_emergency_access",
}

AUTHORITATIVE_DOMAIN_CONTRACTS: dict[str, dict[str, Any]] = {
    "evaluate_emergency_access": {
        "required_layer_sets": ({"emergency_corridor", "driveway"},),
        "required_metrics": ("corridor_overlap_sqm",),
    },
    "evaluate_utility_impacts": {
        "required_layer_sets": ({"water_corridor", "electrical_corridor", "driveway"},),
        "required_metrics": ("water_corridor_overlap_sqm", "electrical_corridor_overlap_sqm"),
    },
    "evaluate_pedestrian_connectivity": {
        "required_layer_sets": (
            {"pedestrian_route_main", "pedestrian_crossing", "driveway"},
            {"pedestrian_network", "driveway"},
        ),
        "required_metrics": ("estimated_detour_m",),
    },
    "evaluate_accessibility": {
        "required_layer_sets": (
            {"accessible_route_branch", "pedestrian_route_main", "pedestrian_crossing", "driveway"},
            {"accessible_route_branch", "pedestrian_network", "driveway"},
        ),
        "required_metrics": ("available_width_m", "end_to_end_verified"),
    },
}


def _all_metrics_finite(obj: Any) -> bool:
    if obj is None or isinstance(obj, (bool, str)):
        return True
    if isinstance(obj, (int, float)):
        return math.isfinite(float(obj))
    if isinstance(obj, dict):
        return all(_all_metrics_finite(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(_all_metrics_finite(v) for v in obj)
    return True


def _validate_tool_output(
    tool_name: str,
    out: Any,
    project_id: str | None = None,
    revision_id: str | None = None,
) -> tuple[bool, str | None]:
    """Strict semantic output contract validation (not just key existence)."""
    if not isinstance(out, dict) or not out:
        return False, "empty_or_non_dict_output"
    required_keys = TOOL_OUTPUT_CONTRACTS.get(tool_name, ())
    missing = [k for k in required_keys if k not in out]
    if missing:
        return False, f"missing_output_keys:{','.join(missing)}"

    summary = out.get("summary")
    if "summary" in required_keys and (not isinstance(summary, str) or len(summary.strip()) < 3):
        return False, "empty_or_invalid_summary"

    if "evidence_ids" in out and not isinstance(out.get("evidence_ids"), list):
        return False, "invalid_evidence_ids_type"

    if project_id and out.get("project_id") is not None and out.get("project_id") != project_id:
        return False, f"wrong_project_context:{out.get('project_id')}"
    if revision_id and out.get("revision_id") not in (None, "") and out.get("revision_id") != revision_id:
        return False, f"wrong_revision_context:{out.get('revision_id')}"

    if "metrics" in out and out.get("metrics") is not None:
        if not isinstance(out["metrics"], dict):
            return False, "invalid_metrics_type"
        if not _all_metrics_finite(out["metrics"]):
            return False, "non_finite_metric_value"

    if tool_name in DOMAIN_EVAL_TOOLS:
        st = out.get("status")
        if not isinstance(st, str) or st not in VALID_IMPACT_STATUSES:
            return False, f"invalid_domain_status:{st!r}"
        metrics = out.get("metrics")
        if metrics is not None:
            for mk, mv in metrics.items():
                if mk.endswith(("_m", "_sqm", "_m2", "_deg", "_count")):
                    if mv is not None and (isinstance(mv, bool) or not isinstance(mv, (int, float)) or not math.isfinite(float(mv))):
                        return False, f"invalid_numeric_metric:{mk}={mv!r}"
                if mk in NON_NEGATIVE_METRICS and mv is not None and isinstance(mv, (int, float)) and not isinstance(mv, bool) and float(mv) < 0.0:
                    return False, f"negative_physical_metric:{mk}={mv!r}"

        m_dict = metrics if isinstance(metrics, dict) else {}
        if tool_name == "evaluate_emergency_access":
            ov = m_dict.get("corridor_overlap_sqm")
            unob = m_dict.get("corridor_unobstructed")
            if isinstance(ov, (int, float)) and not isinstance(ov, bool) and float(ov) > 0.1:
                if st == "no_identified_issue":
                    return False, f"contradictory_emergency_status:overlap={ov}>0.1_with_no_identified_issue"
                if unob is True:
                    return False, f"contradictory_emergency_flag:overlap={ov}>0.1_with_unobstructed_true"
            if st == "no_identified_issue" and unob is False:
                return False, "contradictory_emergency_status:unobstructed_false_with_no_identified_issue"

        elif tool_name == "evaluate_utility_impacts":
            if st == "no_identified_issue":
                for uk in ("water_corridor_overlap_sqm", "electrical_corridor_overlap_sqm"):
                    uv = m_dict.get(uk)
                    if isinstance(uv, (int, float)) and not isinstance(uv, bool) and float(uv) > 0.1:
                        return False, f"contradictory_utility_status:{uk}={uv}>0.1"

        elif tool_name == "evaluate_pedestrian_connectivity":
            if st == "no_identified_issue" and m_dict.get("crossing_route_continuous") is False:
                return False, "contradictory_pedestrian_status:crossing_route_continuous_false"

        elif tool_name == "evaluate_accessibility":
            if st == "no_identified_issue":
                aw = m_dict.get("available_width_m")
                if isinstance(aw, (int, float)) and not isinstance(aw, bool) and float(aw) < 2.0:
                    return False, f"contradictory_accessibility_width:{aw}<2.0"
                if m_dict.get("route_continuous") is False:
                    return False, "contradictory_accessibility_status:route_continuous_false"

        if st == "no_identified_issue":
            req_l = out.get("required_layers")
            sup_l = out.get("supplied_layers")
            miss_l = out.get("missing_layers")
            g_valid = out.get("geometry_valid")
            cov = out.get("evaluation_coverage")
            if not isinstance(req_l, list) or not req_l or not isinstance(sup_l, list) or not sup_l:
                return False, "positive_status_missing_assessed_layers"
            if isinstance(miss_l, list) and len(miss_l) > 0:
                return False, f"positive_status_with_missing_layers:{','.join(str(x) for x in miss_l)}"
            if g_valid is not True:
                return False, f"positive_status_with_geometry_valid:{g_valid!r}"
            if isinstance(cov, bool) or not isinstance(cov, (int, float)) or not math.isfinite(float(cov)) or float(cov) < (1.0 - 1e-6) or float(cov) > 1.0 + 1e-6:
                return False, f"positive_status_with_invalid_coverage:{cov!r}"

            contract = AUTHORITATIVE_DOMAIN_CONTRACTS.get(tool_name)
            if contract:
                req_set = {str(x) for x in req_l}
                sup_set = {str(x) for x in sup_l}
                valid_sets = contract["required_layer_sets"]
                if not any(rs.issubset(sup_set) and rs.issubset(req_set) for rs in valid_sets):
                    return False, f"positive_status_irrelevant_or_incomplete_layers:{sorted(sup_set)}"
                missing_m = [mk for mk in contract["required_metrics"] if mk not in m_dict or m_dict[mk] is None]
                if missing_m:
                    return False, f"positive_status_missing_required_metrics:{','.join(missing_m)}"
                if tool_name == "evaluate_accessibility" and m_dict.get("end_to_end_verified") is not True:
                    return False, "positive_accessibility_without_end_to_end_verification"

    elif tool_name in ("compare_drawing_revisions", "detect_undeclared_changes"):
        cst = out.get("comparison_status")
        if not isinstance(cst, str) or cst not in VALID_COMPARISON_STATUSES:
            return False, f"invalid_comparison_status:{cst!r}"
        if tool_name == "compare_drawing_revisions" and not isinstance(out.get("changes"), list):
            return False, "invalid_changes_type"

    elif tool_name == "parse_design_request":
        vst = out.get("validation_status")
        if vst not in ("valid", "invalid_request"):
            return False, f"invalid_validation_status:{vst!r}"

    elif tool_name == "rank_design_alternatives":
        fc = out.get("feasible_count")
        if isinstance(fc, bool) or not isinstance(fc, int) or fc < 0:
            return False, f"invalid_feasible_count:{fc!r}"
        if not isinstance(out.get("alternatives"), list):
            return False, "invalid_alternatives_type"

    elif tool_name == "verify_candidate_feasibility":
        tc = out.get("total_checked")
        vfc = out.get("verified_feasible_count")
        if isinstance(tc, bool) or not isinstance(tc, int) or tc < 0:
            return False, f"invalid_total_checked:{tc!r}"
        if isinstance(vfc, bool) or not isinstance(vfc, int) or vfc < 0:
            return False, f"invalid_verified_feasible_count:{vfc!r}"
        if not isinstance(out.get("verifications"), list):
            return False, "invalid_verifications_type"

    return True, None


def _objectives_for_tool(tool_name: str, active_objectives: list[str]) -> list[str]:
    matched: list[str] = []
    for obj in active_objectives:
        req = OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", [])
        if tool_name in req or (obj == "alternatives" and tool_name == "verify_candidate_feasibility"):
            matched.append(obj)
    return matched


def _recompute_objective_outcomes(
    accepted_objectives: list[str],
    execution_ledger: list[dict[str, Any]],
    inv_state: dict[str, Any],
) -> dict[str, str]:
    """Central objective completion evaluator — NEVER marks satisfied if any mandatory tool failed or lacked evidence."""
    latest_by_tool: dict[str, dict[str, Any]] = {}
    for entry in execution_ledger:
        latest_by_tool[entry["tool"]] = entry

    outcomes: dict[str, str] = {}
    for obj in accepted_objectives:
        req_tools = list(OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", []))
        if obj == "alternatives":
            rank_e = latest_by_tool.get("rank_design_alternatives")
            if rank_e and rank_e.get("satisfies_requirement") and (rank_e.get("feasible_count") or 0) > 0:
                req_tools.append("verify_candidate_feasibility")

        entries = [latest_by_tool[t] for t in req_tools if t in latest_by_tool]
        if any(e["observation_status"] == "invalid_request" for e in entries):
            outcomes[obj] = "invalid_request"
        elif any(e["execution_status"] == "failed" or not e["schema_valid"] for e in entries):
            outcomes[obj] = "failed"
        elif any(e["observation_status"] == "blocked_missing_evidence" for e in entries):
            outcomes[obj] = "blocked_missing_evidence"
        elif obj == "alternatives" and (
            (latest_by_tool.get("rank_design_alternatives", {}).get("observation_status") == "infeasible")
            or (latest_by_tool.get("verify_candidate_feasibility", {}).get("observation_status") == "infeasible")
        ):
            outcomes[obj] = "infeasible"
        elif req_tools and all(t in latest_by_tool and latest_by_tool[t]["satisfies_requirement"] for t in req_tools):
            outcomes[obj] = "satisfied"
        else:
            outcomes[obj] = "pending"
    inv_state["objective_outcomes"] = outcomes
    return outcomes


def _primary_driveway_element_id(db: sqlite3.Connection, project_id: str, revision_id: str) -> str:
    row = db.execute("SELECT id FROM v2_elements WHERE project_id=? AND revision_id=? AND element_type='driveway' LIMIT 1", (project_id, revision_id)).fetchone()
    return row[0] if row else "EL-DRIVEWAY"


TOOL_REGISTRY: list[dict[str, Any]] = [
    {"name": "retrieve_project_documents", "description": "Retrieve grounded project documents, decisions, conditions, and correspondence excerpts strictly scoped to the project.", "input_schema": {"query": "optional string", "discipline": "optional string"}, "output_schema": {"document_count": "int", "evidence_items": "list"}, "required_evidence": ["project_id"], "preconditions": [], "supported_objectives": ["missing_evidence", "full_investigation"], "side_effect_class": "read_only", "scope": "project"},
    {"name": "retrieve_stored_entities", "description": "Retrieve stored engineering elements for the active revision.", "input_schema": {}, "output_schema": {"element_count": "int"}, "required_evidence": ["revision_id"], "preconditions": [], "supported_objectives": ["full_investigation"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "extract_conditions_from_documents", "description": "Parse candidate approval conditions from stored document text and persist newly extracted items as unverified.", "input_schema": {}, "output_schema": {"extracted_count": "int", "persisted_new": "int"}, "required_evidence": ["v2_documents"], "preconditions": [], "supported_objectives": ["missing_evidence"], "side_effect_class": "writes_unverified_candidates", "scope": "project"},
    {"name": "compare_drawing_revisions", "description": "Compare committed baseline and active revision site geometries.", "input_schema": {}, "output_schema": {"comparison_status": "str", "changes": "list"}, "required_evidence": ["baseline_revision", "active_revision"], "preconditions": ["committed_baseline"], "supported_objectives": ["comparison"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "detect_undeclared_changes", "description": "Detect geometric changes omitted from the stated revision description.", "input_schema": {}, "output_schema": {"comparison_status": "str", "undeclared_count": "int"}, "required_evidence": ["baseline_revision", "active_revision"], "preconditions": ["committed_baseline"], "supported_objectives": ["comparison"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "evaluate_pedestrian_connectivity", "description": "Evaluate pedestrian connectivity and detour length using barrier-subtracted geometry.", "input_schema": {}, "output_schema": {"status": "str", "metrics": "dict"}, "required_evidence": ["driveway", "pedestrian_route_main_or_network"], "preconditions": [], "supported_objectives": ["accessibility"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "evaluate_accessibility", "description": "Evaluate step-free accessible route width, obstacle-subtracted clearance, entrance terminal, and end-to-end connectivity.", "input_schema": {}, "output_schema": {"status": "str", "metrics": "dict"}, "required_evidence": ["driveway", "accessible_route_branch", "pedestrian_crossing", "pedestrian_entrance"], "preconditions": [], "supported_objectives": ["accessibility"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "evaluate_utility_impacts", "description": "Evaluate 2D water and electrical utility corridor overlaps and flag missing invert depth surveys.", "input_schema": {}, "output_schema": {"status": "str", "metrics": "dict"}, "required_evidence": ["driveway", "water_corridor", "electrical_corridor"], "preconditions": [], "supported_objectives": ["utility"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "evaluate_emergency_access", "description": "Evaluate protected emergency access corridor obstruction and clear width.", "input_schema": {}, "output_schema": {"status": "str", "metrics": "dict"}, "required_evidence": ["driveway", "emergency_corridor"], "preconditions": [], "supported_objectives": ["emergency"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "trace_engineering_dependencies", "description": "Trace documents, decisions, and superseded records linked to an engineering element.", "input_schema": {"element_id": "optional string"}, "output_schema": {"referencing_documents": "int", "dependent_decisions_and_conditions": "int"}, "required_evidence": ["memory_graph"], "preconditions": [], "supported_objectives": ["reopening", "utility"], "side_effect_class": "read_only", "scope": "project"},
    {"name": "inspect_reopening_history", "description": "Inspect reopened findings and preserved prior engineer resolution history.", "input_schema": {}, "output_schema": {"reopened_findings": "list"}, "required_evidence": ["v2_findings"], "preconditions": [], "supported_objectives": ["reopening"], "side_effect_class": "read_only", "scope": "project"},
    {"name": "review_latest_correspondence", "description": "Review latest authority/consultant responses and their classifications.", "input_schema": {}, "output_schema": {"response_count": "int", "responses": "list"}, "required_evidence": ["v2_responses"], "preconditions": [], "supported_objectives": ["correspondence"], "side_effect_class": "read_only", "scope": "project"},
    {"name": "reassess_previous_decisions", "description": "Reassess Approval DNA conditions against the active revision geometry.", "input_schema": {}, "output_schema": {"findings_created": "int", "findings_reopened": "int"}, "required_evidence": ["v2_conditions", "active_revision"], "preconditions": [], "supported_objectives": ["full_investigation"], "side_effect_class": "writes_findings", "scope": "revision"},
    {"name": "identify_missing_evidence", "description": "Identify missing geometry layers and documentary evidence gaps blocking verification.", "input_schema": {}, "output_schema": {"missing_evidence": "list", "missing_layers": "list"}, "required_evidence": ["active_revision"], "preconditions": [], "supported_objectives": ["missing_evidence"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "parse_design_request", "description": "Parse natural-language driveway relocation parameters (position, width, unit conversion).", "input_schema": {"request_text": "string"}, "output_schema": {"validation_status": "str"}, "required_evidence": [], "preconditions": [], "supported_objectives": ["alternatives"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "rank_design_alternatives", "description": "Generate frontage-local driveway alternatives filtered by hard constraints and accessibility verification.", "input_schema": {"requested_center_x": "optional float", "requested_width_m": "optional float", "num_candidates": "int"}, "output_schema": {"feasible_count": "int", "alternatives": "list"}, "required_evidence": ["plot_boundary", "permitted_frontages"], "preconditions": ["parse_design_request"], "supported_objectives": ["alternatives"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "verify_candidate_feasibility", "description": "Independently verify candidate geometry, containment, utility overlaps, and accessibility.", "input_schema": {"candidates": "list"}, "output_schema": {"total_checked": "int", "verified_feasible_count": "int"}, "required_evidence": ["candidates"], "preconditions": ["rank_design_alternatives"], "supported_objectives": ["alternatives"], "side_effect_class": "read_only", "scope": "revision"},
    {"name": "create_coordination_task", "description": "Create an idempotent draft coordination task for an open finding (never sends external messages).", "input_schema": {"finding_id": "optional str", "title": "str", "discipline": "str", "required_evidence": "str", "draft_request": "str"}, "output_schema": {"task_id": "str", "created": "bool"}, "required_evidence": ["finding_id"], "preconditions": [], "supported_objectives": ["full_investigation"], "side_effect_class": "writes_draft_task", "scope": "project"},
    {"name": "generate_impact_report", "description": "Compile a 5-domain community impact summary including disruption index when evidence is complete.", "input_schema": {}, "output_schema": {"domain_statuses": "dict"}, "required_evidence": ["active_revision"], "preconditions": [], "supported_objectives": ["full_investigation"], "side_effect_class": "read_only", "scope": "revision"},
]

TOOL_NAMES = [t["name"] for t in TOOL_REGISTRY]

# Explicit capability separation: side-effecting tools are NEVER directly model-callable (Plotline M13A.5).
MODEL_CALLABLE_TOOL_REGISTRY: list[dict[str, Any]] = [
    t for t in TOOL_REGISTRY if t.get("side_effect_class") == "read_only"
]
MODEL_CALLABLE_TOOL_NAMES = [t["name"] for t in MODEL_CALLABLE_TOOL_REGISTRY]
MODEL_CALLABLE_TOOL_SET = set(MODEL_CALLABLE_TOOL_NAMES)
INTERNAL_ONLY_TOOL_NAMES = [t["name"] for t in TOOL_REGISTRY if t["name"] not in MODEL_CALLABLE_TOOL_SET]

OBJECTIVE_REGISTRY: dict[str, dict[str, Any]] = {
    "utility": {
        "required_tools": ["evaluate_utility_impacts"],
        "description": "Assess mapped water/electrical utility corridors for 2D overlaps and missing depth records.",
    },
    "accessibility": {
        "required_tools": ["evaluate_pedestrian_connectivity", "evaluate_accessibility"],
        "description": "Assess pedestrian route continuity and step-free accessible branch impacts.",
    },
    "emergency": {
        "required_tools": ["evaluate_emergency_access"],
        "description": "Assess protected emergency access corridor obstruction.",
    },
    "alternatives": {
        "required_tools": ["parse_design_request", "rank_design_alternatives"],
        "description": "Parse target position/width, generate candidates, and independently verify footprints.",
    },
    "reopening": {
        "required_tools": ["inspect_reopening_history", "trace_engineering_dependencies"],
        "description": "Inspect reopened findings, preserved resolutions, and dependency links.",
    },
    "missing_evidence": {
        "required_tools": ["retrieve_project_documents", "identify_missing_evidence", "extract_conditions_from_documents"],
        "description": "Identify missing geometry/document evidence gaps and extract unverified candidate conditions.",
    },
    "correspondence": {
        "required_tools": ["review_latest_correspondence"],
        "description": "Review submitted authority/consultant correspondence and classifications.",
    },
    "comparison": {
        "required_tools": ["compare_drawing_revisions", "detect_undeclared_changes"],
        "description": "Compare baseline and active revision geometry and detect undeclared modifications.",
    },
    "full_investigation": {
        "expands_to": ["comparison", "accessibility", "utility", "emergency", "alternatives"],
        "required_tools": ["retrieve_project_documents", "reassess_previous_decisions", "generate_impact_report"],
        "description": "Full multi-domain change, Approval DNA, societal impact, and alternative evaluation.",
    },
}


def decompose_goal(goal: str) -> list[str]:
    """Decompose a user goal into ALL matching engineering objectives (multi-objective)."""
    g = (goal or "").lower()
    objectives: list[str] = []
    if any(k in g for k in ("utility", "utilities", "underground", "water", "dewa", "electrical", "11kv", "pipe")):
        objectives.append("utility")
    if any(k in g for k in ("accessible", "accessibility", "wheelchair", "pedestrian", "crossing")):
        objectives.append("accessibility")
    if any(k in g for k in ("emergency", "fire", "hydrant", "civil defence")):
        objectives.append("emergency")
    if any(k in g for k in ("alternative", "less disruptive", "configuration", "recommend", "relocate", "move ", "find position", "candidate", "avoid")):
        objectives.append("alternatives")
    if any(k in g for k in ("reopen", "reassessment", "previous decision", "previous engineering decision", "why was", "earlier review", "prior decision", "history")):
        objectives.append("reopening")
    if any(k in g for k in ("missing", "supporting document", "gap", "insufficient")):
        objectives.append("missing_evidence")
    if any(k in g for k in ("correspondence", "authority", "reply", "response", "letter")):
        objectives.append("correspondence")
    if any(k in g for k in ("compare", "revision 06", "rev-06", "difference", "delta", "undeclared")):
        objectives.append("comparison")
    if not objectives:
        return ["full_investigation"]
    return objectives


def _build_toolbox(db: sqlite3.Connection, project_id: str, revision_id: str) -> dict[str, Callable[..., dict[str, Any]]]:
    base_rev = _get_baseline_rev_id(db, project_id)
    base_geom, _ = _get_rev_geom(db, project_id, base_rev)
    curr_geom, curr_note = _get_rev_geom(db, project_id, revision_id)
    mg = EngineeringMemoryGraph(db, project_id)
    primary_dv_id = _primary_driveway_element_id(db, project_id, revision_id)

    def retrieve_project_documents(query: str = "", discipline: str | None = None) -> dict[str, Any]:
        rows = db.execute("SELECT id, revision_id, drawing_id, discipline FROM v2_documents WHERE project_id=?", (project_id,)).fetchall()
        ev_items = retrieve_grounded_evidence(db, project_id, revision_id, goal=query, discipline=discipline, limit=8)
        return {
            "document_count": len(rows),
            "evidence_items": ev_items,
            "evidence_ids": [e["evidence_id"] for e in ev_items[:8]] or [r[0] for r in rows[:5]],
            "summary": f"Retrieved {len(rows)} stored project document(s) ({len(ev_items)} grounded evidence excerpt(s)).",
        }

    def retrieve_stored_entities() -> dict[str, Any]:
        rows = db.execute("SELECT id, element_type FROM v2_elements WHERE project_id=? AND revision_id=?", (project_id, revision_id)).fetchall()
        return {"element_count": len(rows), "evidence_ids": [r[0] for r in rows[:5]], "summary": f"Retrieved {len(rows)} stored engineering element(s)."}

    def extract_conditions_from_documents() -> dict[str, Any]:
        rows = db.execute("SELECT id, extracted_text FROM v2_documents WHERE project_id=?", (project_id,)).fetchall()
        extracted = []
        for doc_id, txt_json in rows:
            pages = json.loads(txt_json or "[]")
            for page_no, page_text in enumerate(pages, 1):
                for cond in extract_conditions_from_text(page_text, source_doc_id=doc_id, source_page=page_no):
                    extracted.append(cond)
        persisted = persist_extracted_conditions(db, project_id, revision_id, extracted)
        return {"extracted_count": len(extracted), "persisted_new": persisted, "evidence_ids": [c["source_document_id"] for c in extracted[:5]], "summary": f"Parsed {len(extracted)} condition(s) from documents ({persisted} newly persisted as unverified)."}

    def compare_drawing_revisions() -> dict[str, Any]:
        pre = _inspect_project_preconditions(db, project_id, revision_id)
        if not pre["ok"]:
            return {
                "from_revision_id": pre["baseline_id"],
                "to_revision_id": pre["target_id"],
                "comparison_status": pre["status"],
                "total_changes": None,
                "undeclared_count": None,
                "changes": [],
                "evidence_ids": [],
                "summary": pre["reason"],
            }
        out = compare_site_geometries(project_id, pre["baseline_id"], pre["target_id"], base_geom, curr_geom, curr_note)
        tc = out.get("total_changes")
        uc = out.get("undeclared_count")
        summary = (
            out.get("reason")
            if out.get("comparison_status") in ("setup_required", "incompatible_calibration", "invalid_geometry")
            else f"Compared {pre['baseline_id']} → {pre['target_id']} ({out.get('comparison_status')}): {tc} change(s), {uc} undeclared."
        )
        return {**out, "evidence_ids": [c["element_id"] for c in out["changes"][:5]], "summary": summary}

    def detect_undeclared_changes() -> dict[str, Any]:
        pre = _inspect_project_preconditions(db, project_id, revision_id)
        if not pre["ok"]:
            return {
                "comparison_status": pre["status"],
                "undeclared_count": None,
                "undeclared_elements": [],
                "evidence_ids": [],
                "summary": pre["reason"],
            }
        diff = compare_site_geometries(project_id, pre["baseline_id"], pre["target_id"], base_geom, curr_geom, curr_note)
        if diff.get("comparison_status") in ("setup_required", "incompatible_calibration", "invalid_geometry"):
            return {
                "comparison_status": diff["comparison_status"],
                "undeclared_count": None,
                "undeclared_elements": [],
                "evidence_ids": [],
                "summary": diff.get("reason") or "Unable to detect undeclared changes due to incomplete evidence.",
            }
        names = [c["element_name"] for c in diff["changes"] if not c["declared"]]
        return {
            "comparison_status": diff["comparison_status"],
            "undeclared_count": diff["undeclared_count"],
            "undeclared_elements": names,
            "evidence_ids": [c["element_id"] for c in diff["changes"] if not c["declared"]],
            "summary": f"Undeclared modification(s): {', '.join(names)}." if names else "No undeclared geometric changes detected.",
        }

    def evaluate_pedestrian_connectivity() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][0]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Pedestrian connectivity: {dom['status']} — {dom['summary']}"}

    def evaluate_accessibility() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][1]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Accessibility: {dom['status']} — {dom['summary']}"}

    def evaluate_utility_impacts() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][2]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Public utilities: {dom['status']} — {dom['summary']}"}

    def evaluate_emergency_access() -> dict[str, Any]:
        dom = evaluate_community_impact(curr_geom, base_geom)["domains"][3]
        return {**dom, "evidence_ids": dom["affected_element_ids"], "summary": f"Emergency access: {dom['status']} — {dom['summary']}"}

    def trace_engineering_dependencies(element_id: str | None = None) -> dict[str, Any]:
        el = element_id or primary_dv_id
        refs = mg.documents_referencing(el)
        deps = mg.decisions_depending_on(el)
        sup = mg.superseded_documents()
        return {"element_id": el, "referencing_documents": len(refs), "dependent_decisions_and_conditions": len(deps), "superseded_documents": len(sup), "evidence_ids": [r["id"] for r in refs[:4]], "summary": f"Traced {el}: {len(refs)} doc(s), {len(deps)} dependent decision(s)/condition(s), {len(sup)} superseded doc(s)."}

    def inspect_reopening_history() -> dict[str, Any]:
        rows = db.execute("SELECT id, finding_key, verification_status, payload FROM v2_findings WHERE project_id=?", (project_id,)).fetchall()
        reopened = [{"finding_id": r[0], "finding_key": r[1], "status": r[2], "prior_count": len(json.loads(r[3] or "{}").get("prior_resolutions", []))} for r in rows if r[2] == "reopened" or json.loads(r[3] or "{}").get("prior_resolutions")]
        return {"reopened_findings": reopened, "evidence_ids": [r["finding_id"] for r in reopened], "summary": f"Found {len(reopened)} reopened finding(s) with preserved prior resolution history."}

    def review_latest_correspondence() -> dict[str, Any]:
        rows = db.execute("SELECT id, title, issuing_discipline, response_text, classification FROM v2_responses WHERE project_id=? ORDER BY created_at DESC LIMIT 5", (project_id,)).fetchall()
        return {"response_count": len(rows), "responses": [{"id": r[0], "title": r[1], "classification": r[4]} for r in rows], "evidence_ids": [r[0] for r in rows], "summary": f"Reviewed {len(rows)} latest authority/consultant response(s)."}

    def reassess_previous_decisions() -> dict[str, Any]:
        out = evaluate_conditions_for_revision(db, project_id, revision_id, curr_geom, persist=True)
        return {**out, "evidence_ids": [c["id"] for c in out["conditions"] if c["evidence_status"] != "supported_by_available_evidence"], "summary": f"Approval DNA: {out['reassessment_required_count']} require reassessment, {out['supported_count']} supported, {out['findings_reopened']} reopened."}

    def identify_missing_evidence() -> dict[str, Any]:
        imp = evaluate_community_impact(curr_geom, base_geom)
        missing_layers = sorted({m for d in imp["domains"] for m in d.get("missing_layers", [])})
        return {"missing_evidence": imp["missing_evidence"], "missing_layers": missing_layers, "evidence_ids": missing_layers, "summary": f"Identified {len(imp['missing_evidence'])} evidence gap(s) and {len(missing_layers)} missing geometry layer(s)."}

    def parse_design_request(request_text: str = "") -> dict[str, Any]:
        dv = curr_geom.get("driveway") or {}
        cur_x = float(dv.get("center_x_m", 9.0)) if isinstance(dv, dict) else 9.0
        cur_w = float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0
        parsed = parse_nl_request(request_text, cur_x, cur_w)
        return {**parsed, "evidence_ids": [], "summary": f"Parsed request: target x={parsed['requested_center_x_m']} m, width={parsed['requested_width_m']} m, mode={parsed['mode']}."}

    def rank_design_alternatives(
        requested_center_x: float | None = None,
        requested_width_m: float | None = None,
        num_candidates: int = 3,
        parameter_sources: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        dv = curr_geom.get("driveway") or {}
        fallback_x = float(dv.get("center_x_m", 17.0)) if isinstance(dv, dict) else 17.0
        fallback_w = float(dv.get("width_m", 6.0)) if isinstance(dv, dict) else 6.0
        req_x = float(requested_center_x) if requested_center_x is not None else fallback_x
        req_w = float(requested_width_m) if requested_width_m is not None else fallback_w
        res = generate_alternatives(curr_geom, requested_center_x=req_x, width_m=req_w, baseline_geom=base_geom, max_candidates=num_candidates)
        return {
            "feasible_count": res["feasible_count"],
            "frontage_status": res.get("frontage_status"),
            "requested_parameters": {"requested_center_x_m": req_x, "requested_width_m": req_w, "num_candidates": num_candidates},
            "parameter_sources": parameter_sources or {"requested_center_x_m": "active_driveway" if requested_center_x is None else "parsed_request", "requested_width_m": "active_driveway" if requested_width_m is None else "parsed_request"},
            "effective_parameters": {"requested_center_x_m": res["requested_center_x_m"], "requested_width_m": res["requested_width_m"]},
            "alternatives": res["alternatives"],
            "top_candidates": [a["label"] for a in res["alternatives"]],
            "explanation": res.get("explanation"),
            "evidence_ids": [a["id"] for a in res["alternatives"]],
            "summary": (
                f"Evaluated alternatives (target x={req_x:.1f} m, width={req_w:.1f} m): "
                f"{res['feasible_count']} feasible (status: {res.get('frontage_status')}). "
                f"Top: {', '.join(a['label'] for a in res['alternatives']) or 'none'}."
            ),
        }

    def verify_candidate_feasibility(candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        items = candidates or []
        results = []
        verified_count = 0
        for c in items:
            vr = verify_candidate_geometry_independently(curr_geom, c)
            if vr["verified_feasible"]:
                verified_count += 1
            results.append({"candidate_id": c.get("id"), "label": c.get("label"), **vr})
        return {
            "total_checked": len(items),
            "verified_feasible_count": verified_count,
            "verifications": results,
            "evidence_ids": [c.get("id") for c in items if c.get("id")],
            "summary": f"Independent verifier checked {len(items)} candidate(s): {verified_count} confirmed feasible.",
        }

    def create_coordination_task(finding_id: str | None, title: str, discipline: str, required_evidence: str, draft_request: str) -> dict[str, Any]:
        existing = db.execute("SELECT id FROM v2_tasks WHERE project_id=? AND finding_id IS ? AND title=?", (project_id, finding_id, title)).fetchone()
        if existing:
            return {"task_id": existing[0], "created": False, "evidence_ids": [existing[0]], "summary": f"Task already exists for {title}."}
        tid = f"TSK-{uuid.uuid4().hex[:8]}"
        ts = _now()
        db.execute(
            """INSERT INTO v2_tasks (id, project_id, finding_id, title, discipline, description, status, required_evidence, draft_request, assigned_role, linked_document_ids, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'awaiting_response', ?, ?, ?, '[]', ?, ?)""",
            (tid, project_id, finding_id, title, discipline, required_evidence, required_evidence, draft_request, f"{discipline} lead", ts, ts),
        )
        return {"task_id": tid, "created": True, "evidence_ids": [tid], "summary": f"Created coordination task {tid}."}

    def generate_impact_report() -> dict[str, Any]:
        imp = evaluate_community_impact(curr_geom, base_geom)
        idx = imp["transparent_comparison_index"]["value"]
        return {"revision_id": revision_id, "domain_statuses": {d["domain"]: d["status"] for d in imp["domains"]}, "disruption_index": idx, "evidence_ids": [], "summary": f"Impact report compiled (disruption index: {idx if idx is not None else 'unavailable — incomplete evidence'})."}

    return {
        "retrieve_project_documents": retrieve_project_documents,
        "retrieve_stored_entities": retrieve_stored_entities,
        "extract_conditions_from_documents": extract_conditions_from_documents,
        "compare_drawing_revisions": compare_drawing_revisions,
        "detect_undeclared_changes": detect_undeclared_changes,
        "evaluate_pedestrian_connectivity": evaluate_pedestrian_connectivity,
        "evaluate_accessibility": evaluate_accessibility,
        "evaluate_utility_impacts": evaluate_utility_impacts,
        "evaluate_emergency_access": evaluate_emergency_access,
        "trace_engineering_dependencies": trace_engineering_dependencies,
        "inspect_reopening_history": inspect_reopening_history,
        "review_latest_correspondence": review_latest_correspondence,
        "reassess_previous_decisions": reassess_previous_decisions,
        "identify_missing_evidence": identify_missing_evidence,
        "parse_design_request": parse_design_request,
        "rank_design_alternatives": rank_design_alternatives,
        "verify_candidate_feasibility": verify_candidate_feasibility,
        "create_coordination_task": create_coordination_task,
        "generate_impact_report": generate_impact_report,
    }


def _compute_investigation_evidence_fingerprint(db: sqlite3.Connection, project_id: str, revision_id: str) -> str:
    geom, note = _get_rev_geom(db, project_id, revision_id)
    doc_cnt = db.execute("SELECT COUNT(*) FROM v2_documents WHERE project_id=?", (project_id,)).fetchone()[0]
    resp_cnt = db.execute("SELECT COUNT(*) FROM v2_responses WHERE project_id=?", (project_id,)).fetchone()[0]
    cond_cnt = db.execute("SELECT COUNT(*) FROM v2_conditions WHERE project_id=?", (project_id,)).fetchone()[0]
    return compute_evidence_fingerprint({
        "project_id": project_id,
        "revision_id": revision_id,
        "geom": geom,
        "note": note,
        "doc_count": doc_cnt,
        "resp_count": resp_cnt,
        "cond_count": cond_cnt,
    })


def _collect_observed_numbers(steps: list[dict[str, Any]]) -> set[float]:
    import re as _re

    nums: set[float] = {2.0, 2.5, 4.5, 6.0}
    for s in steps:
        txt = f"{s.get('summary', '')} {json.dumps(s.get('observation') or {}, default=str)}"
        for m in _re.findall(r"\b\d+(?:\.\d+)?\b", txt):
            try:
                nums.add(float(m))
            except ValueError:
                pass
    return nums


def run_investigation(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    goal: str = "Investigate design changes, reassess Approval DNA conditions, evaluate societal impacts, and prepare coordination tasks.",
    toolbox_factory: Callable[[sqlite3.Connection, str, str], dict[str, Callable[..., dict[str, Any]]]] | None = None,
    use_multiturn_loop: bool = False,
    execution_mode: str | None = None,
    parent_run_id: str | None = None,
    prior_evidence_fingerprint: str | None = None,
    provider_override: str | None = None,
    max_model_calls: int | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run an adaptive, observation-dependent multi-objective investigation."""
    if execution_mode is not None:
        if execution_mode not in EXECUTION_MODES:
            raise ValueError(f"Unsupported execution_mode '{execution_mode}'. Must be one of {EXECUTION_MODES}.")
        requested_execution_mode = execution_mode
    elif use_multiturn_loop:
        requested_execution_mode = "model_assisted_multiturn"
    elif os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1":
        requested_execution_mode = "legacy_single_plan"
    else:
        requested_execution_mode = "offline_deterministic"

    # Server ceiling: client max_model_calls may reduce but NEVER increase the server limit.
    env_max_raw = os.environ.get("PLOTLINE_MAX_MODEL_CALLS", "").strip()
    if env_max_raw != "":
        server_max = max(0, int(env_max_raw))
    else:
        server_max = 16 if is_mock_llm_active() else 4
    eff_max_calls = server_max if max_model_calls is None else max(0, min(server_max, int(max_model_calls)))

    if requested_execution_mode == "offline_deterministic":
        policy_cm = provider_policy_scope(offline_only=True, model_assist_enabled=False, provider_override=provider_override, reason="explicit_offline_mode")
    elif provider_override is not None:
        policy_cm = provider_policy_scope(provider_override=provider_override, reason="request_provider_override")
    else:
        policy_cm = contextlib.nullcontext()

    with policy_cm, investigation_budget_scope(max_calls=eff_max_calls):
        return _run_investigation_inner(
            db,
            project_id,
            revision_id,
            goal=goal,
            toolbox_factory=toolbox_factory,
            requested_execution_mode=requested_execution_mode,
            parent_run_id=parent_run_id,
            prior_evidence_fingerprint=prior_evidence_fingerprint,
            progress_callback=progress_callback,
        )


def _run_investigation_inner(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    goal: str,
    toolbox_factory: Callable[[sqlite3.Connection, str, str], dict[str, Callable[..., dict[str, Any]]]] | None,
    requested_execution_mode: str,
    parent_run_id: str | None,
    prior_evidence_fingerprint: str | None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    started_at = _now()
    provider_info = get_provider_info()
    tools = (toolbox_factory or _build_toolbox)(db, project_id, revision_id)
    evidence_fp = _compute_investigation_evidence_fingerprint(db, project_id, revision_id)
    acquired_evidence = retrieve_grounded_evidence(db, project_id, revision_id, goal=goal, limit=8)

    # Optional model-assisted planning (strictly allowlisted, user intent preserved, semantic coverage enforced!)
    requested_objectives = decompose_goal(goal)
    model_proposed_objectives: list[str] = []
    accepted_objectives: list[str] = []
    missing_required_capabilities: list[str] = []
    dynamically_added_investigations: list[str] = []
    rejected_actions: list[dict[str, Any]] = []
    decision_timeline: list[dict[str, Any]] = []
    contradictory_evidence: list[str] = []
    confirmed_contradictions: list[dict[str, Any]] = []
    historical_contradictions: list[dict[str, Any]] = []
    proposed_discrepancies: list[dict[str, Any]] = []
    model_plan_used = False
    decision_actions: list[str] = []
    model_turns = 0
    model_calls_attempted = 0
    model_responses_succeeded = 0
    accepted_model_decisions = 0
    rejected_model_decisions = 0
    model_selected_tool_executions = 0
    model_selected_validated_tools = 0
    deterministic_tool_executions = 0
    deterministic_recovery_executions = 0
    model_decisions_after_observation = 0
    meaningful_plan_revisions = 0
    evidence_requests_created = 0
    evidence_requests_reused = 0
    final_model_synthesis_accepted = False
    seen_non_tool_actions: set[tuple[str, str]] = set()
    seen_evidence_req_keys: set[tuple[str, str, str]] = set()
    observed_metrics_by_property: dict[str, float] = {}
    observation_registry: dict[str, dict[str, Any]] = {}
    domain_statuses: dict[str, str] = {}
    observed_provenances: set[str] = set()
    had_model_fallback = False
    plan_version = 1
    total_tokens_used: dict[str, int] = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    has_token_usage = False
    inference_mode = "deterministic_fallback"
    execution_mode = "offline_deterministic"
    provider_status = provider_info["status"]
    fallback_reason: str | None = None
    llm_initial_tools: list[str] = []

    active_budget = get_active_budget()
    _rem_calls = active_budget.remaining_calls() if active_budget is not None else None
    budget_zero = _rem_calls is not None and _rem_calls <= 0
    provider_usable = (
        requested_execution_mode != "offline_deterministic"
        and not budget_zero
        and provider_info["status"] not in ("not_configured", "disabled")
        and (provider_info["status"] == "mock_available" or os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1")
    )
    multiturn_active = requested_execution_mode == "model_assisted_multiturn" and provider_usable

    if requested_execution_mode == "model_assisted_multiturn" and not provider_usable:
        execution_mode = "fallback_used"
        fallback_reason = "budget_exhausted" if budget_zero else (provider_info.get("disabled_reason") or f"Provider unavailable ({provider_info['status']}).")
        decision_timeline.append({"event": "model_unavailable", "rationale": fallback_reason, "source": "system", "timestamp": _now()})
    elif requested_execution_mode == "legacy_single_plan" and provider_usable:
        plan_res = plan_investigation_with_llm(goal, MODEL_CALLABLE_TOOL_NAMES)
        provider_status = plan_res.get("provider_status", provider_status)
        if plan_res.get("inference_provenance") and plan_res["inference_provenance"] != "none":
            observed_provenances.add(str(plan_res["inference_provenance"]))
        if plan_res.get("ok") and plan_res.get("model_plan_used"):
            model_proposed_objectives = list(plan_res["objectives"])
            llm_initial_tools = list(plan_res["selected_tools"])
            model_plan_used = True
            _plan_prov = str(plan_res.get("inference_provenance") or "none")
            if _plan_prov in ("validated_live_inference", "local_model"):
                inference_mode = "live_llm"
                execution_mode = "live_model_assisted"
            else:
                inference_mode = "mocked_llm"
                execution_mode = "mocked_model_assisted"
            plan_version += 1
            if plan_res.get("reasoning"):
                decision_timeline.append({"event": "goal_interpreted", "rationale": plan_res["reasoning"], "source": "model", "timestamp": _now()})
        else:
            fallback_reason = plan_res.get("fallback_reason")
            execution_mode = "fallback_used"
    elif not multiturn_active:
        decision_timeline.append({"event": "goal_interpreted", "rationale": f"Decomposed goal into objectives: {requested_objectives}.", "source": "deterministic", "timestamp": _now()})

    # Preserve ALL user-requested objectives; merge any extra valid model-proposed objectives
    for o in requested_objectives + [m for m in model_proposed_objectives if m not in requested_objectives]:
        if o == "full_investigation":
            for sub in OBJECTIVE_REGISTRY["full_investigation"]["expands_to"]:
                if sub not in accepted_objectives:
                    accepted_objectives.append(sub)
        elif o in OBJECTIVE_REGISTRY and o not in accepted_objectives:
            accepted_objectives.append(o)
    if not accepted_objectives:
        accepted_objectives = list(OBJECTIVE_REGISTRY["full_investigation"]["expands_to"])
    objectives = list(accepted_objectives)

    queue: list[tuple[str, dict[str, Any], str, str]] = []  # (tool, args, req_evidence, reason)
    seen_calls: set[tuple[str, str, str, str, str]] = set()
    cached_obs: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    executed_tools: set[str] = set()
    validated_tools: set[str] = set()
    steps: list[dict[str, Any]] = []
    execution_ledger: list[dict[str, Any]] = []
    repeated_failures = 0
    saw_insufficient = False
    saw_no_feasible = False
    saw_invalid_request = False
    saw_mandatory_failure = False
    inv_state: dict[str, Any] = {
        "parsed_design_params": None,
        "candidate_results": [],
        "raw_candidates": [],
        "verification_results": [],
        "objective_outcomes": {obj: "pending" for obj in accepted_objectives},
        "missing_evidence": [],
    }
    stopping_reason = "goal_satisfied"
    findings_created = 0
    findings_reopened = 0
    tasks_created = 0

    def _op_key(tool_name: str, args: dict[str, Any]) -> tuple[str, str, str, str, str]:
        return (tool_name, json.dumps(args, sort_keys=True, default=str), project_id, revision_id, evidence_fp)

    def enqueue(tool_name: str, args: dict[str, Any], req_ev: str, reason: str) -> bool:
        sig = _op_key(tool_name, args)
        if any(_op_key(q[0], q[1]) == sig for q in queue) or sig in seen_calls:
            return False
        queue.append((tool_name, args, req_ev, reason))
        return True

    def _enqueue_for_objective(obj: str, reason_prefix: str) -> list[str]:
        added: list[str] = []
        spec = OBJECTIVE_REGISTRY.get(obj, {})
        for req_t in spec.get("required_tools", []):
            if req_t in validated_tools:
                continue
            if req_t == "parse_design_request":
                if enqueue(req_t, {"request_text": goal}, "Structured position/width", f"{reason_prefix}: {obj}"):
                    added.append(req_t)
            elif req_t == "rank_design_alternatives":
                continue
            else:
                if enqueue(req_t, {}, f"Evidence for {obj}", f"{reason_prefix}: {obj}"):
                    added.append(req_t)
        return added

    def _execute_tool_step(tool_name: str, args: dict[str, Any], req_ev: str, reason_for_action: str, source: str = "deterministic") -> tuple[dict[str, Any] | None, bool]:
        """Single shared production tool execution pipeline used by BOTH model loop and deterministic queue."""
        nonlocal acquired_evidence, repeated_failures, saw_insufficient, saw_no_feasible, saw_invalid_request
        nonlocal saw_mandatory_failure, stopping_reason, findings_created, findings_reopened, plan_version

        if tool_name not in tools:
            rejected_actions.append({"action": "call_tool", "tool": tool_name, "reason": "unknown_tool"})
            return None, False
        if source == "model" and tool_name not in MODEL_CALLABLE_TOOL_SET:
            rejected_actions.append({
                "action": "call_tool",
                "tool": tool_name,
                "reason": "prohibited_side_effect_tool",
            })
            return None, False
        sig = _op_key(tool_name, args)
        if sig in seen_calls:
            rejected_actions.append({"action": "call_tool", "tool": tool_name, "reason": "duplicate_call_prevented"})
            return cached_obs.get(sig), True
        if len(steps) >= MAX_TOOL_EXECUTIONS:
            stopping_reason = "step_budget_exhausted"
            return None, False
        if (time.perf_counter() - t_start) > MAX_DURATION_S:
            stopping_reason = "time_budget_exhausted"
            return None, False
        seen_calls.add(sig)
        if progress_callback is not None:
            progress_callback({"type": "tool_started", "tool": tool_name, "source": source})

        assoc_objs = _objectives_for_tool(tool_name, accepted_objectives)
        is_mandatory = len(assoc_objs) > 0
        retry_history: list[str] = []
        retry_count = 0
        out: dict[str, Any] = {}
        exec_status = "succeeded"
        schema_valid = False
        schema_err: str | None = None
        obs_status = "applicable_observation"
        ev_sufficient = True
        satisfies_req = False
        failure_reason: str | None = None

        max_attempts = 1 + (MAX_TRANSIENT_RETRIES_PER_TOOL if is_mandatory else 0)
        for attempt in range(max_attempts):
            try:
                out = tools[tool_name](**args)
                exec_status = "succeeded"
                repeated_failures = 0
                break
            except Exception as exc:
                exec_status = "failed"
                failure_reason = f"{type(exc).__name__}: {exc}"
                if attempt + 1 < max_attempts and not isinstance(exc, ValueError):
                    retry_count += 1
                    retry_history.append(f"attempt_{attempt + 1}:{failure_reason}")
                    continue
                repeated_failures += 1
                break

        ev_ids: list[Any] = []
        if exec_status == "succeeded":
            schema_valid, schema_err = _validate_tool_output(tool_name, out, project_id=project_id, revision_id=revision_id)
            if not schema_valid:
                obs_status = "malformed_output"
                ev_sufficient = False
                satisfies_req = False
                failure_reason = schema_err
                summary_text = f"Tool '{tool_name}' returned malformed output ({schema_err})."
                if is_mandatory:
                    saw_mandatory_failure = True
            else:
                summary_text = out.get("summary") or f"Executed {tool_name}."
                ev_ids = out.get("evidence_ids", [])
                satisfies_req = True
                validated_tools.add(tool_name)
                cached_obs[sig] = out

                if tool_name == "retrieve_project_documents" and isinstance(out.get("evidence_items"), list):
                    acquired_evidence = out["evidence_items"]

                # Record authoritative property-bound measurements & observation IDs from validated production observations
                def _record_obs(dom: str, el_id: str, prop: str, val: float, unit: str, st: str | None) -> None:
                    oid = f"OBS-{len(observation_registry) + 1}"
                    observation_registry[oid] = {
                        "observation_id": oid,
                        "tool": tool_name,
                        "domain": dom,
                        "element_id": el_id,
                        "property": prop,
                        "value": val,
                        "unit": unit,
                        "status": st or "observed",
                        "project_id": project_id,
                        "revision_id": revision_id,
                    }

                _m = out.get("metrics") if isinstance(out.get("metrics"), dict) else {}
                _st = out.get("status") if isinstance(out.get("status"), str) else None
                if tool_name == "evaluate_accessibility":
                    if _st:
                        domain_statuses["accessibility"] = _st
                    if isinstance(_m.get("available_width_m"), (int, float)) and not isinstance(_m.get("available_width_m"), bool):
                        _w = float(_m["available_width_m"])
                        observed_metrics_by_property["accessible_route.available_width_m"] = _w
                        observed_metrics_by_property["pedestrian_route.width_m"] = _w
                        _record_obs("accessibility", "accessible_route_branch", "accessible_route.available_width_m", _w, "m", _st)
                        _record_obs("accessibility", "pedestrian_route_main", "pedestrian_route.width_m", _w, "m", _st)
                elif tool_name == "evaluate_emergency_access":
                    if _st:
                        domain_statuses["emergency_access"] = _st
                    if isinstance(_m.get("corridor_overlap_sqm"), (int, float)) and not isinstance(_m.get("corridor_overlap_sqm"), bool):
                        _ov = float(_m["corridor_overlap_sqm"])
                        observed_metrics_by_property["emergency_corridor.overlap_sqm"] = _ov
                        _record_obs("emergency_access", "emergency_corridor", "emergency_corridor.overlap_sqm", _ov, "sqm", _st)
                elif tool_name == "evaluate_utility_impacts":
                    if _st:
                        domain_statuses["utilities_water"] = _st
                        domain_statuses["utilities_electrical"] = _st
                    for _uk, _prop, _dom, _el in (
                        ("water_corridor_overlap_sqm", "water_corridor.overlap_sqm", "utilities_water", "water_corridor"),
                        ("electrical_corridor_overlap_sqm", "electrical_corridor.overlap_sqm", "utilities_electrical", "electrical_corridor"),
                    ):
                        if isinstance(_m.get(_uk), (int, float)) and not isinstance(_m.get(_uk), bool):
                            _uv = float(_m[_uk])
                            observed_metrics_by_property[_prop] = _uv
                            _record_obs(_dom, _el, _prop, _uv, "sqm", _st)
                elif tool_name == "evaluate_pedestrian_connectivity":
                    if _st:
                        domain_statuses["pedestrian_connectivity"] = _st
                    if isinstance(_m.get("estimated_detour_m"), (int, float)) and not isinstance(_m.get("estimated_detour_m"), bool):
                        _dv = float(_m["estimated_detour_m"])
                        observed_metrics_by_property["pedestrian.estimated_detour_m"] = _dv
                        _record_obs("pedestrian_connectivity", "pedestrian_route_main", "pedestrian.estimated_detour_m", _dv, "m", _st)

                if tool_name == "parse_design_request":
                    v_status = out.get("validation_status", "valid")
                    inv_state["parsed_design_params"] = {
                        "requested_center_x_m": out.get("requested_center_x_m"),
                        "raw_requested_center_x": out.get("raw_requested_center_x"),
                        "requested_width_m": out.get("requested_width_m"),
                        "effective_width_m": out.get("effective_width_m"),
                        "raw_requested_width": out.get("raw_requested_width"),
                        "raw_requested_unit": out.get("raw_requested_unit"),
                        "normalised_requested_width_m": out.get("normalised_requested_width_m"),
                        "width_status": out.get("width_status"),
                        "center_explicit": out.get("center_explicit", False),
                        "width_explicit": out.get("width_explicit", False),
                        "num_candidates": out.get("num_candidates"),
                        "validation_status": v_status,
                        "validation_errors": out.get("validation_errors") or [],
                    }
                    if v_status != "valid":
                        obs_status = "invalid_request"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_invalid_request = True
                        failure_reason = "; ".join(out.get("validation_errors") or ["Invalid design request parameters."])
                        summary_text = f"Invalid design request parameters: {failure_reason}"
                    else:
                        param_sources = {
                            "requested_center_x_m": "parsed_user_goal" if out.get("center_explicit") else "active_driveway",
                            "requested_width_m": "parsed_user_goal" if out.get("width_explicit") else "active_driveway",
                            "num_candidates": "parsed_user_goal",
                        }
                        enqueue(
                            "rank_design_alternatives",
                            {
                                "requested_center_x": out.get("requested_center_x_m"),
                                "requested_width_m": out.get("requested_width_m"),
                                "num_candidates": out.get("num_candidates") or 3,
                                "parameter_sources": param_sources,
                            },
                            "Frontage geometry & hard constraints",
                            "Pass parsed goal parameters into alternative ranking",
                        )

                elif tool_name == "rank_design_alternatives":
                    alts = out.get("alternatives") or []
                    inv_state["candidate_results"] = [a.get("label") for a in alts]
                    fst = out.get("frontage_status")
                    if fst in ("missing", "invalid_geometry", "provisional_incomplete_evidence", "manual_frontage_selection_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("explanation") or f"Frontage status: {fst}")
                        enqueue("identify_missing_evidence", {}, "Missing site/constraint layers", f"Alternative ranking blocked ({fst})")
                    elif out.get("feasible_count", 0) == 0:
                        obs_status = "infeasible"
                        saw_no_feasible = True
                    else:
                        enqueue("verify_candidate_feasibility", {"candidates": alts}, "Independent polygon containment & corridor checks", "Verify ranked candidate footprints independently")

                elif tool_name == "verify_candidate_feasibility":
                    inv_state["verification_results"] = out.get("verifications") or []
                    if out.get("verified_feasible_count", 0) <= 0:
                        obs_status = "infeasible"
                        saw_no_feasible = True

                elif tool_name in ("compare_drawing_revisions", "detect_undeclared_changes"):
                    cst = out.get("comparison_status")
                    if cst in ("setup_required", "incompatible_calibration", "invalid_geometry"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Comparison status: {cst}")
                    elif tool_name == "detect_undeclared_changes" and (out.get("undeclared_count") or 0) > 0:
                        plan_version += 1
                        enqueue("reassess_previous_decisions", {}, "Affected Approval DNA conditions", "Undeclared change observed — trigger reassessment")

                elif tool_name == "evaluate_pedestrian_connectivity":
                    st = out.get("status")
                    if st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Pedestrian connectivity status: {st}")
                        enqueue("identify_missing_evidence", {}, "Missing pedestrian network layers", "Pedestrian connectivity evidence incomplete")

                elif tool_name == "evaluate_utility_impacts":
                    st = out.get("status")
                    if st in ("potential_impact_review_required", "confirmed_geometric_inconsistency"):
                        enqueue("trace_engineering_dependencies", {}, "Utility decision & drawing links", "Utility overlap observed — trace dependencies")
                        enqueue("identify_missing_evidence", {}, "Subsurface invert depth records", "Utility overlap observed — check missing depth evidence")
                    elif st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        enqueue("identify_missing_evidence", {}, "Missing utility layers", "Utility evidence incomplete")

                elif tool_name == "evaluate_accessibility":
                    st = out.get("status")
                    if st in ("confirmed_geometric_inconsistency", "potential_impact_review_required"):
                        enqueue("reassess_previous_decisions", {}, "Accessibility Approval DNA conditions", "Accessibility disruption observed — reassess conditions")
                    elif st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True
                        inv_state["missing_evidence"].append(out.get("summary") or f"Accessibility status: {st}")

                elif tool_name == "evaluate_emergency_access":
                    st = out.get("status")
                    if st in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required"):
                        obs_status = "blocked_missing_evidence"
                        ev_sufficient = False
                        satisfies_req = False
                        saw_insufficient = True

                elif tool_name == "reassess_previous_decisions":
                    findings_created += int(out.get("findings_created", 0))
                    findings_reopened += int(out.get("findings_reopened", 0))
                    if out.get("insufficient_evidence_count", 0) > 0:
                        saw_insufficient = True

                executed_tools.add(tool_name)
        else:
            obs_status = "tool_error"
            ev_sufficient = False
            satisfies_req = False
            summary_text = f"Tool failed: {failure_reason}"
            if is_mandatory:
                saw_mandatory_failure = True
            if repeated_failures >= MAX_REPEATED_FAILURES:
                stopping_reason = "tool_failure"

        execution_ledger.append({
            "tool": tool_name,
            "associated_objectives": assoc_objs,
            "mandatory": is_mandatory,
            "prerequisites_met": True,
            "execution_status": exec_status,
            "schema_valid": schema_valid,
            "observation_status": obs_status,
            "evidence_sufficient": ev_sufficient,
            "failure_reason": failure_reason,
            "retry_count": retry_count,
            "retry_history": retry_history,
            "evidence_ids": ev_ids,
            "satisfies_requirement": satisfies_req,
            "feasible_count": out.get("feasible_count") if isinstance(out, dict) and tool_name == "rank_design_alternatives" else None,
        })

        logged_args = (
            {"candidate_count": len(args.get("candidates") or []), "candidate_ids": [c.get("id") for c in (args.get("candidates") or [])]}
            if tool_name == "verify_candidate_feasibility"
            else args
        )
        logged_obs = out if tool_name == "parse_design_request" and isinstance(out, dict) else {}
        next_action = queue[0][0] if queue else "synthesize_conclusion"
        steps.append({
            "step": len(steps) + 1,
            "goal": goal,
            "parsed_objectives": objectives,
            "required_evidence": req_ev,
            "selected_tool": tool_name,
            "tool": tool_name,
            "source": source,
            "validated_arguments": logged_args,
            "observation": logged_obs,
            "observable_action": f"Invoke {tool_name} to inspect {req_ev.lower()}.",
            "reason_for_next_action": reason_for_action,
            "expected_output_type": "structured_engineering_dict",
            "execution_status": exec_status,
            "observation_status": obs_status,
            "evidence_ids": ev_ids,
            "remaining_objectives": [q[0] for q in queue],
            "summary": summary_text,
            "next_action": next_action,
            "timestamp": _now(),
        })
        decision_timeline.append({"event": "tool_executed", "tool": tool_name, "rationale": reason_for_action, "summary": summary_text, "source": source, "timestamp": _now()})
        if progress_callback is not None:
            progress_callback({"type": "tool_completed", "tool": tool_name, "source": source,
                               "execution_status": exec_status, "observation_status": obs_status,
                               "summary": summary_text, "evidence_ids": ev_ids})
        return (out if exec_status == "succeeded" else None), False

    # Seed queue or run multi-turn model loop using the EXACT SAME `_execute_tool_step` pipeline!
    if multiturn_active:
        recent_obs_for_llm: list[dict[str, Any]] = []
        reg_summary = [{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]} for t in MODEL_CALLABLE_TOOL_REGISTRY]
        unproductive_turns = 0
        while model_turns < MAX_MODEL_DECISION_TURNS:
            if (time.perf_counter() - t_start) > MAX_DURATION_S or len(steps) >= MAX_TOOL_EXECUTIONS:
                break
            if active_budget is not None and active_budget.remaining_calls() <= 0:
                had_model_fallback = True
                fallback_reason = fallback_reason or "budget_exhausted"
                decision_timeline.append({"event": "budget_exhausted", "rationale": "Stopped model loop because investigation budget is exhausted.", "source": "system", "timestamp": _now()})
                break
            remaining = active_budget.remaining_calls() if active_budget else None
            # Preserve one request for synthesis, including when corrections or retries are needed.
            reserve = int(remaining is not None and (remaining > 1 or model_selected_validated_tools > 0))
            if remaining == 1 and reserve:
                decision_timeline.append({"event":"reserved_synthesis","source":"system","timestamp":_now(),
                                          "rationale":"Complete mandatory checks locally before final interpretation."})
                break
            cur_elig_reqs = _collect_eligible_evidence_requirements(
                db, project_id, revision_id, inv_state, steps, accepted_objectives, domain_statuses, observation_registry
            )
            state_snap = {
                "project_id": project_id,
                "revision_id": revision_id,
                "plan_version": plan_version,
                "accepted_objectives": accepted_objectives,
                "executed_tools": sorted(executed_tools),
                "validated_tools": sorted(validated_tools),
                "queued_tools": [q[0] for q in queue],
                "eligible_evidence_requirements": [
                    {
                        "requirement_id": r["requirement_id"],
                        "discipline": r["discipline"],
                        "canonical_title": r["canonical_title"],
                        "required_evidence_type": r["required_evidence_type"],
                        "reason": r["reason"],
                        "source_observation_id": r["source_observation_id"],
                        "source_finding_id": r["source_finding_id"],
                    }
                    for r in cur_elig_reqs
                ],
            }
            decision_scope = (investigation_budget_scope(max_calls=remaining-reserve)
                              if reserve else contextlib.nullcontext())
            with decision_scope:
                dec_res = decide_next_agent_action(
                    goal,
                    state_snap,
                    reg_summary,
                    recent_obs_for_llm,
                    MODEL_CALLABLE_TOOL_NAMES,
                    max_corrections=MAX_OUTPUT_CORRECTIONS,
                )
            model_turns += 1
            if dec_res.get("inference_attempted"):
                model_calls_attempted += 1
            if dec_res.get("inference_provenance") and dec_res["inference_provenance"] != "none":
                observed_provenances.add(str(dec_res["inference_provenance"]))
            provider_status = dec_res.get("provider_status", provider_status)
            tu = dec_res.get("token_usage")
            if isinstance(tu, dict):
                has_token_usage = True
                for tk in ("input_tokens", "output_tokens", "total_tokens"):
                    if isinstance(tu.get(tk), int):
                        total_tokens_used[tk] += tu[tk]
            if not dec_res.get("ok") or not dec_res.get("decision"):
                had_model_fallback = True
                fallback_reason = dec_res.get("fallback_reason")
                decision_timeline.append({"event": "model_fallback", "rationale": f"Deterministic recovery: {fallback_reason}", "source": "system", "timestamp": _now()})
                break

            model_responses_succeeded += 1
            if len(validated_tools) > 0:
                model_decisions_after_observation += 1
            dec = dec_res["decision"]
            action = dec["action"]
            decision_actions.append(action)
            rationale = dec.get("rationale") or ""

            if action == "finish_investigation":
                accepted_model_decisions += 1
                decision_timeline.append({"event": "model_finish_requested", "rationale": rationale, "source": "model", "timestamp": _now()})
                break
            if action == "revise_plan":
                plan_key = (action, json.dumps(sorted(dec.get("plan_update") or []), separators=(",", ":")))
                if plan_key in seen_non_tool_actions:
                    rejected_model_decisions += 1
                    rejected_actions.append({"action": action, "reason": "duplicate_plan_revision"})
                    unproductive_turns += 1
                else:
                    seen_non_tool_actions.add(plan_key)
                    added_any = False
                    for tname in (dec.get("plan_update") or []):
                        if tname not in tools:
                            rejected_actions.append({"action": action, "tool": tname, "reason": "unknown_tool"})
                        elif tname not in MODEL_CALLABLE_TOOL_SET:
                            rejected_actions.append({"action": action, "tool": tname, "reason": "prohibited_side_effect_tool"})
                        elif enqueue(tname, {}, "Model-revised investigation step", rationale):
                            dynamically_added_investigations.append(tname)
                            added_any = True
                    if added_any:
                        plan_version += 1
                        meaningful_plan_revisions += 1
                        accepted_model_decisions += 1
                        unproductive_turns = 0
                        decision_timeline.append({"event": "plan_revised", "plan_version": plan_version, "rationale": rationale, "source": "model", "timestamp": _now()})
                    else:
                        rejected_model_decisions += 1
                        unproductive_turns += 1
            elif action == "request_evidence":
                req_id = (dec.get("requirement_id") or "").strip()
                eligible_map = {r["requirement_id"]: r for r in cur_elig_reqs}
                matched_req = eligible_map.get(req_id) if req_id else None
                if not req_id:
                    rejected_model_decisions += 1
                    rejected_actions.append({
                        "action": action,
                        "reason": "missing_requirement_id",
                        "detail": "request_evidence requires an explicit requirement_id from state.eligible_evidence_requirements.",
                    })
                    unproductive_turns += 1
                    decision_timeline.append({
                        "event": "evidence_request_rejected",
                        "rationale": "Rejected evidence request without an eligible server-owned requirement_id.",
                        "source": "system",
                        "timestamp": _now(),
                    })
                    recent_obs_for_llm.append({
                        "event": "evidence_request_rejected",
                        "reason": "missing_requirement_id",
                    })
                elif matched_req is None:
                    rejected_model_decisions += 1
                    rejected_actions.append({
                        "action": action,
                        "requirement_id": req_id,
                        "reason": "ineligible_evidence_request",
                    })
                    unproductive_turns += 1
                    decision_timeline.append({
                        "event": "evidence_request_rejected",
                        "rationale": f"Rejected unsupported requirement_id '{req_id}'.",
                        "source": "system",
                        "timestamp": _now(),
                    })
                    recent_obs_for_llm.append({
                        "event": "evidence_request_rejected",
                        "reason": "ineligible_evidence_request",
                        "requirement_id": req_id,
                    })
                elif matched_req.get("project_id") != project_id or matched_req.get("revision_id") != revision_id:
                    rejected_model_decisions += 1
                    rejected_actions.append({
                        "action": action,
                        "requirement_id": req_id,
                        "reason": "requirement_scope_mismatch",
                    })
                    unproductive_turns += 1
                elif matched_req.get("lifecycle_status") == "satisfied":
                    rejected_model_decisions += 1
                    rejected_actions.append({
                        "action": action,
                        "requirement_id": req_id,
                        "reason": "already_satisfied_requirement",
                    })
                    unproductive_turns += 1
                else:
                    req_key = (matched_req["requirement_id"], project_id, revision_id)
                    if req_key in seen_evidence_req_keys:
                        evidence_requests_reused += 1
                        rejected_model_decisions += 1
                        rejected_actions.append({
                            "action": action,
                            "requirement_id": matched_req["requirement_id"],
                            "reason": "duplicate_evidence_request",
                        })
                        unproductive_turns += 1
                    else:
                        seen_evidence_req_keys.add(req_key)
                        # Persist ONLY canonical server-controlled task fields — never untrusted model prose!
                        t_res = tools["create_coordination_task"](
                            finding_id=matched_req.get("source_finding_id"),
                            title=matched_req["canonical_title"],
                            discipline=matched_req["discipline"],
                            required_evidence=matched_req["canonical_required_evidence"],
                            draft_request=matched_req["canonical_request"],
                        )
                        if t_res.get("created"):
                            evidence_requests_created += 1
                            tasks_created += 1
                        else:
                            evidence_requests_reused += 1
                        accepted_model_decisions += 1
                        unproductive_turns += 1
                        decision_timeline.append({
                            "event": "evidence_requested",
                            "requirement_id": matched_req["requirement_id"],
                            "task_id": t_res.get("task_id"),
                            "rationale": matched_req["canonical_title"],
                            "source": "model",
                            "timestamp": _now(),
                        })
                        recent_obs_for_llm.append({
                            "event": "evidence_requested",
                            "requirement_id": matched_req["requirement_id"],
                            "task_id": t_res.get("task_id"),
                        })
            elif action == "identify_contradiction":
                ev_ids_raw = [str(x).strip() for x in (dec.get("contradiction_evidence_ids") or []) if str(x).strip()]
                ev_reg_now = {e["evidence_id"]: e for e in acquired_evidence if e.get("evidence_id")}
                c_res = verify_evidence_contradiction(
                    ev_ids_raw,
                    project_id=project_id,
                    active_revision_id=revision_id,
                    observation_registry=observation_registry,
                    evidence_registry=ev_reg_now,
                )
                c_status = c_res["status"]
                if c_status == "confirmed_contradiction" and c_res.get("record"):
                    rec = c_res["record"]
                    accepted_model_decisions += 1
                    confirmed_contradictions.append(rec)
                    # Server-owned deterministic explanation ONLY — never model contradiction_note or rationale!
                    contradictory_evidence.append(rec["deterministic_explanation"])
                    decision_timeline.append({
                        "event": "contradiction_confirmed",
                        "contradiction_id": rec["contradiction_id"],
                        "evidence_ids": rec["evidence_ids"],
                        "rationale": rec["deterministic_explanation"],
                        "source": "deterministic",
                        "timestamp": _now(),
                    })
                    recent_obs_for_llm.append({
                        "event": "contradiction_confirmed",
                        "contradiction_id": rec["contradiction_id"],
                        "evidence_ids": rec["evidence_ids"],
                    })
                elif c_status == "historical_contradiction":
                    accepted_model_decisions += 1
                    historical_contradictions.append({
                        "status": "historical_contradiction",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "shared_subject": c_res.get("shared_subject"),
                        "reason": c_res.get("reason"),
                    })
                    rejected_actions.append({
                        "action": action,
                        "contradiction_evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "reason": "historical_contradiction",
                        "detail": c_res.get("reason"),
                    })
                    decision_timeline.append({
                        "event": "historical_contradiction_recorded",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "rationale": c_res.get("reason"),
                        "source": "deterministic",
                        "timestamp": _now(),
                    })
                    recent_obs_for_llm.append({
                        "event": "historical_contradiction_recorded",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "detail": "Historical conflict does not mutate active revision authoritative assessment.",
                    })
                elif c_status == "proposed_discrepancy":
                    accepted_model_decisions += 1
                    proposed_discrepancies.append({
                        "status": "proposed_requires_human_review",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "shared_subject": c_res.get("shared_subject"),
                        "reason": c_res.get("reason"),
                    })
                    decision_timeline.append({
                        "event": "discrepancy_proposed",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "rationale": c_res.get("reason"),
                        "source": "model",
                        "timestamp": _now(),
                    })
                    recent_obs_for_llm.append({
                        "event": "discrepancy_proposed",
                        "evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "detail": "Recorded as human-review proposal; authoritative assessment unchanged.",
                    })
                else:
                    rejected_model_decisions += 1
                    rej_reason = "unsupported_contradiction_claim" if c_status == "insufficient_evidence" else c_status
                    rejected_actions.append({
                        "action": action,
                        "contradiction_evidence_ids": list(dict.fromkeys(ev_ids_raw)),
                        "reason": rej_reason,
                        "detail": c_res.get("reason"),
                    })
                    unproductive_turns += 1
                    recent_obs_for_llm.append({
                        "event": "contradiction_rejected",
                        "reason": rej_reason,
                        "detail": c_res.get("reason"),
                    })
            elif action in ("propose_alternative", "prepare_coordination"):
                target_tool = "parse_design_request" if action == "propose_alternative" else "identify_missing_evidence"
                t_args = {"request_text": goal} if target_tool == "parse_design_request" else {}
                act_key = (action, target_tool)
                if act_key in seen_non_tool_actions:
                    rejected_model_decisions += 1
                    rejected_actions.append({"action": action, "reason": "duplicate_action"})
                    unproductive_turns += 1
                else:
                    seen_non_tool_actions.add(act_key)
                    accepted_model_decisions += 1
                    enqueue(target_tool, t_args, f"Model action {action}", rationale)
                    decision_timeline.append({"event": action, "rationale": rationale, "source": "model", "timestamp": _now()})
            elif action == "call_tool":
                tname = dec.get("tool_name")
                targs = dec.get("tool_args") if isinstance(dec.get("tool_args"), dict) else {}
                if not tname or tname not in tools:
                    rejected_model_decisions += 1
                    rejected_actions.append({"action": action, "tool": tname, "reason": "unknown_tool"})
                    recent_obs_for_llm.append({"tool": tname, "status": "rejected", "reason": "unknown_tool"})
                    unproductive_turns += 1
                elif tname not in MODEL_CALLABLE_TOOL_SET:
                    rejected_model_decisions += 1
                    rejected_actions.append({"action": action, "tool": tname, "reason": "prohibited_side_effect_tool"})
                    recent_obs_for_llm.append({"tool": tname, "status": "rejected", "reason": "prohibited_side_effect_tool", "detail": "Direct model execution of side-effecting tools is prohibited."})
                    unproductive_turns += 1
                elif "project_id" in targs and targs["project_id"] != project_id:
                    rejected_model_decisions += 1
                    rejected_actions.append({"action": action, "tool": tname, "reason": "cross_project_denied"})
                    recent_obs_for_llm.append({"tool": tname, "status": "rejected", "reason": "cross_project_denied"})
                    unproductive_turns += 1
                else:
                    safe_args = {k: v for k, v in targs.items() if k != "project_id"}
                    if tname == "parse_design_request" and "request_text" not in safe_args:
                        safe_args["request_text"] = goal
                    out_m, is_dup = _execute_tool_step(tname, safe_args, "Model-selected tool evidence", rationale, source="model")
                    if is_dup:
                        rejected_model_decisions += 1
                        unproductive_turns += 1
                        recent_obs_for_llm.append({"tool": tname, "status": "duplicate_rejected", "reason": "duplicate_call_prevented", "cached_summary": (out_m or {}).get("summary")})
                    else:
                        accepted_model_decisions += 1
                        model_selected_tool_executions += 1
                        if tname in validated_tools:
                            model_selected_validated_tools += 1
                        unproductive_turns = 0
                        recent_obs_for_llm.append({
                            "tool": tname,
                            "status": (out_m or {}).get("status") or (out_m or {}).get("comparison_status") or "ok",
                            "summary": (out_m or {}).get("summary") or "",
                        })
            if unproductive_turns >= 3:
                decision_timeline.append({"event": "unproductive_loop_stopped", "rationale": "Stopped model loop after 3 consecutive duplicate or unproductive actions.", "source": "system", "timestamp": _now()})
                break

        # Enforce all mandatory capabilities that were not yet successfully validated
        for obj in accepted_objectives:
            for req_t in OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", []):
                if req_t not in validated_tools:
                    if req_t not in missing_required_capabilities:
                        missing_required_capabilities.append(req_t)
                    added = _enqueue_for_objective(obj, "Mandatory capability enforced after model turns")
                    dynamically_added_investigations.extend(added)

    elif llm_initial_tools:
        for tname in llm_initial_tools:
            if tname == "parse_design_request":
                enqueue(tname, {"request_text": goal}, "Structured position/width", "LLM-selected planning step")
            elif tname in ("rank_design_alternatives", "verify_candidate_feasibility"):
                continue
            else:
                enqueue(tname, {}, "Validated tool evidence", "LLM-selected planning step")
        proposed_set = set(llm_initial_tools)
        for obj in accepted_objectives:
            for req_t in OBJECTIVE_REGISTRY.get(obj, {}).get("required_tools", []):
                if req_t not in proposed_set and req_t not in missing_required_capabilities:
                    missing_required_capabilities.append(req_t)
            added = _enqueue_for_objective(obj, "Missing mandatory capability added for objective")
            dynamically_added_investigations.extend(added)
    else:
        if "full_investigation" in requested_objectives:
            enqueue("retrieve_project_documents", {}, "Connected document pack", "Baseline project context")
        for obj in accepted_objectives:
            _enqueue_for_objective(obj, "Requested objective")
        if "full_investigation" in requested_objectives:
            enqueue("reassess_previous_decisions", {}, "Approval DNA conditions", "Reassess affected conditions")
            enqueue("generate_impact_report", {}, "Consolidated impact summary", "Summarize societal impact")

    while queue:
        if len(steps) >= MAX_STEPS:
            stopping_reason = "step_budget_exhausted"
            break
        if (time.perf_counter() - t_start) > MAX_DURATION_S:
            stopping_reason = "time_budget_exhausted"
            break
        tool_name, args, req_ev, reason_for_action = queue.pop(0)
        _execute_tool_step(tool_name, args, req_ev, reason_for_action, source="deterministic")
        deterministic_tool_executions += 1
        if multiturn_active:
            deterministic_recovery_executions += 1
        if stopping_reason == "tool_failure":
            break

    # Authoritative trusted provenance resolution (NEVER label mocked/unverified/simulated runs as live!)
    if "mocked_adapter" in observed_provenances or (multiturn_active and is_mock_llm_active()):
        run_provenance = "mocked_adapter"
    elif "simulated_http_transport" in observed_provenances:
        run_provenance = "simulated_http_transport"
    elif "external_http_unverified" in observed_provenances:
        run_provenance = "external_http_unverified"
    elif "validated_live_inference" in observed_provenances:
        run_provenance = "validated_live_inference"
    elif "local_model" in observed_provenances:
        run_provenance = "local_model"
    else:
        run_provenance = "none"

    # Honest execution_mode & model_plan_used provenance for multi-turn runs
    if multiturn_active:
        if model_selected_validated_tools >= 1:
            model_plan_used = True
            if run_provenance in ("validated_live_inference", "local_model"):
                inference_mode = "live_llm"
                execution_mode = "hybrid" if (had_model_fallback or deterministic_recovery_executions > 0) else "live_model_assisted"
            elif run_provenance in ("external_http_unverified", "simulated_http_transport"):
                inference_mode = "unverified_http"
                execution_mode = "mocked_hybrid" if (had_model_fallback or deterministic_recovery_executions > 0) else "mocked_model_assisted"
            else:
                inference_mode = "mocked_llm"
                execution_mode = "mocked_hybrid" if (had_model_fallback or deterministic_recovery_executions > 0) else "mocked_model_assisted"
        else:
            model_plan_used = False
            inference_mode = "deterministic_fallback"
            if deterministic_recovery_executions > 0 or had_model_fallback:
                execution_mode = "deterministic_recovery"
            else:
                execution_mode = "fallback_used"

    # Central objective completion evaluation (ALL mandatory tools must satisfy contracts!)
    _recompute_objective_outcomes(accepted_objectives, execution_ledger, inv_state)
    completed_objectives = [o for o, st in inv_state["objective_outcomes"].items() if st == "satisfied"]
    unresolved_objectives = {o: st for o, st in inv_state["objective_outcomes"].items() if st != "satisfied"}

    if stopping_reason == "goal_satisfied":
        if saw_invalid_request or any(st == "invalid_request" for st in unresolved_objectives.values()):
            stopping_reason = "invalid_request_parameters"
        elif saw_mandatory_failure or any(st == "failed" for st in unresolved_objectives.values()):
            stopping_reason = "tool_failure"
        elif saw_insufficient or any(st in ("blocked_missing_evidence", "blocked_invalid_geometry") for st in unresolved_objectives.values()):
            stopping_reason = "insufficient_evidence"
        elif saw_no_feasible or any(st == "infeasible" for st in unresolved_objectives.values()):
            stopping_reason = "no_feasible_alternative"
        elif unresolved_objectives:
            stopping_reason = "partially_satisfied"

    if stopping_reason == "invalid_request_parameters":
        run_status = "failed"
    elif stopping_reason == "tool_failure":
        run_status = "partially_completed" if completed_objectives else "failed"
    elif stopping_reason == "insufficient_evidence":
        run_status = "awaiting_evidence"
    elif stopping_reason in ("partially_satisfied", "step_budget_exhausted", "time_budget_exhausted"):
        run_status = "partially_completed"
    else:
        run_status = "completed"

    # Idempotent coordination task creation for relevant open/reopened findings
    if any(o in objectives for o in ("full_investigation", "comparison", "utility", "accessibility")):
        open_rows = db.execute(
            "SELECT id, payload FROM v2_findings WHERE project_id=? AND verification_status IN ('reassessment_required', 'reopened', 'awaiting_corrected_document')",
            (project_id,),
        ).fetchall()
        for fid, payload_raw in open_rows[:3]:
            fdata = json.loads(payload_raw)
            disc = fdata.get("discipline", "")
            if "full_investigation" not in requested_objectives and "comparison" not in objectives:
                allow = ("utility" in objectives and "util" in disc) or ("accessibility" in objectives and disc == "accessibility")
                if not allow:
                    continue
            draft_res = draft_clarification_message(fdata, fdata.get("recommended_action", ""))
            t_out = tools["create_coordination_task"](
                finding_id=fid,
                title=f"Coordinate {fdata.get('condition_id') or fdata.get('element_affected')}",
                discipline=disc or "coordination",
                required_evidence=fdata.get("recommended_action", ""),
                draft_request=draft_res["draft"],
            )
            if t_out.get("created"):
                tasks_created += 1

    run_id = f"RUN-{uuid.uuid4().hex[:8]}"
    completed_at = _now()
    summary = (
        f"Objectives {objectives} ({len(completed_objectives)}/{len(objectives)} satisfied) for {revision_id or 'uninitialized project'}: "
        f"{len(steps)} step(s), {findings_reopened} reopened, {tasks_created} new task(s). Stop: {stopping_reason}."
    )

    # Build grounded final_assessment: authoritative deterministic outcome ALWAYS owned by backend!
    known_revs = {r[0] for r in db.execute("SELECT revision_code FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall() if r[0]}
    superseded_ids = {e["evidence_id"] for e in acquired_evidence if e.get("applicability") == "superseded"}
    allowed_ev_ids = {e["evidence_id"] for e in acquired_evidence if e.get("evidence_id")}
    evidence_registry = {e["evidence_id"]: e for e in acquired_evidence if e.get("evidence_id")}
    observed_nums = _collect_observed_numbers(steps)
    auth_assessment = build_authoritative_assessment(
        revision_id=revision_id,
        stopping_reason=stopping_reason,
        objective_outcomes=inv_state["objective_outcomes"],
        observation_registry=observation_registry,
        domain_statuses=domain_statuses,
        missing_evidence=inv_state["missing_evidence"],
        contradictory_evidence=contradictory_evidence,
        alternatives=inv_state["candidate_results"],
    )

    final_assessment: dict[str, Any]
    synthesis_fallback_reason: str | None = None
    synth_usable = (
        model_plan_used
        and provider_info["status"] not in ("not_configured", "disabled")
        and (provider_info["status"] == "mock_available" or os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") == "1")
    )
    if synth_usable:
        final_elig_reqs = _collect_eligible_evidence_requirements(
            db, project_id, revision_id, inv_state, steps, accepted_objectives, domain_statuses, observation_registry
        )
        elig_req_ids = {r["requirement_id"] for r in final_elig_reqs}
        avail_alt_ids = {str(a) for a in (inv_state.get("candidate_results") or []) if a}
        miss_geom_present = bool(inv_state.get("missing_evidence")) or any(
            str(st) in ("insufficient_evidence", "partially_assessed", "invalid_geometry")
            for st in domain_statuses.values()
        )
        pending_corr_present = any(
            e.get("source_type") == "correspondence" and e.get("classification") in ("conditional_response", "insufficient_response", "manual_review_required")
            for e in acquired_evidence
        )
        vert_unverified_present = any(
            o.get("property") in ("water_corridor.overlap_sqm", "electrical_corridor.overlap_sqm")
            and isinstance(o.get("value"), (int, float))
            and float(o["value"]) > 0
            for o in observation_registry.values()
        )
        syn_res = synthesize_investigation_with_llm(
            goal,
            {
                "project_id": project_id,
                "revision_id": revision_id,
                "stopping_reason": stopping_reason,
                "objective_outcomes": inv_state["objective_outcomes"],
                "domain_statuses": domain_statuses,
                "observations": list(observation_registry.values()),
                "eligible_requirement_ids": sorted(elig_req_ids),
                "available_alternative_ids": sorted(avail_alt_ids),
            },
            acquired_evidence,
            [{"tool": s.get("tool"), "summary": s.get("summary")} for s in steps],
        )
        if syn_res.get("inference_provenance") and syn_res["inference_provenance"] != "none":
            observed_provenances.add(str(syn_res["inference_provenance"]))
            if "mocked_adapter" in observed_provenances and run_provenance in ("validated_live_inference", "local_model"):
                run_provenance = "mocked_adapter"
        if isinstance(syn_res.get("token_usage"), dict):
            has_token_usage = True
            for tk in ("input_tokens", "output_tokens", "total_tokens"):
                if isinstance(syn_res["token_usage"].get(tk), int):
                    total_tokens_used[tk] += syn_res["token_usage"][tk]
        if syn_res.get("ok") and syn_res.get("synthesis"):
            g_ok, g_viols = validate_grounded_synthesis(
                syn_res["synthesis"],
                allowed_evidence_ids=allowed_ev_ids,
                active_revision_id=revision_id,
                observed_numbers=observed_nums,
                superseded_ids=superseded_ids,
                known_revisions=known_revs,
                observed_metrics_by_property=observed_metrics_by_property,
                project_id=project_id,
                observation_registry=observation_registry,
                domain_statuses=domain_statuses,
                evidence_registry=evidence_registry,
                require_grounded_anchors=True,
                require_structured_interpretation=True,
                eligible_requirement_ids=elig_req_ids,
                available_alternative_ids=avail_alt_ids,
                missing_geometry_present=miss_geom_present,
                pending_correspondence_present=pending_corr_present,
                vertical_clearance_unverified_present=vert_unverified_present,
            )
            if g_ok:
                final_model_synthesis_accepted = True
                syn_data = syn_res["synthesis"]
                det_base = build_deterministic_synthesis(
                    goal=goal, revision_id=revision_id, stopping_reason=stopping_reason,
                    objective_outcomes=inv_state["objective_outcomes"], steps=steps,
                    evidence_items=acquired_evidence, missing_evidence=inv_state["missing_evidence"],
                    contradictory_evidence=contradictory_evidence, alternatives=inv_state["candidate_results"],
                    tasks_created=tasks_created, fallback_reason=None,
                    observation_registry=observation_registry, domain_statuses=domain_statuses,
                    grounding_status="verified_model_grounded",
                )
                # Server deterministically renders the validated model interpretation (zero raw model prose!).
                rendered_interp = render_verified_model_interpretation(
                    syn_data.get("interpretations") or [],
                    observation_registry,
                    evidence_registry,
                )
                final_assessment = {
                    **det_base,
                    "model_interpretation": {
                        **rendered_interp,
                        "prioritised_observations": syn_data.get("prioritised_observations") or [],
                        "structured_claims": syn_data.get("structured_claims") or [],
                    },
                    "confirmed_contradictions": confirmed_contradictions,
                    "proposed_discrepancies": proposed_discrepancies,
                    "supporting_citations": syn_data.get("supporting_citations") or det_base["supporting_citations"],
                    "structured_claims": syn_data.get("structured_claims") or [],
                    "grounding_status": "verified_model_grounded",
                    "synthesis_source": "model_grounded",
                    "fallback_reason": None,
                }
            else:
                synthesis_fallback_reason = f"grounding_validation_failed:{','.join(g_viols[:4])}"
                final_assessment = build_deterministic_synthesis(
                    goal=goal, revision_id=revision_id, stopping_reason=stopping_reason,
                    objective_outcomes=inv_state["objective_outcomes"], steps=steps,
                    evidence_items=acquired_evidence, missing_evidence=inv_state["missing_evidence"],
                    contradictory_evidence=contradictory_evidence, alternatives=inv_state["candidate_results"],
                    tasks_created=tasks_created, fallback_reason=synthesis_fallback_reason,
                    observation_registry=observation_registry, domain_statuses=domain_statuses,
                    grounding_status="deterministic_fallback",
                )
        else:
            synthesis_fallback_reason = syn_res.get("fallback_reason")
            final_assessment = build_deterministic_synthesis(
                goal=goal, revision_id=revision_id, stopping_reason=stopping_reason,
                objective_outcomes=inv_state["objective_outcomes"], steps=steps,
                evidence_items=acquired_evidence, missing_evidence=inv_state["missing_evidence"],
                contradictory_evidence=contradictory_evidence, alternatives=inv_state["candidate_results"],
                tasks_created=tasks_created, fallback_reason=synthesis_fallback_reason,
                observation_registry=observation_registry, domain_statuses=domain_statuses,
                grounding_status="deterministic_fallback",
            )
    else:
        final_assessment = build_deterministic_synthesis(
            goal=goal, revision_id=revision_id, stopping_reason=stopping_reason,
            objective_outcomes=inv_state["objective_outcomes"], steps=steps,
            evidence_items=acquired_evidence, missing_evidence=inv_state["missing_evidence"],
            contradictory_evidence=contradictory_evidence, alternatives=inv_state["candidate_results"],
            tasks_created=tasks_created, fallback_reason=fallback_reason,
            observation_registry=observation_registry, domain_statuses=domain_statuses,
        )

    inv_state.update({
        "run_id": run_id,
        "project_id": project_id,
        "revision_id": revision_id,
        "evidence_fingerprint": evidence_fp,
        "original_goal": goal,
        "interpreted_objectives": objectives,
        "mandatory_objectives": accepted_objectives,
        "completed_objectives": completed_objectives,
        "unresolved_objectives": unresolved_objectives,
        "current_plan": [s.get("tool") for s in steps],
        "plan_version": plan_version,
        "executed_tools": sorted(executed_tools),
        "acquired_evidence": acquired_evidence,
        "contradictory_evidence": contradictory_evidence,
        "confirmed_contradictions": confirmed_contradictions,
        "historical_contradictions": historical_contradictions,
        "proposed_discrepancies": proposed_discrepancies,
        "rejected_actions": rejected_actions,
        "observed_impacts": [s["summary"] for s in steps if s.get("tool", "").startswith("evaluate_")],
        "candidate_alternatives": inv_state["candidate_results"],
        "generated_tasks": tasks_created,
        "stopping_reason": stopping_reason,
        "execution_mode": execution_mode,
        "provider_status": provider_status,
        "budget_usage": {
            "model_turns": model_turns,
            "max_model_turns": MAX_MODEL_DECISION_TURNS,
            "tool_executions": len(steps),
            "max_tool_executions": MAX_TOOL_EXECUTIONS,
            "elapsed_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
            "token_usage": total_tokens_used if has_token_usage else None,
            "estimated_cost_usd": None,
        },
        "decision_timeline": decision_timeline,
        "timestamps": {"started_at": started_at, "completed_at": completed_at},
    })

    payload = {
        "id": run_id,
        "project_id": project_id,
        "goal": goal,
        "intent": "+".join(objectives),
        "parsed_objectives": objectives,
        "requested_objectives": requested_objectives,
        "model_proposed_objectives": model_proposed_objectives,
        "accepted_objectives": accepted_objectives,
        "missing_required_capabilities": missing_required_capabilities,
        "dynamically_added_investigations": dynamically_added_investigations,
        "objective_outcomes": inv_state["objective_outcomes"],
        "completed_objectives": completed_objectives,
        "unresolved_objectives": unresolved_objectives,
        "execution_ledger": execution_ledger,
        "revision_id": revision_id,
        "evidence_fingerprint": evidence_fp,
        "resumed_from_run_id": parent_run_id,
        "prior_evidence_fingerprint": prior_evidence_fingerprint,
        "evidence_changed": (prior_evidence_fingerprint is not None and prior_evidence_fingerprint != evidence_fp),
        "status": run_status,
        "stopping_reason": stopping_reason,
        "inference_mode": inference_mode,
        "inference_provenance": run_provenance,
        "requested_execution_mode": requested_execution_mode,
        "execution_mode": execution_mode,
        "model_plan_used": model_plan_used,
        "model_turns": model_turns,
        "model_calls_attempted": model_calls_attempted,
        "model_responses_succeeded": model_responses_succeeded,
        "accepted_model_decisions": accepted_model_decisions,
        "rejected_model_decisions": rejected_model_decisions,
        "model_selected_tool_executions": model_selected_tool_executions,
        "model_selected_validated_tools": model_selected_validated_tools,
        "deterministic_tool_executions": deterministic_tool_executions,
        "deterministic_recovery_executions": deterministic_recovery_executions,
        "model_decisions_after_observation": model_decisions_after_observation,
        "meaningful_plan_revisions": meaningful_plan_revisions,
        "evidence_requests_created": evidence_requests_created,
        "evidence_requests_reused": evidence_requests_reused,
        "final_model_synthesis_accepted": final_model_synthesis_accepted,
        "observed_metrics_by_property": observed_metrics_by_property,
        "observation_registry": observation_registry,
        "domain_statuses": domain_statuses,
        "plan_version": plan_version,
        "fallback_reason": fallback_reason or synthesis_fallback_reason,
        "provider": provider_info["provider"],
        "provider_status": provider_status,
        "token_usage": total_tokens_used if has_token_usage else None,
        "steps": steps,
        "decision_timeline": decision_timeline,
        "acquired_evidence": acquired_evidence,
        "rejected_actions": rejected_actions,
        "confirmed_contradictions": confirmed_contradictions,
        "historical_contradictions": historical_contradictions,
        "proposed_discrepancies": proposed_discrepancies,
        "invocation_ledger": (active_budget.invocation_ledger if active_budget is not None else []),
        "budget_snapshot": (active_budget.snapshot() if active_budget is not None else None),
        "investigation_trace": {
            "investigation_id": run_id,
            "project_id": project_id,
            "revision_id": revision_id,
            "goal": goal,
            "requested_provider": (
                active_budget.invocation_ledger[0].get("requested_provider")
                if (active_budget is not None and active_budget.invocation_ledger)
                else provider_info["provider"]
            ),
            "actual_provider": (
                active_budget.invocation_ledger[-1].get("actual_provider")
                if (active_budget is not None and active_budget.invocation_ledger)
                else provider_info["provider"]
            ),
            "model": (
                active_budget.invocation_ledger[-1].get("model")
                if (active_budget is not None and active_budget.invocation_ledger)
                else provider_info.get("model")
            ),
            "requested_execution_mode": requested_execution_mode,
            "actual_execution_mode": execution_mode,
            "actual_http_attempts": (active_budget.snapshot()["actual_http_attempts"] if active_budget is not None else 0),
            "successful_generation_count": (active_budget.snapshot()["successful_generation_count"] if active_budget is not None else 0),
            "model_call_count": (len(active_budget.invocation_ledger) if active_budget is not None else model_calls_attempted),
            "remaining_calls": (active_budget.remaining_calls() if active_budget is not None else None),
            "token_usage": (
                {
                    "input_tokens": active_budget.snapshot()["input_tokens"],
                    "output_tokens": active_budget.snapshot()["output_tokens"],
                    "total_tokens": active_budget.snapshot()["total_tokens"],
                }
                if (active_budget is not None and active_budget.has_actual_usage)
                else (total_tokens_used if has_token_usage else None)
            ),
            "duration_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
            "grounding_status": final_assessment.get("grounding_status"),
            "final_synthesis_accepted": final_model_synthesis_accepted,
            "synthesis_calls": active_budget.snapshot()["synthesis_calls"] if active_budget else 0,
            "synthesis_reason": synthesis_fallback_reason or (
                "no_validated_model_tool" if multiturn_active and not model_plan_used else
                "synthesis_unavailable" if not synth_usable else None
            ),
            "decision_calls": active_budget.snapshot()["decision_calls"] if active_budget else 0,
            "correction_calls": active_budget.snapshot()["correction_calls"] if active_budget else 0,
            "decision_actions": decision_actions,
            "stopping_reason": stopping_reason,
            "fallback_reason": fallback_reason or synthesis_fallback_reason,
        },
        "final_assessment": final_assessment,
        "summary": summary,
        "findings_created": findings_created,
        "findings_reopened": findings_reopened,
        "tasks_created": tasks_created,
        "investigation_state": inv_state,
        "available_tools": MODEL_CALLABLE_TOOL_NAMES,
        "started_at": started_at,
        "completed_at": completed_at,
    }
    db.execute(
        """INSERT INTO v2_agent_runs (id, project_id, goal, revision_id, status, inference_mode, provider, payload, started_at, completed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (run_id, project_id, goal, revision_id, run_status, inference_mode, provider_info["provider"], json.dumps(payload), started_at, completed_at),
    )
    db.execute(
        """INSERT INTO v2_audit_events (id, project_id, event_type, actor, detail, metadata, created_at)
           VALUES (?, ?, 'agent_investigation', 'plotline_agent', ?, ?, ?)""",
        (uuid.uuid4().hex, project_id, summary, json.dumps({"run_id": run_id, "objectives": objectives, "revision_id": revision_id, "resumed_from_run_id": parent_run_id}), completed_at),
    )
    return payload


def resume_investigation(
    db: sqlite3.Connection,
    project_id: str,
    run_id: str,
    use_multiturn_loop: bool = False,
    execution_mode: str | None = None,
    provider_override: str | None = None,
    max_model_calls: int | None = None,
) -> dict[str, Any]:
    """Resume a prior investigation as a linked continuation run, revalidating changed evidence/revisions."""
    row = db.execute(
        "SELECT revision_id, goal, payload FROM v2_agent_runs WHERE project_id=? AND id=?",
        (project_id, run_id),
    ).fetchone()
    if not row:
        raise ValueError(f"Agent run '{run_id}' not found in project '{project_id}'.")
    prior_rev_id, prior_goal, prior_raw = row
    prior_payload = json.loads(prior_raw or "{}")
    prior_fp = prior_payload.get("evidence_fingerprint") or ""
    eff_mode = execution_mode or prior_payload.get("requested_execution_mode")
    proj = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    active_rev_id = (proj[0] or "") if proj else prior_rev_id

    cont = run_investigation(
        db,
        project_id,
        active_rev_id,
        prior_goal,
        use_multiturn_loop=use_multiturn_loop,
        execution_mode=eff_mode,
        parent_run_id=run_id,
        prior_evidence_fingerprint=prior_fp,
        provider_override=provider_override,
        max_model_calls=max_model_calls,
    )
    cont["revision_changed"] = (active_rev_id or "") != (prior_rev_id or "")
    cont["prior_revision_id"] = prior_rev_id
    db.execute("UPDATE v2_agent_runs SET payload=? WHERE project_id=? AND id=?", (json.dumps(cont), project_id, cont["id"]))
    return cont
