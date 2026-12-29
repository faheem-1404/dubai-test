"""Opt-in live Gemini smoke verification script (synthetic text only, outside tests/).

Usage (local only, requires explicit authorization and your own API key in .env):
    python scripts/gemini_live_smoke.py --authorize-live

Running without --authorize-live never triggers network requests or loads .env secrets.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent import MODEL_CALLABLE_TOOL_NAMES, run_investigation  # noqa: E402
from backend.ai_provider import (  # noqa: E402
    _get_config,
    _redact_secrets,
    check_provider_health,
    get_provider_info,
    interpret_authority_response_text,
    plan_investigation_with_llm,
)
from backend.migrations import migrate  # noqa: E402
from backend.synthetic_project import PROJECT_ID, seed_al_safa_project  # noqa: E402


def evaluate_agentic_execution_quality(inv: dict) -> list[str]:
    """Predicate verifying genuine multi-step observation-driven agent orchestration (works for mocked or live runs)."""
    failures: list[str] = []
    if inv.get("execution_mode") not in ("live_model_assisted", "hybrid", "mocked_model_assisted", "mocked_hybrid"):
        failures.append(f"multiturn_not_model_assisted:{inv.get('execution_mode')}:{inv.get('fallback_reason')}")
    val_tools = int(inv.get("model_selected_validated_tools") or 0)
    plan_revs = int(inv.get("meaningful_plan_revisions") or 0)
    if val_tools < 2 and not (val_tools >= 1 and plan_revs >= 1):
        failures.append(f"multiturn_insufficient_model_tools:{val_tools}")
    if int(inv.get("model_turns") or 0) < 2:
        failures.append(f"multiturn_insufficient_turns:{inv.get('model_turns')}")
    if int(inv.get("model_decisions_after_observation") or 0) < 1:
        failures.append("multiturn_no_observation_informed_decision")
    if len(inv.get("steps") or []) < 1:
        failures.append("multiturn_no_validated_steps")
    if (inv.get("final_assessment") or {}).get("grounding_status") != "verified_model_grounded":
        failures.append(f"multiturn_synthesis_not_model_grounded:{(inv.get('final_assessment') or {}).get('grounding_status')}")
    if inv.get("stopping_reason") != "goal_satisfied":
        failures.append(f"investigation_failed:{inv.get('stopping_reason')}")
    return failures


def evaluate_live_inference_provenance(inv: dict) -> list[str]:
    """Strict predicate verifying genuine external HTTP inference (ALWAYS rejects mocked adapters)."""
    failures: list[str] = []
    if inv.get("inference_provenance") != "validated_live_inference":
        failures.append(f"not_validated_live_inference:{inv.get('inference_provenance')}")
    if inv.get("execution_mode") not in ("live_model_assisted", "hybrid"):
        failures.append(f"execution_mode_not_live:{inv.get('execution_mode')}")
    if inv.get("inference_mode") != "live_llm":
        failures.append(f"inference_mode_not_live:{inv.get('inference_mode')}")
    return failures


def evaluate_multiturn_smoke_result(inv: dict) -> list[str]:
    """Combined live smoke predicate: requires BOTH multi-step agent quality AND genuine external HTTP provenance."""
    return evaluate_agentic_execution_quality(inv) + evaluate_live_inference_provenance(inv)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Opt-in live Gemini smoke verification using synthetic data only."
    )
    parser.add_argument(
        "--authorize-live",
        action="store_true",
        help="Explicitly authorize sending synthetic smoke prompts to the configured Gemini provider.",
    )
    parser.add_argument(
        "--multiturn",
        action="store_true",
        help="Use the M13A multi-turn observation-driven decision loop in step 4.",
    )
    args = parser.parse_args(argv)

    if not args.authorize_live:
        print("Refusing to call external provider without --authorize-live flag.")
        print("No network requests were made and no external credentials were used.")
        print("To run locally after configuring .env (PLOTLINE_AI_PROVIDER=gemini, PLOTLINE_ENABLE_MODEL_ASSIST=1, PLOTLINE_API_KEY=...):")
        print("  python scripts/gemini_live_smoke.py --authorize-live")
        return 0

    info = get_provider_info()
    cfg = _get_config()
    api_key = cfg.get("_api_key", "")

    def _safe_print(obj: object) -> None:
        raw = obj if isinstance(obj, str) else json.dumps(obj, indent=2, default=str)
        print(_redact_secrets(raw, api_key))

    if cfg["provider"] != "gemini":
        _safe_print({"error": f"Wrong provider '{cfg['provider']}'. Set PLOTLINE_AI_PROVIDER=gemini."})
        return 1
    if not cfg["model_assist_enabled"]:
        _safe_print({"error": "Model assistance is disabled. Set PLOTLINE_ENABLE_MODEL_ASSIST=1."})
        return 1
    if not cfg["has_key"]:
        _safe_print({"error": "Missing PLOTLINE_API_KEY for Gemini."})
        return 1
    if info["status"] in ("not_configured", "disabled"):
        _safe_print({"error": f"Provider unavailable: {info['status']}", "disabled_reason": info.get("disabled_reason")})
        return 1

    failures: list[str] = []

    # 1. Provider connectivity check
    print("1. Checking provider connectivity...")
    t0 = time.perf_counter()
    health = check_provider_health(allow_active_check=True)
    _safe_print({"elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), **health})
    if health.get("status") != "available":
        failures.append(f"health_check_failed:{health.get('status')}")

    # 2. Structured conditional correspondence interpretation
    print("\n2. Interpreting synthetic conditional authority correspondence...")
    t1 = time.perf_counter()
    interp = interpret_authority_response_text(
        "FICTIONAL SMOKE TEST: Drawing A-101 revision REV-07 is approved only if the accessible ramp survey is submitted.",
        issuing_discipline="accessibility",
        active_revision_code="REV-07",
        target_finding_discipline="accessibility",
        expected_drawings=["A-101"],
        known_revisions=["REV-06", "REV-07"],
        use_llm=True,
    )
    _safe_print({
        "elapsed_ms": round((time.perf_counter() - t1) * 1000, 1),
        "classification": interp.get("classification"),
        "inference_mode": interp.get("inference_mode"),
        "model_output_used": interp.get("model_output_used"),
        "fallback_reason": interp.get("fallback_reason"),
        "provider_status": interp.get("provider_status"),
        "token_usage": interp.get("token_usage"),
    })
    if interp.get("inference_mode") != "live_llm" or not interp.get("model_output_used"):
        failures.append(f"correspondence_not_live:{interp.get('inference_mode')}:{interp.get('fallback_reason')}")
    if interp.get("classification") != "conditional_response":
        failures.append(f"unexpected_classification:{interp.get('classification')}")

    # 3. Model-assisted compound investigation planning
    print("\n3. Testing model-assisted compound goal planning...")
    t2 = time.perf_counter()
    plan = plan_investigation_with_llm("Check water utility conflicts and wheelchair access.", MODEL_CALLABLE_TOOL_NAMES)
    _safe_print({
        "elapsed_ms": round((time.perf_counter() - t2) * 1000, 1),
        "ok": plan.get("ok"),
        "model_plan_used": plan.get("model_plan_used"),
        "proposed_objectives": plan.get("objectives"),
        "provider_status": plan.get("provider_status"),
        "fallback_reason": plan.get("fallback_reason"),
        "token_usage": plan.get("token_usage"),
    })
    if not plan.get("ok") or not plan.get("model_plan_used"):
        failures.append(f"planning_not_live:{plan.get('provider_status')}:{plan.get('fallback_reason')}")

    # 4. Synthetic in-memory investigation verifying mandatory objective enforcement
    print("\n4. Executing synthetic compound investigation with production tools...")
    t3 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp)
        conn = sqlite3.connect(data_dir / "smoke.sqlite3")
        try:
            migrate(conn)
            seed_al_safa_project(conn, data_dir, active_revision="REV-07")
            inv = run_investigation(
                conn,
                PROJECT_ID,
                "REV-07",
                "Check water utility conflicts and wheelchair access.",
                use_multiturn_loop=bool(args.multiturn),
            )
        finally:
            conn.close()
    _safe_print({
        "elapsed_ms": round((time.perf_counter() - t3) * 1000, 1),
        "status": inv.get("status"),
        "stopping_reason": inv.get("stopping_reason"),
        "inference_mode": inv.get("inference_mode"),
        "execution_mode": inv.get("execution_mode"),
        "model_plan_used": inv.get("model_plan_used"),
        "model_turns": inv.get("model_turns"),
        "plan_version": inv.get("plan_version"),
        "token_usage": inv.get("token_usage"),
        "grounding_status": (inv.get("final_assessment") or {}).get("grounding_status"),
        "objective_outcomes": inv.get("objective_outcomes"),
    })
    if args.multiturn:
        failures.extend(evaluate_multiturn_smoke_result(inv))
    elif not inv.get("model_plan_used") or inv.get("stopping_reason") != "goal_satisfied":
        failures.append(f"investigation_failed:{inv.get('stopping_reason')}:model_plan_used={inv.get('model_plan_used')}")

    if failures:
        _safe_print({"smoke_status": "FAILED", "failures": failures})
        return 1

    _safe_print({"smoke_status": "PASSED", "provider": cfg["provider"], "model": cfg["model"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
