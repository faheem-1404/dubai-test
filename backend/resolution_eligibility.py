"""Central Resolution Eligibility & Finding State-Transition Service (Plotline V6).

All evidence-backed engineer resolution decisions and finding state transitions
MUST pass through this service. Enforces:
  1. Valid active non-draft engineering revision
  2. Finding exists and is NOT in a terminal inactive state (superseded / archived)
  3. Underlying engineering condition (when linked) is `verified` and active
     (blocks rejected, superseded, invalidated, unverified_extracted, pending_review)
  4. Condition definition fingerprint match: blocks pre-edit responses after material edits
  5. Project identity, finding identity, drawing match, revision existence & applicability
  6. Issuing discipline match & positive semantic subject relevance
  7. Correspondence precedence & contradiction check across all peer responses
  8. Strict allowed state-transition policy
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from .ai_provider import interpret_authority_response_text
from .approval_dna import is_revision_superseded
from .evidence_geometry import compute_evidence_fingerprint

TERMINAL_INACTIVE_FINDING_STATES = {"superseded", "archived"}

ACTIVE_OPEN_FINDING_STATES = {
    "reassessment_required",
    "insufficient_evidence",
    "awaiting_response",
    "awaiting_corrected_document",
    "awaiting_engineer_confirmation",
    "manual_review_required",
    "contradictory_evidence",
    "reopened",
}

ALLOWED_FINDING_TRANSITIONS: dict[str, set[str]] = {
    "superseded": set(),
    "archived": set(),
    "resolved_by_engineer": {"reopened", "superseded"},
    **{
        st: ACTIVE_OPEN_FINDING_STATES | {"resolved_by_engineer", "superseded", "archived"}
        for st in ACTIVE_OPEN_FINDING_STATES
    },
}


def compute_condition_definition_fingerprint(cond: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint of a condition's material engineering definition."""
    return compute_evidence_fingerprint({
        "subject_element_type": cond.get("subject_element_type"),
        "property_key": cond.get("property_key"),
        "operator": cond.get("operator"),
        "expected_value": cond.get("expected_value"),
        "expected_unit": cond.get("expected_unit"),
        "referenced_drawing": cond.get("referenced_drawing"),
    })


def validate_finding_transition(current_state: str, target_state: str) -> tuple[bool, str | None]:
    """Validate whether transitioning a finding from current_state to target_state is allowed."""
    cur = (current_state or "").strip()
    tgt = (target_state or "").strip()
    allowed = ALLOWED_FINDING_TRANSITIONS.get(cur, set())
    if tgt not in allowed:
        return (
            False,
            f"Invalid finding state transition '{cur}' -> '{tgt}'. Terminal/inactive or repeated transitions are not permitted.",
        )
    return True, None


def _extract_expected_drawings_from_finding(finding: dict[str, Any]) -> list[str]:
    drawings: set[str] = set()
    for key in ("referenced_drawing", "drawing_id", "source_drawing_id"):
        val = finding.get(key)
        if isinstance(val, str) and val.strip():
            drawings.add(val.strip().upper())
    src_name = str(finding.get("source_document_name") or "")
    for m in re.findall(r"\b([A-Z]+-\d{2,4})\b", src_name.upper()):
        drawings.add(m)
    return sorted(drawings)


def get_condition_state_and_fingerprint(
    db: sqlite3.Connection,
    project_id: str,
    condition_id: str | None,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """Return (verification_state, definition_fingerprint, row_dict) for a condition ID."""
    if not condition_id:
        return None, None, None
    cols = {r[1] for r in db.execute("PRAGMA table_info(v2_conditions)").fetchall()}
    has_v4 = "verification_state" in cols
    has_v6 = "condition_fingerprint" in cols
    extra = ", subject_element_type, property_key, expected_unit, verification_state" if has_v4 else ""
    if has_v6:
        extra += ", condition_fingerprint"
    row = db.execute(
        f"SELECT id, operator, expected_value, referenced_drawing{extra} FROM v2_conditions WHERE project_id=? AND id=?",
        (project_id, condition_id),
    ).fetchone()
    if not row:
        return "missing", None, None
    raw_exp = row[2]
    try:
        parsed_exp = json.loads(raw_exp) if raw_exp is not None else None
    except Exception:
        parsed_exp = raw_exp
    d: dict[str, Any] = {
        "id": row[0],
        "operator": row[1],
        "expected_value": parsed_exp,
        "referenced_drawing": row[3],
        "subject_element_type": row[4] if has_v4 else None,
        "property_key": row[5] if has_v4 else None,
        "expected_unit": row[6] if has_v4 else None,
    }
    vstate = (row[7] if has_v4 else "verified") or "verified"
    stored_fp = row[8] if (has_v4 and has_v6) else None
    fp = stored_fp or compute_condition_definition_fingerprint(d)
    return vstate, fp, d


def evaluate_resolution_eligibility(
    db: sqlite3.Connection,
    project_id: str,
    finding_id: str,
    response_id: str | None = None,
    note: str | None = None,
    require_note: bool = False,
) -> dict[str, Any]:
    """Evaluate whether a finding + authority response are eligible for evidence-backed resolution."""
    blocking_reasons: list[str] = []
    unmet_requirements: list[str] = []
    conflicting_evidence: list[str] = []
    evidence_references: list[str] = []

    frow = db.execute(
        "SELECT id, project_id, verification_status, payload FROM v2_findings WHERE project_id=? AND id=?",
        (project_id, finding_id),
    ).fetchone()
    if not frow:
        return {
            "eligible_for_evidence_backed_resolution": False,
            "classification": "missing_finding",
            "matched_findings": [],
            "matched_drawings": [],
            "matched_conditions": [],
            "unmet_requirements": ["finding_exists"],
            "outstanding_conditions": [],
            "conflicting_evidence": [],
            "blocking_reasons": [f"Finding '{finding_id}' not found in project '{project_id}'."],
            "recommended_next_action": "Verify the project and finding identifiers.",
            "evidence_references": [],
        }

    fid, _, f_status, f_payload_raw = frow
    finding = json.loads(f_payload_raw or "{}")
    cond_id = finding.get("condition_id")
    target_disc = str(finding.get("discipline") or "").strip().lower()
    expected_drawings = _extract_expected_drawings_from_finding(finding)
    matched_conditions = [cond_id] if cond_id else []

    # Check active non-draft revision
    prow = db.execute("SELECT active_revision_id FROM v2_projects WHERE id=?", (project_id,)).fetchone()
    active_rev_id = (prow[0] if prow else "") or ""
    rev_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_revisions)").fetchall()}
    if not active_rev_id:
        blocking_reasons.append("Project has no active engineering revision.")
        unmet_requirements.append("active_revision_exists")
        active_rev_code = ""
    else:
        sel = "revision_code, lifecycle_state" if "lifecycle_state" in rev_cols else "revision_code"
        rev_row = db.execute(f"SELECT {sel} FROM v2_revisions WHERE project_id=? AND id=?", (project_id, active_rev_id)).fetchone()
        active_rev_code = rev_row[0] if rev_row else active_rev_id
        if rev_row and "lifecycle_state" in rev_cols and rev_row[1] in ("draft", "validation_failed", "archived"):
            blocking_reasons.append(f"Active revision '{active_rev_id}' is in non-committed state '{rev_row[1]}'.")
            unmet_requirements.append("active_revision_committed")

    # Terminal / inactive finding state check
    if f_status in TERMINAL_INACTIVE_FINDING_STATES:
        blocking_reasons.append(f"Finding '{fid}' is '{f_status}' (terminal/inactive) and cannot be resolved.")
        unmet_requirements.append("active_finding_state")
    elif f_status == "resolved_by_engineer":
        blocking_reasons.append(f"Finding '{fid}' is already resolved_by_engineer.")
        unmet_requirements.append("finding_not_already_resolved")

    # Underlying condition lifecycle check
    curr_cond_fp: str | None = None
    if cond_id:
        c_vstate, curr_cond_fp, _ = get_condition_state_and_fingerprint(db, project_id, cond_id)
        if c_vstate == "missing":
            blocking_reasons.append(f"Underlying condition '{cond_id}' no longer exists.")
            unmet_requirements.append("verified_active_condition")
        elif c_vstate != "verified":
            blocking_reasons.append(
                f"Underlying condition '{cond_id}' has lifecycle state '{c_vstate}' and cannot support resolution."
            )
            unmet_requirements.append("verified_active_condition")

    if not response_id:
        blocking_reasons.append("No authority or consultant response linked to this finding.")
        unmet_requirements.append("linked_authority_response")
        return {
            "eligible_for_evidence_backed_resolution": False,
            "classification": "missing_response" if f_status not in TERMINAL_INACTIVE_FINDING_STATES else f_status,
            "matched_findings": [fid],
            "matched_drawings": [],
            "matched_conditions": matched_conditions,
            "unmet_requirements": sorted(set(unmet_requirements)),
            "outstanding_conditions": [],
            "conflicting_evidence": [],
            "blocking_reasons": blocking_reasons,
            "recommended_next_action": "Submit a revision-specific authority/consultant response before confirming resolution.",
            "evidence_references": [],
        }

    resp_cols = {r[1] for r in db.execute("PRAGMA table_info(v2_responses)").fetchall()}
    fp_col = ", condition_fingerprint_at_submission" if "condition_fingerprint_at_submission" in resp_cols else ""
    rrow = db.execute(
        f"""SELECT id, project_id, target_finding_id, issuing_discipline, response_text,
                   referenced_revision, referenced_drawing, classification, created_at, rowid{fp_col}
            FROM v2_responses WHERE id=?""",
        (response_id,),
    ).fetchone()
    if not rrow:
        blocking_reasons.append(f"Response '{response_id}' does not exist.")
        unmet_requirements.append("response_exists")
        return {
            "eligible_for_evidence_backed_resolution": False,
            "classification": "missing_response",
            "matched_findings": [fid],
            "matched_drawings": [],
            "matched_conditions": matched_conditions,
            "unmet_requirements": sorted(set(unmet_requirements)),
            "outstanding_conditions": [],
            "conflicting_evidence": [],
            "blocking_reasons": blocking_reasons,
            "recommended_next_action": "Attach an existing project response.",
            "evidence_references": [],
        }

    rid, r_proj, r_finding, r_disc, r_text, r_ref_rev, r_ref_drw, r_class, r_created_at, r_rowid = rrow[:10]
    r_cond_fp_at_sub = rrow[10] if fp_col else None
    evidence_references.append(rid)

    if r_proj != project_id:
        blocking_reasons.append(f"Response belongs to project '{r_proj}', not '{project_id}'.")
        unmet_requirements.append("same_project")

    if not r_finding or r_finding != fid:
        blocking_reasons.append(f"Response is not bound to finding '{fid}' (bound to '{r_finding}').")
        unmet_requirements.append("matching_finding")

    # Material condition definition drift check
    if curr_cond_fp and r_cond_fp_at_sub and r_cond_fp_at_sub != curr_cond_fp:
        blocking_reasons.append(
            f"Underlying condition '{cond_id}' was materially modified after response '{rid}' was submitted. Fresh response required."
        )
        unmet_requirements.append("response_matches_current_condition_definition")

    # Gather project revision register for existence & applicability checks
    rev_rows = db.execute("SELECT id, revision_code FROM v2_revisions WHERE project_id=?", (project_id,)).fetchall()
    known_revs: set[str] = set()
    for rv_id, rv_code in rev_rows:
        if rv_id:
            known_revs.add(str(rv_id).strip().upper())
        if rv_code:
            known_revs.add(str(rv_code).strip().upper())

    if cond_id:
        crow = db.execute("SELECT referenced_drawing FROM v2_conditions WHERE project_id=? AND id=?", (project_id, cond_id)).fetchone()
        if crow and crow[0]:
            d_up = str(crow[0]).strip().upper()
            if d_up and d_up not in expected_drawings:
                expected_drawings.append(d_up)
                expected_drawings.sort()

    interp = interpret_authority_response_text(
        r_text or "",
        issuing_discipline=r_disc or "",
        active_revision_code=active_rev_code,
        target_finding_discipline=target_disc or None,
        expected_drawings=expected_drawings or None,
        known_revisions=known_revs,
        use_llm=False,
    )

    effective_class = interp["classification"]
    if r_class and r_class != "complete_response" and effective_class == "complete_response":
        effective_class = r_class

    ref_drawing = interp.get("referenced_drawing") or r_ref_drw
    ref_rev = interp.get("referenced_revision") or r_ref_rev
    matched_drawings: list[str] = []

    if expected_drawings:
        if not ref_drawing:
            blocking_reasons.append(
                f"Response does not cite an applicable drawing reference (expected one of: {', '.join(expected_drawings)})."
            )
            unmet_requirements.append("applicable_drawing_reference")
        elif ref_drawing.upper() not in expected_drawings:
            blocking_reasons.append(
                f"Response references drawing '{ref_drawing}', which does not match applicable finding drawing(s): {', '.join(expected_drawings)}."
            )
            unmet_requirements.append("matching_drawing_reference")
        else:
            matched_drawings.append(ref_drawing.upper())
    elif ref_drawing:
        matched_drawings.append(ref_drawing.upper())

    active_ids = {active_rev_id.strip().upper(), active_rev_code.strip().upper()}
    if not ref_rev:
        blocking_reasons.append(f"Response does not cite a revision reference (active revision is '{active_rev_code}').")
        unmet_requirements.append("revision_reference_required")
    elif ref_rev.strip().upper() not in known_revs:
        blocking_reasons.append(f"Response references nonexistent revision '{ref_rev}' not found in project revision register.")
        unmet_requirements.append("existing_project_revision")
    elif is_revision_superseded(db, project_id, ref_rev, active_rev_id):
        blocking_reasons.append(f"Response references superseded revision '{ref_rev}' instead of active revision '{active_rev_code}'.")
        unmet_requirements.append("current_revision_applicability")
    elif ref_rev.strip().upper() not in active_ids:
        blocking_reasons.append(f"Response references revision '{ref_rev}', which does not match active revision '{active_rev_code}'.")
        unmet_requirements.append("active_revision_match")

    if r_disc and target_disc and r_disc.strip().lower() != target_disc:
        blocking_reasons.append(f"Issuing discipline '{r_disc}' does not match finding discipline '{target_disc}'.")
        unmet_requirements.append("matching_discipline")

    if target_disc and not interp.get("positive_subject_confirmed", True):
        blocking_reasons.append(f"Response text does not affirmatively address the target engineering subject ('{target_disc}').")
        unmet_requirements.append("positive_subject_relevance")

    peer_rows = db.execute(
        """SELECT id, issuing_discipline, response_text, classification, created_at, rowid
           FROM v2_responses
           WHERE project_id=? AND target_finding_id=? AND id!=?
           ORDER BY created_at ASC, rowid ASC""",
        (project_id, fid, rid),
    ).fetchall()
    for p_id, p_disc, p_text, p_class, p_created_at, p_rowid in peer_rows:
        is_newer_or_concurrent = (p_created_at > r_created_at) or (p_created_at == r_created_at and p_rowid > r_rowid)
        if not is_newer_or_concurrent:
            continue
        p_interp = interpret_authority_response_text(
            p_text or "",
            issuing_discipline=p_disc or "",
            active_revision_code=active_rev_code,
            target_finding_discipline=target_disc or None,
            expected_drawings=expected_drawings or None,
            known_revisions=known_revs,
            use_llm=False,
        )
        eff_peer_cls = p_interp["classification"]
        if p_class and p_class != "complete_response" and eff_peer_cls == "complete_response":
            eff_peer_cls = p_class
        if eff_peer_cls in ("negative_response", "conditional_response", "contradictory_response", "manual_review_required"):
            conflicting_evidence.append(f"{p_id} ({eff_peer_cls}): {(p_text or '')[:140]}")
            blocking_reasons.append(f"Response '{rid}' is superseded or contradicted by newer correspondence '{p_id}' ({eff_peer_cls}).")
            unmet_requirements.append("no_subsequent_conflicting_correspondence")

    outstanding_conditions = list(interp.get("outstanding_conditions") or [])
    if outstanding_conditions:
        blocking_reasons.append(f"Response contains outstanding conditional obligation(s): {outstanding_conditions[0]}")
        unmet_requirements.append("no_outstanding_conditions")

    if interp.get("negative_statements") or interp.get("withdrawal_clauses"):
        conflicting_evidence.extend(interp.get("negative_statements") or [])
        conflicting_evidence.extend(interp.get("withdrawal_clauses") or [])
        blocking_reasons.append("Response contains negative or withdrawal statement(s).")
        unmet_requirements.append("no_negative_statements")

    if interp.get("contradictory_statements"):
        conflicting_evidence.extend(interp.get("contradictory_statements") or [])
        blocking_reasons.append("Response contains contradictory or excluded-scope clause(s).")
        unmet_requirements.append("no_contradictions")

    if interp.get("excluded_scope"):
        blocking_reasons.append(f"Response scope excludes target discipline/subject: {', '.join(interp['excluded_scope'])}.")
        unmet_requirements.append("matching_semantic_scope")

    if effective_class != "complete_response":
        blocking_reasons.append(f"Response classification is '{effective_class}', not 'complete_response'.")
        unmet_requirements.append("complete_response_classification")

    if require_note and (not note or not note.strip()):
        blocking_reasons.append("A non-empty engineer confirmation note is required.")
        unmet_requirements.append("engineer_confirmation_note")

    eligible = len(blocking_reasons) == 0
    return {
        "eligible_for_evidence_backed_resolution": eligible,
        "classification": effective_class,
        "matched_findings": [fid] if (not r_finding or r_finding == fid) else [],
        "matched_drawings": matched_drawings,
        "expected_drawings": expected_drawings,
        "matched_conditions": matched_conditions,
        "unmet_requirements": sorted(set(unmet_requirements)),
        "outstanding_conditions": outstanding_conditions,
        "conflicting_evidence": conflicting_evidence,
        "blocking_reasons": blocking_reasons,
        "recommended_next_action": (
            "Eligible for explicit engineer confirmation."
            if eligible
            else interp.get("recommended_next_action") or "Collect compliant, revision-linked evidence before resolving."
        ),
        "evidence_references": evidence_references,
    }
