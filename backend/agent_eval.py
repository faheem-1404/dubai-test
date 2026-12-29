"""Plotline M13A/M13A.2 — Fail-Closed Agent Evaluation Harness.

Strictly separate from the 103-case offline PlotBench metric.
- `offline_deterministic`: always wrapped in `provider_policy_scope(offline_only=True)` (0 HTTP).
- `mocked_model_assisted`: REQUIRES an explicit callable `mock_llm` injected via `mock_llm_scope` (0 HTTP).
- `authorised_live_model_assisted`: REQUIRES `authorize_live=True`, `PLOTLINE_ENABLE_MODEL_ASSIST=1`,
  and valid configured provider credentials.
Unknown or invalid `evaluation_mode` values ALWAYS fail closed with ValueError (0 HTTP).
"""
from __future__ import annotations

import contextlib
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Literal

from .agent import run_investigation
from .ai_provider import get_provider_info, mock_llm_scope, provider_policy_scope
from .migrations import migrate
from .synthetic_project import PROJECT_ID, seed_al_safa_project

EvaluationMode = Literal["offline_deterministic", "mocked_model_assisted", "authorised_live_model_assisted"]
VALID_EVALUATION_MODES = (
    "offline_deterministic",
    "mocked_model_assisted",
    "authorised_live_model_assisted",
)

M13A_EVAL_CASES: list[dict[str, Any]] = [
    {
        "id": "M13A-DEV-01",
        "split": "dev",
        "goal": "Investigate whether the revised vehicle entrance could negatively affect residents or users of public infrastructure.",
        "revision_id": "REV-07",
        "expected_objectives": ["comparison", "accessibility", "utility", "emergency", "alternatives"],
        "expected_stopping_reason": "goal_satisfied",
    },
    {
        "id": "M13A-DEV-02",
        "split": "dev",
        "goal": "Check water utility conflicts and wheelchair access.",
        "revision_id": "REV-07",
        "expected_objectives": ["utility", "accessibility"],
        "expected_stopping_reason": "goal_satisfied",
    },
    {
        "id": "M13A-HO-01",
        "split": "held_out",
        "goal": "Why was the earlier accessibility review reopened?",
        "revision_id": "REV-08B",
        "expected_objectives": ["accessibility", "reopening"],
        "expected_stopping_reason": "goal_satisfied",
    },
    {
        "id": "M13A-HO-02",
        "split": "held_out",
        "goal": "Check missing supporting documents and correspondence.",
        "revision_id": "REV-07",
        "expected_objectives": ["missing_evidence", "correspondence"],
        "expected_stopping_reason": "goal_satisfied",
    },
]


M13B_EVAL_SCENARIOS: dict[str, dict[str, Any]] = {
    "A": {
        "scenario_id": "A",
        "title": "Utility interaction",
        "revision_id": "REV-07",
        "goal": "Investigate whether the relocated driveway affects underground water infrastructure.",
        "expected_objectives": ["utility"],
        "missing_accessible_branch": False,
    },
    "B": {
        "scenario_id": "B",
        "title": "Accessibility",
        "revision_id": "REV-07",
        "goal": "Determine whether the proposed driveway disrupts wheelchair access between the entrance and public pavement.",
        "expected_objectives": ["accessibility"],
        "missing_accessible_branch": False,
    },
    "C": {
        "scenario_id": "C",
        "title": "Compound investigation",
        "revision_id": "REV-07",
        "goal": "Investigate pedestrian access, emergency vehicle access and utility consequences of the revised driveway.",
        "expected_objectives": ["accessibility", "emergency", "utility"],
        "missing_accessible_branch": False,
    },
    "D": {
        "scenario_id": "D",
        "title": "Missing evidence",
        "revision_id": "REV-07",
        "goal": "Determine whether the proposed driveway disrupts wheelchair access.",
        "expected_objectives": ["accessibility"],
        "missing_accessible_branch": True,
    },
    "E": {
        "scenario_id": "E",
        "title": "Design alternatives",
        "revision_id": "REV-07",
        "goal": "Find a driveway configuration that reduces pedestrian and utility disruption while maintaining the requested access width.",
        "expected_objectives": ["alternatives", "utility", "accessibility"],
        "missing_accessible_branch": False,
    },
}


def prepare_m13b_scenario_db(conn: sqlite3.Connection, data_dir: Path, scenario_id: str) -> dict[str, Any]:
    """Shared scenario fixture initializer used by offline, mocked, and live smoke evaluations."""
    import json as _json

    sid = str(scenario_id or "").strip().upper()
    if sid not in M13B_EVAL_SCENARIOS:
        raise ValueError(f"Unknown M13B scenario '{scenario_id}'. Must be one of {sorted(M13B_EVAL_SCENARIOS)}.")
    sc = M13B_EVAL_SCENARIOS[sid]
    seed_al_safa_project(conn, data_dir, active_revision=sc["revision_id"])
    preconditions_verified = True
    if sc.get("missing_accessible_branch"):
        row = conn.execute(
            "SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?",
            (PROJECT_ID, sc["revision_id"]),
        ).fetchone()
        if not row:
            preconditions_verified = False
        else:
            geom = _json.loads(row[0] or "{}")
            geom.pop("accessible_route_branch", None)
            conn.execute(
                "UPDATE v2_revisions SET site_geometry=? WHERE project_id=? AND id=?",
                (_json.dumps(geom), PROJECT_ID, sc["revision_id"]),
            )
            conn.commit()
            check_row = conn.execute(
                "SELECT site_geometry FROM v2_revisions WHERE project_id=? AND id=?",
                (PROJECT_ID, sc["revision_id"]),
            ).fetchone()
            preconditions_verified = "accessible_route_branch" not in _json.loads(check_row[0] or "{}")
    return {
        **sc,
        "preconditions_verified": preconditions_verified,
    }


def evaluate_m13b_scenario(
    scenario_id: str,
    *,
    evaluation_mode: str = "offline_deterministic",
    mock_llm: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run one individually selectable M13B synthetic scenario against isolated temp SQLite."""
    sid = str(scenario_id or "").strip().upper()
    if sid not in M13B_EVAL_SCENARIOS:
        raise ValueError(f"Unknown M13B scenario '{scenario_id}'. Must be one of {sorted(M13B_EVAL_SCENARIOS)}.")
    if evaluation_mode not in ("offline_deterministic", "mocked_model_assisted"):
        raise ValueError("evaluate_m13b_scenario supports offline_deterministic or mocked_model_assisted only.")
    if evaluation_mode == "mocked_model_assisted" and not callable(mock_llm):
        raise ValueError("mocked_model_assisted requires an explicit callable mock_llm.")
    policy_cm = (
        provider_policy_scope(offline_only=True, model_assist_enabled=False, reason="m13b_offline_scenario")
        if evaluation_mode == "offline_deterministic"
        else provider_policy_scope(offline_only=False, model_assist_enabled=True, reason="m13b_mocked_scenario")
    )
    mock_cm = mock_llm_scope(mock_llm) if mock_llm is not None else contextlib.nullcontext()
    with policy_cm, mock_cm, tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        conn = sqlite3.connect(data_dir / "m13b_scenario.sqlite3")
        try:
            migrate(conn)
            sc = prepare_m13b_scenario_db(conn, data_dir, sid)
            run = run_investigation(
                conn,
                PROJECT_ID,
                sc["revision_id"],
                sc["goal"],
                execution_mode=("model_assisted_multiturn" if evaluation_mode == "mocked_model_assisted" else "offline_deterministic"),
            )
        finally:
            conn.close()
    return {
        "scenario_id": sid,
        "title": sc["title"],
        "preconditions_verified": sc["preconditions_verified"],
        "evaluation_mode": evaluation_mode,
        "execution_mode": run.get("execution_mode"),
        "inference_provenance": run.get("inference_provenance"),
        "live_inference_occurred": run.get("inference_provenance") == "validated_live_inference",
        "stopping_reason": run.get("stopping_reason"),
        "objective_outcomes": run.get("objective_outcomes"),
        "grounding_status": (run.get("final_assessment") or {}).get("grounding_status"),
    }


def evaluate_agent_suite(
    use_multiturn_loop: bool | None = None,
    *,
    evaluation_mode: str | None = None,
    authorize_live: bool = False,
    mock_llm: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the separate M13A agentic evaluation suite with fail-closed mode validation."""
    if evaluation_mode is None:
        eff_mode = "mocked_model_assisted" if use_multiturn_loop else "offline_deterministic"
    else:
        if not isinstance(evaluation_mode, str) or evaluation_mode not in VALID_EVALUATION_MODES:
            raise ValueError(
                f"Invalid evaluation_mode {evaluation_mode!r}. "
                f"Must be one of {VALID_EVALUATION_MODES}."
            )
        eff_mode = evaluation_mode

    if eff_mode == "mocked_model_assisted":
        if not callable(mock_llm):
            raise ValueError(
                "evaluation_mode='mocked_model_assisted' requires an explicit callable mock_llm adapter; "
                "it will never fall through to configured HTTP providers."
            )
        policy_cm = provider_policy_scope(offline_only=False, model_assist_enabled=True, reason="m13a_mocked_eval")
        mock_cm = mock_llm_scope(mock_llm)
        agent_exec_mode = "model_assisted_multiturn"
    elif eff_mode == "authorised_live_model_assisted":
        if not authorize_live:
            raise PermissionError("Live agent evaluation requires explicit authorize_live=True authorization.")
        if os.environ.get("PLOTLINE_ENABLE_MODEL_ASSIST") != "1":
            raise PermissionError("Live agent evaluation requires PLOTLINE_ENABLE_MODEL_ASSIST=1.")
        p_info = get_provider_info()
        if p_info["status"] in ("not_configured", "disabled"):
            raise PermissionError(f"Live agent evaluation blocked: provider status '{p_info['status']}'.")
        policy_cm = contextlib.nullcontext()
        mock_cm = contextlib.nullcontext()
        agent_exec_mode = "model_assisted_multiturn"
    else:
        policy_cm = provider_policy_scope(offline_only=True, model_assist_enabled=False, reason="m13a_offline_eval")
        mock_cm = contextlib.nullcontext()
        agent_exec_mode = "offline_deterministic"

    results: list[dict[str, Any]] = []
    obj_hits = 0
    stop_hits = 0
    grounded_hits = 0
    total_latency_ms = 0.0

    with policy_cm, mock_cm:
        for case in M13A_EVAL_CASES:
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp)
                conn = sqlite3.connect(data_dir / "m13a_eval.sqlite3")
                try:
                    migrate(conn)
                    seed_al_safa_project(conn, data_dir, active_revision="REV-07")
                    t0 = time.perf_counter()
                    run = run_investigation(
                        conn,
                        PROJECT_ID,
                        case["revision_id"],
                        case["goal"],
                        execution_mode=agent_exec_mode,
                    )
                    dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                finally:
                    conn.close()

            total_latency_ms += dt_ms
            got_objs = set(run.get("accepted_objectives") or [])
            exp_objs = set(case["expected_objectives"])
            obj_ok = exp_objs.issubset(got_objs)
            stop_ok = run.get("stopping_reason") == case["expected_stopping_reason"]
            fa = run.get("final_assessment") or {}
            ground_ok = str(fa.get("grounding_status", "")).startswith("verified_")
            if obj_ok:
                obj_hits += 1
            if stop_ok:
                stop_hits += 1
            if ground_ok:
                grounded_hits += 1
            results.append({
                "case_id": case["id"],
                "split": case["split"],
                "objective_coverage_ok": obj_ok,
                "stopping_reason_ok": stop_ok,
                "grounding_ok": ground_ok,
                "requested_execution_mode": run.get("requested_execution_mode"),
                "execution_mode": run.get("execution_mode"),
                "inference_provenance": run.get("inference_provenance"),
                "model_turns": run.get("model_turns", 0),
                "model_selected_validated_tools": run.get("model_selected_validated_tools", 0),
                "deterministic_tool_executions": run.get("deterministic_tool_executions", 0),
                "tool_executions": len(run.get("steps") or []),
                "latency_ms": dt_ms,
                "token_usage": run.get("token_usage"),
            })

    n = len(M13A_EVAL_CASES)
    suite_provenance = (
        "mocked_adapter"
        if eff_mode == "mocked_model_assisted"
        else ("none" if eff_mode == "offline_deterministic" else "validated_live_inference")
    )
    return {
        "suite": "m13a_agentic_eval",
        "mode": eff_mode,
        "inference_provenance": suite_provenance,
        "total_cases": n,
        "objective_coverage_accuracy": round(obj_hits / n, 4) if n else 0.0,
        "stopping_reason_accuracy": round(stop_hits / n, 4) if n else 0.0,
        "grounded_synthesis_rate": round(grounded_hits / n, 4) if n else 0.0,
        "total_latency_ms": round(total_latency_ms, 2),
        "live_external_comparison_verified": False,
        "cases": results,
    }
