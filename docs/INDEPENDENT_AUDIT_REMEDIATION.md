# Plotline V3 — Independent Audit Remediation Log

## Second Independent Audit (Pre-Fix V3 Baseline)

Running `tests/test_audit_v3_regressions.py` against the unmodified pre-V3 codebase reproduced **14 failing assertions across 11 tests** verbatim:
- **CRITICAL 1:** PlotBench returned `44/44` even when response recommendations & citations were forced bad.
- **CRITICAL 2:** Conditional, scope-limited, and withdrawn approvals (`on condition that`, `unless`, `for landscaping only`, `provided`, `hereby rescinded`) were classified as `complete_response`.
- **CRITICAL 3:** Unrelated or unassigned correspondence could be reused to resolve findings across disciplines.
- **CRITICAL 4:** Approval DNA treated empty `site_geometry` as `supported_by_available_evidence`.
- **CRITICAL 5:** Unchanged `REV-07` reopened a resolved finding, and `REV-08B` with `run_agent=True` overwrote `reopened` back to `reassessment_required`.
- **CRITICAL 6:** Translated plot `[100, 0, 160, 45]` returned infeasible candidates at `4.0, 8.0, 12.0 m`, and the independent verifier accepted them.
- **CRITICAL 7:** Stale scenario from `REV-06` applied with HTTP `200` after a newer revision activated.
- **MAJOR 8 & 9:** Compound goals collapsed to a single intent (`"Check water and wheelchair access."` dropped `evaluate_accessibility`).
- **MAJOR 10:** Malformed LLM JSON (`"not valid JSON"`) still reported `inference_mode="live_llm"`.
- **MAJOR 11:** `pedestrian_network` present with missing `driveway` returned `no_identified_issue` and `1.0` coverage.
- **MAJOR 13:** Custom revision upload allowed overwriting `R01` with HTTP `201` (creating parent cycles).
- **MAJOR 14 & 15:** Frontend hardcoded `PLT-DXB-ASR-001` and hardcoded `Alternative Ready` / `PlotBench Verified` badges to `true`.
- **MAJOR 16:** `tests/browser_e2e.py` relied on fixed startup delays and `networkidle`.

## V3 Remediations Implemented

| Defect | Root Cause | File(s) Modified | Fix Summary |
|---|---|---|---|
| CRITICAL 1 | Single-check pass logic | `backend/plotbench.py`, `tests/test_plotbench_mutations.py` | Mandatory per-case assertion lists (`all(a["passed"])`) + 6 mutation tests |
| CRITICAL 2 | Missing semantic clauses | `backend/ai_provider.py` | Added negation, withdrawal (`rescinded`/`revoked`/`withdrawn`), conditionality (`on condition that`/`unless`/`provided`/`only if`), and scope restriction (`for X only`) |
| CRITICAL 3 | Loose response binding | `backend/v2_router.py` | Enforce `target_finding_id == finding_id`, discipline match, non-superseded revision, and dynamic Scenario A wording |
| CRITICAL 4 | Silent defaults in Approval DNA | `backend/evidence_geometry.py`, `backend/approval_dna.py` | Shared evidence layer; missing/invalid geometry returns `insufficient_evidence` and `observed_value=None` |
| CRITICAL 5 | No evidence fingerprint / non-idempotent upsert | `backend/approval_dna.py`, `backend/v2_router.py` | Deterministic SHA-256 `evidence_fingerprint`; preserves `resolved_by_engineer` on unchanged evidence and preserves `reopened` across repeated runs |
| CRITICAL 6 | Hardcoded `0..60m` sweep | `backend/evidence_geometry.py`, `backend/reverse_design.py`, `backend/plotbench.py` | Uses actual `plot_boundary` `(min_x, min_y, max_x, max_y)`; rejects missing boundary; anchors driveway to `min_y` |
| CRITICAL 7 | No stale scenario check | `backend/v2_router.py` | Stores `evidence_fingerprint` on scenario; rejects mismatched revision/evidence with HTTP `409`; re-evaluates candidate before persisting |
| MAJOR 8 & 9 | Single-intent linear list | `backend/agent.py` | Multi-objective `decompose_goal()` + dynamic observation-dependent branching queue with accurate stopping reasons |
| MAJOR 10 | Unvalidated LLM JSON | `backend/ai_provider.py` | Strict Pydantic `LLMResponseClassification` validation; malformed JSON sets `output_validation_failed`, `deterministic_fallback`, `model_output_used=False` |
| MAJOR 11 | Missing `driveway` branch in `pedestrian_network` | `backend/community_impact.py` | Sets `status="insufficient_evidence"`, `evaluation_coverage=0.5`, `missing_layers=["driveway"]` |
| MAJOR 12 | Extracted conditions not persisted | `backend/approval_dna.py`, `backend/agent.py` | Added `persist_extracted_conditions()` saving `ai_inferred` unverified conditions + memory graph edges |
| MAJOR 13 | `INSERT OR REPLACE` on revisions | `backend/v2_router.py` | Rejects duplicate revision IDs with HTTP `409` and prevents self-parent/cyclic links |
| MAJOR 14 & 15 | Hardcoded demo ID & badges | `frontend/src/main.tsx`, `frontend/src/views/OverviewView.tsx` | Dynamic active project selector + New Custom Project modal; live-computed `Alternative Ready` and `PlotBench` chips; dynamic undeclared-change summary banner |
| MAJOR 16 | Fixed startup delay & `networkidle` | `tests/browser_e2e.py` | Isolated temp `PLOTLINE_DATA`, free loopback port, `PLOTLINE_WEB_ORIGIN=base_url`, HTTP readiness polling, log file redirection, `domcontentloaded` reload check |
| MAJOR 17 | Claim reconciliation | `README.md`, `docs/*` | Updated to exact **18 registered executable agent tools**, honest offline fallback status, and unverified external LLM status |
