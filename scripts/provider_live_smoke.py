"""Unified opt-in live provider smoke harness (Groq, Gemini & NVIDIA, synthetic data only).

Modes:
  Mode A (default): Single Investigation Smoke — verifies the 7 single-run dimensions
    (leaving observation_dependent_behaviour honestly 'unverified').
  Mode B (--paired-adaptation): Paired Adaptation Verification — runs identical goal/policy/model
    against Case C (complete geometry) vs Case D (missing accessible route geometry) with no
    scenario IDs or expected-tool hints leaked into prompts.

Running without --authorize-live performs ZERO outbound network requests, ZERO inference,
and ZERO external model discovery.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent import run_investigation  # noqa: E402
from backend.agent_eval import M13B_EVAL_SCENARIOS, prepare_m13b_scenario_db  # noqa: E402
from backend.ai_provider import (  # noqa: E402
    discover_gemini_models,
    _invoke_llm,
    provider_policy_scope,
    get_provider_info,
    investigation_budget_scope,
    live_inference_scope,
)
from backend.migrations import migrate  # noqa: E402
from backend.synthetic_project import PROJECT_ID  # noqa: E402

PAIRED_ADAPTATION_GOAL = "Check wheelchair accessibility and pedestrian connectivity."


def evaluate_live_smoke_dimensions(inv: dict, *, max_calls: int = 4) -> dict:
    """Mode A: Positive verification across single-run dimensions (never fakes counterfactual adaptation)."""
    fa = inv.get("final_assessment") or {}
    trace = inv.get("investigation_trace") or {}
    prov_st = str(inv.get("provider_status") or "").strip().lower()
    prov_tag = str(inv.get("inference_provenance") or "").strip()
    steps = inv.get("steps") or []
    valid_steps = [
        s for s in steps
        if s.get("execution_status") == "succeeded" and s.get("observation_status") not in ("tool_error", "malformed_output")
    ]
    obj_outcomes = inv.get("objective_outcomes") or {}
    unres_objs = inv.get("unresolved_objectives") or {}
    has_calls_counter = "actual_http_attempts" in trace and isinstance(trace.get("actual_http_attempts"), int)
    http_attempts = trace.get("actual_http_attempts") if has_calls_counter else None

    dims = {
        "provider_authenticated": {
            "status": "passed" if prov_st in ("inference_succeeded", "available") else "failed",
            "evidence": prov_st or None,
            "reason": None if prov_st in ("inference_succeeded", "available") else f"Non-authenticated status '{prov_st or 'missing'}'.",
        },
        "genuine_inference_provenance": {
            "status": "passed" if prov_tag == "validated_live_inference" else "failed",
            "evidence": prov_tag or None,
            "reason": None if prov_tag == "validated_live_inference" else f"Provenance '{prov_tag or 'none'}' is not validated_live_inference.",
        },
        "structured_output_valid": {
            "status": "passed" if bool(inv.get("final_model_synthesis_accepted")) else "failed",
            "evidence": bool(inv.get("final_model_synthesis_accepted")),
            "reason": None if inv.get("final_model_synthesis_accepted") else "Model structured synthesis not accepted.",
        },
        "real_tool_execution": {
            "status": "passed" if len(valid_steps) >= 1 else "failed",
            "evidence": len(valid_steps),
            "reason": None if len(valid_steps) >= 1 else "No successfully validated production tool executions.",
        },
        "observation_dependent_behaviour": {
            "status": "unverified",
            "evidence": int(inv.get("model_decisions_after_observation") or 0),
            "reason": "Single run cannot prove counterfactual observation-dependent adaptation; run with --paired-adaptation.",
        },
        "grounding_correctness": {
            "status": "passed" if fa.get("grounding_status") == "verified_model_grounded" else "failed",
            "evidence": fa.get("grounding_status"),
            "reason": None if fa.get("grounding_status") == "verified_model_grounded" else f"Grounding status '{fa.get('grounding_status')}'.",
        },
        "objective_completion": {
            "status": "passed" if (bool(obj_outcomes) and len(unres_objs) == 0 and all(v == "satisfied" for v in obj_outcomes.values()) and inv.get("stopping_reason") == "goal_satisfied") else "failed",
            "evidence": {"objective_outcomes": obj_outcomes, "stopping_reason": inv.get("stopping_reason")},
            "reason": None if (bool(obj_outcomes) and len(unres_objs) == 0 and all(v == "satisfied" for v in obj_outcomes.values()) and inv.get("stopping_reason") == "goal_satisfied") else "Objectives incomplete or unresolved.",
        },
        "budget_compliance": {
            "status": "passed" if (has_calls_counter and http_attempts is not None and http_attempts <= max_calls) else "failed",
            "evidence": {"actual_http_attempts": http_attempts, "max_calls": max_calls},
            "reason": None if (has_calls_counter and http_attempts is not None and http_attempts <= max_calls) else "Missing or exceeded budget telemetry.",
        },
    }
    single_run_keys = [k for k in dims if k != "observation_dependent_behaviour"]
    single_run_passed = all(dims[k]["status"] == "passed" for k in single_run_keys)
    return {
        "dimensions": dims,
        "single_run_passed": single_run_passed,
        "adaptive_behaviour_verified": False,
        "full_agent_verification_passed": False,
        "overall_passed": single_run_passed,
    }


RELEVANT_ADAPTIVE_ACTIONS = frozenset({
    "request_evidence",
    "revise_plan",
    "propose_alternative",
    "identify_contradiction",
})

RELEVANT_ENGINEERING_TOOLS = frozenset({
    "evaluate_utility_impacts",
    "evaluate_accessibility",
    "evaluate_pedestrian_connectivity",
    "evaluate_emergency_access",
    "generate_design_alternatives",
    "inspect_design_changes",
    "reassess_previous_decisions",
    "retrieve_project_evidence",
    "inspect_correspondence",
})

_NON_ADAPTIVE_STOPPING_REASONS = frozenset({
    "budget_exhausted",
    "provider_failure",
    "provider_error",
    "rate_limited",
    "timeout",
})

_NON_ADAPTIVE_PROVIDER_STATUSES = frozenset({
    "inference_failed",
    "rate_limited",
    "budget_exhausted",
    "authentication_error",
    "disabled",
    "not_configured",
})


def _extract_post_obs_model_decisions(run: dict) -> tuple[bool, list[dict]]:
    """Extract accepted model-originated decisions occurring after a validated tool observation.

    Returns (has_decision_records, post_observation_relevant_decisions).
    """
    raw = run.get("model_decisions")
    if not isinstance(raw, list):
        inv_state = run.get("investigation_state") or {}
        raw = inv_state.get("decision_timeline") if isinstance(inv_state.get("decision_timeline"), list) else run.get("decision_timeline")
    if not isinstance(raw, list) or len(raw) == 0:
        return False, []

    model_entries = [
        e for e in raw
        if isinstance(e, dict) and str(e.get("source") or "").strip().lower() == "model"
    ]
    if not model_entries:
        return False, []

    seen_observation = False
    post_obs_relevant: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        src = str(entry.get("source") or "").strip().lower()
        ev = str(entry.get("event") or "").strip().lower()
        action = str(entry.get("action") or "").strip().lower()
        if src in ("tool", "observation", "deterministic") and ev in ("tool_observation", "observation_recorded", "tool_executed", "step_completed"):
            seen_observation = True
            continue
        if src != "model":
            continue
        if entry.get("rejected") is True or entry.get("accepted") is False:
            continue

        obs_ids = entry.get("observation_ids") or entry.get("supporting_observation_ids") or []
        ev_ids = entry.get("evidence_ids") or entry.get("supporting_evidence_ids") or []
        has_obs_flag = entry.get("after_observation")
        if has_obs_flag is False:
            is_after_obs = False
        elif has_obs_flag is True or (isinstance(obs_ids, list) and len(obs_ids) > 0) or seen_observation:
            is_after_obs = True
        else:
            is_after_obs = False

        if not is_after_obs:
            continue

        # Normalize signature — ignore timestamps, IDs, descriptions, and irrelevant tools.
        sig: tuple | None = None
        if action == "request_evidence":
            req_id = str(entry.get("requirement_id") or "").strip()
            if req_id:
                sig = ("request_evidence", req_id)
        elif action == "call_tool":
            tool_name = str(entry.get("tool_name") or entry.get("tool") or "").strip()
            if tool_name in RELEVANT_ENGINEERING_TOOLS:
                sig = ("call_tool", tool_name)
        elif action == "revise_plan":
            raw_tools = entry.get("added_tools") or entry.get("plan_update") or []
            rel_tools = tuple(sorted(str(t).strip() for t in raw_tools if str(t).strip() in RELEVANT_ENGINEERING_TOOLS))
            if rel_tools:
                sig = ("revise_plan", rel_tools)
        elif action in ("propose_alternative", "identify_contradiction"):
            sig = (action,)
        elif ev in RELEVANT_ADAPTIVE_ACTIONS:
            req_id = str(entry.get("requirement_id") or "").strip()
            sig = (ev, req_id) if req_id else (ev,)

        if sig is not None:
            post_obs_relevant.append({
                "signature": sig,
                "action": action or ev,
                "tool_name": entry.get("tool_name") or entry.get("tool"),
                "requirement_id": entry.get("requirement_id"),
                "observation_ids": list(obs_ids) if isinstance(obs_ids, list) else [],
                "evidence_ids": list(ev_ids) if isinstance(ev_ids, list) else [],
            })

    return True, post_obs_relevant


def evaluate_paired_adaptation(run_complete: dict, run_missing: dict, *, max_calls: int = 4) -> dict:
    """Mode B: Strict counterfactual comparison across complete (Case C) vs missing-route (Case D) geometry.

    NEVER grants adaptation credit for deterministic-only differences (stopping_reason, objective_outcomes,
    missing_evidence count, timestamps, descriptions, provider failure, budget exhaustion, or irrelevant tools).
    """
    eval_c = evaluate_live_smoke_dimensions(run_complete, max_calls=max_calls)
    eval_d = evaluate_live_smoke_dimensions(run_missing, max_calls=max_calls)

    d_dims = eval_d["dimensions"]
    d_non_obj_ok = all(
        d_dims[k]["status"] == "passed"
        for k in ("provider_authenticated", "genuine_inference_provenance", "structured_output_valid", "real_tool_execution", "grounding_correctness", "budget_compliance")
    )
    c_ok = bool(eval_c["single_run_passed"])

    # Precondition comparability checks (goal, provider, model, policy)
    precond_failures: list[str] = []
    for field in ("goal", "provider", "model", "requested_execution_mode"):
        vc = run_complete.get(field)
        vd = run_missing.get(field)
        if vc is not None and vd is not None:
            if str(vc).strip().lower() != str(vd).strip().lower():
                precond_failures.append(f"incomparable_{field}:{vc}!={vd}")
    for lbl, r in (("complete", run_complete), ("missing", run_missing)):
        sr = str(r.get("stopping_reason") or "").strip().lower()
        ps = str(r.get("provider_status") or "").strip().lower()
        if sr in _NON_ADAPTIVE_STOPPING_REASONS:
            precond_failures.append(f"{lbl}_non_adaptive_stop:{sr}")
        if ps in _NON_ADAPTIVE_PROVIDER_STATUSES:
            precond_failures.append(f"{lbl}_provider_status:{ps}")

    has_rec_c, decs_c = _extract_post_obs_model_decisions(run_complete)
    has_rec_d, decs_d = _extract_post_obs_model_decisions(run_missing)
    sigs_c = {d["signature"] for d in decs_c}
    sigs_d = {d["signature"] for d in decs_d}
    only_in_complete = sorted(sigs_c - sigs_d)
    only_in_missing = sorted(sigs_d - sigs_c)
    model_decision_diverged = bool(has_rec_c and has_rec_d and sigs_c and sigs_d and (only_in_complete or only_in_missing))

    obs_decisions_ok = (
        int(run_complete.get("model_decisions_after_observation") or 0) >= 1
        and int(run_missing.get("model_decisions_after_observation") or 0) >= 1
    )

    divergence_reasons: list[str] = []
    if precond_failures:
        status = "failed"
        reason = ";".join(precond_failures)
    elif not has_rec_c or not has_rec_d:
        status = "unverified"
        reason = "missing_model_decision_records"
    elif not (c_ok and d_non_obj_ok):
        status = "failed"
        reason = "single_run_dimension_failed"
    elif not obs_decisions_ok:
        status = "unverified"
        reason = "insufficient_post_observation_model_decisions"
    elif not model_decision_diverged:
        status = "unverified"
        reason = "no_contrasting_relevant_post_observation_model_decisions"
    else:
        status = "passed"
        reason = None
        if only_in_missing:
            divergence_reasons.append(f"model_decisions_only_in_missing:{only_in_missing}")
        if only_in_complete:
            divergence_reasons.append(f"model_decisions_only_in_complete:{only_in_complete}")

    adaptive_ok = status == "passed"
    full_ok = bool(c_ok and d_non_obj_ok and adaptive_ok)
    return {
        "status": status,
        "reason": reason,
        "case_complete": eval_c,
        "case_missing": eval_d,
        "single_run_passed": c_ok,
        "adaptive_behaviour_verified": adaptive_ok,
        "full_agent_verification_passed": full_ok,
        "overall_passed": full_ok,
        "divergence_evidence": {
            "has_model_decision_records_complete": has_rec_c,
            "has_model_decision_records_missing": has_rec_d,
            "model_decision_diverged": model_decision_diverged,
            "contrasting_decisions_complete": [list(s) for s in only_in_complete],
            "contrasting_decisions_missing": [list(s) for s in only_in_missing],
            "supporting_observation_ids_complete": sorted({oid for d in decs_c for oid in d["observation_ids"]}),
            "supporting_observation_ids_missing": sorted({oid for d in decs_d for oid in d["observation_ids"]}),
            "precondition_failures": precond_failures,
            "model_decisions_after_observation_complete": int(run_complete.get("model_decisions_after_observation") or 0),
            "model_decisions_after_observation_missing": int(run_missing.get("model_decisions_after_observation") or 0),
            "reasons": divergence_reasons,
        },
    }


def initial_nvidia_validation(max_calls: int = 15) -> dict:
    """One shared ceiling across a probe, production investigation, and paired adaptation.
    All project data are freshly constructed synthetic fixtures, never user uploads.
    A failed probe or single-run quality check stops subsequent generation.
    """
    ceiling = min(15, max(0, max_calls))
    report = {"provider": "nvidia", "max_external_calls": ceiling, "phases": {}, "full_agent_verification_passed": False}

    def run_scenario(sid: str, goal: str | None, limit: int):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with closing(sqlite3.connect(folder / "isolated.sqlite3")) as conn:
                migrate(conn)
                sc = prepare_m13b_scenario_db(conn, folder, sid)
                if not sc["preconditions_verified"]:
                    raise RuntimeError("Synthetic scenario precondition failed")
                with investigation_budget_scope(max_calls=limit):
                    return run_investigation(conn, PROJECT_ID, sc["revision_id"], goal or sc["goal"],
                        execution_mode="model_assisted_multiturn", provider_override="nvidia",
                        max_model_calls=limit)

    with live_inference_scope(authorized=True), provider_policy_scope(provider_override="nvidia"), investigation_budget_scope(max_calls=ceiling, max_input_tokens=100000, max_output_tokens=30000) as outer:
        with investigation_budget_scope(max_calls=1):
            probe = _invoke_llm("Return only one JSON object.", 'Synthetic probe: return {"status":"ok"}', 512, True)
        try:
            valid = json.loads(probe.get("text") or "{}") == {"status": "ok"}
        except (ValueError, TypeError):
            valid = False
        verified = bool(probe.get("ok") and valid and probe.get("inference_provenance") == "validated_live_inference")
        report["phases"]["probe"] = {k: probe.get(k) for k in ("provider_status", "inference_provenance", "latency_ms", "input_tokens", "output_tokens", "total_tokens", "error_category", "http_status", "provider_error_summary", "provider_error_parameter", "provider_error_code", "request_id", "model", "requested_provider", "actual_provider")}
        report["phases"]["probe"]["passed"] = verified
        if verified and ceiling > 1:
            run = run_scenario("C", None, 4)
            quality = evaluate_live_smoke_dimensions(run, max_calls=4)
            report["phases"]["single_investigation"] = quality
            if quality.get("single_run_passed"):
                complete = run_scenario("C", PAIRED_ADAPTATION_GOAL, 5)
                # Do not expend the last budget after a failed real model run.
                complete_quality = evaluate_live_smoke_dimensions(complete, max_calls=5)
                if complete_quality.get("single_run_passed"):
                    missing = run_scenario("D", PAIRED_ADAPTATION_GOAL, 5)
                    paired = evaluate_paired_adaptation(complete, missing, max_calls=5)
                    report["phases"]["paired_adaptation"] = paired
                    report["full_agent_verification_passed"] = bool(paired.get("full_agent_verification_passed"))
                else:
                    report["phases"]["paired_complete_only"] = complete_quality
        report["budget"] = outer.snapshot()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified opt-in live provider smoke harness.")
    parser.add_argument("--provider", choices=("groq", "gemini", "nvidia"), required=True)
    parser.add_argument("--authorize-live", action="store_true")
    parser.add_argument("--multiturn", action="store_true")
    parser.add_argument("--paired-adaptation", action="store_true")
    parser.add_argument("--max-calls", type=int, default=4)
    parser.add_argument("--scenario", choices=sorted(M13B_EVAL_SCENARIOS.keys()), default="C")
    parser.add_argument("--discover-models", action="store_true")
    parser.add_argument("--initial-validation", action="store_true", help="NVIDIA probe + single investigation + paired adaptation within one 15-call ceiling")
    args = parser.parse_args(argv)

    info = get_provider_info(provider_override=args.provider)
    summary = {
        "provider": args.provider,
        "model": info.get("model"),
        "credential_available": bool((info.get("credentials_available") or {}).get(args.provider)),
        "status": info.get("status"),
        "authorize_live": bool(args.authorize_live),
        "mode": "initial_validation" if args.initial_validation else "paired_adaptation" if args.paired_adaptation else "single_run_smoke",
        "max_calls": args.max_calls,
        "scenario": args.scenario,
    }

    if not args.authorize_live:
        print(json.dumps({
            "mode": "offline_validation_only",
            "network_requests_made": 0,
            **summary,
            "message": "Refusing external inference without --authorize-live.",
        }, indent=2))
        return 0

    if not summary["credential_available"]:
        print(json.dumps({"error": f"Missing credential for provider '{args.provider}'.", **summary}, indent=2))
        return 1

    if args.initial_validation:
        if args.provider != "nvidia":
            parser.error("--initial-validation requires --provider nvidia")
        report = initial_nvidia_validation(max_calls=args.max_calls)
        print(json.dumps(report, indent=2))
        if args.max_calls == 1:
            return 0 if report["phases"]["probe"]["passed"] else 1
        return 0 if report.get("full_agent_verification_passed") else 1

    if args.discover_models and args.provider == "gemini":
        with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=1):
            disc = discover_gemini_models(allow_live_discovery=True)
        print(json.dumps(disc, indent=2))
        return 0 if disc.get("ok") else 1

    if args.paired_adaptation:
        with tempfile.TemporaryDirectory() as tmp_c, tempfile.TemporaryDirectory() as tmp_d:
            dir_c, dir_d = Path(tmp_c), Path(tmp_d)
            conn_c = sqlite3.connect(dir_c / "paired_c.sqlite3")
            conn_d = sqlite3.connect(dir_d / "paired_d.sqlite3")
            try:
                migrate(conn_c)
                migrate(conn_d)
                sc_c = prepare_m13b_scenario_db(conn_c, dir_c, "C")
                sc_d = prepare_m13b_scenario_db(conn_d, dir_d, "D")
                with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=args.max_calls) as bud_c:
                    inv_c = run_investigation(
                        conn_c,
                        PROJECT_ID,
                        sc_c["revision_id"],
                        PAIRED_ADAPTATION_GOAL,
                        execution_mode="model_assisted_multiturn",
                        provider_override=args.provider,
                        max_model_calls=args.max_calls,
                    )
                    bud_c_snap = bud_c.snapshot()
                with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=args.max_calls) as bud_d:
                    inv_d = run_investigation(
                        conn_d,
                        PROJECT_ID,
                        sc_d["revision_id"],
                        PAIRED_ADAPTATION_GOAL,
                        execution_mode="model_assisted_multiturn",
                        provider_override=args.provider,
                        max_model_calls=args.max_calls,
                    )
                    bud_d_snap = bud_d.snapshot()
                report = evaluate_paired_adaptation(inv_c, inv_d, max_calls=args.max_calls)
                print(json.dumps({
                    "mode": "paired_adaptation",
                    "prompt_used": PAIRED_ADAPTATION_GOAL,
                    "scenario_preconditions_verified": {"C": sc_c["preconditions_verified"], "D": sc_d["preconditions_verified"]},
                    **report,
                    "budgets": {"C": bud_c_snap, "D": bud_d_snap},
                }, indent=2))
                return 0 if report["full_agent_verification_passed"] else 1
            finally:
                conn_c.close()
                conn_d.close()

    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        conn = sqlite3.connect(data_dir / "provider_smoke.sqlite3")
        try:
            migrate(conn)
            sc = prepare_m13b_scenario_db(conn, data_dir, args.scenario)
            with live_inference_scope(authorized=True), investigation_budget_scope(max_calls=args.max_calls) as bud:
                inv = run_investigation(
                    conn,
                    PROJECT_ID,
                    sc["revision_id"],
                    sc["goal"],
                    execution_mode=("model_assisted_multiturn" if args.multiturn else "legacy_single_plan"),
                    provider_override=args.provider,
                    max_model_calls=args.max_calls,
                )
                report = evaluate_live_smoke_dimensions(inv, max_calls=args.max_calls)
                print(json.dumps({
                    "scenario_preconditions_verified": sc["preconditions_verified"],
                    **report,
                    "budget": bud.snapshot(),
                    "execution_mode": inv.get("execution_mode"),
                    "inference_provenance": inv.get("inference_provenance"),
                    "stopping_reason": inv.get("stopping_reason"),
                    "grounding_status": (inv.get("final_assessment") or {}).get("grounding_status"),
                }, indent=2))
                return 0 if report["single_run_passed"] else 1
        finally:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
