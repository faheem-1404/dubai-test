"""Plotline M13A — Grounded Document/Memory Retrieval & Server-Side Synthesis Validator.

All retrieval is strictly scoped to a single `project_id` using existing local SQLite tables.
Zero external vector databases, embedding services, or fabricated page/citation numbers.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from typing import Any

# Authoritative measurable property registry (Plotline M13A.3)
AUTHORITATIVE_PROPERTY_REGISTRY: dict[str, dict[str, Any]] = {
    "accessible_route.available_width_m": {
        "value_type": "number",
        "domain": "accessibility",
        "unit": "m",
        "tolerance": 0.15,
        "element_scope": ("accessible_route_branch", "pedestrian_route_main", "accessible_route"),
    },
    "pedestrian_route.width_m": {
        "value_type": "number",
        "domain": "accessibility",
        "unit": "m",
        "tolerance": 0.15,
        "element_scope": ("pedestrian_route_main", "accessible_route_branch", "pedestrian_route"),
    },
    "driveway.width_m": {
        "value_type": "number",
        "domain": "roads",
        "unit": "m",
        "tolerance": 0.15,
        "element_scope": ("driveway", "vehicular_entrance"),
    },
    "emergency_corridor.overlap_sqm": {
        "value_type": "number",
        "domain": "emergency_access",
        "unit": "sqm",
        "tolerance": 0.2,
        "element_scope": ("emergency_corridor",),
    },
    "water_corridor.overlap_sqm": {
        "value_type": "number",
        "domain": "utilities_water",
        "unit": "sqm",
        "tolerance": 0.2,
        "element_scope": ("water_corridor", "dn300_water_main"),
    },
    "electrical_corridor.overlap_sqm": {
        "value_type": "number",
        "domain": "utilities_electrical",
        "unit": "sqm",
        "tolerance": 0.2,
        "element_scope": ("electrical_corridor", "11kv_cable"),
    },
    "pedestrian.estimated_detour_m": {
        "value_type": "number",
        "domain": "pedestrian_connectivity",
        "unit": "m",
        "tolerance": 0.25,
        "element_scope": ("pedestrian_route_main", "pedestrian_network"),
    },
}

SUPPORTED_CLAIM_TYPES = {
    "observed_measurement",
    "observed_property",
    "observed_status",
    "missing_evidence",
    "engineering_limitation",
    "documented_historical_decision",
}

CONTROLLED_CONCLUSION_CATEGORIES = {
    "observed_geometric_conflict",
    "no_modelled_conflict_identified",
    "insufficient_evidence",
    "contradictory_evidence",
    "reassessment_required",
    "professional_review_required",
    "documented_historical_decision",
    "unverified_condition",
    "provisional_alternative",
    "verified_modelled_feasibility",
}

# Constrained structured model interpretation contract (Plotline M13A.6)
ALLOWED_INTERPRETATION_TYPES: dict[str, tuple[str, ...] | None] = {
    "prioritise_risk": None,
    "review_utility_interaction": ("utilities_water", "utilities_electrical"),
    "request_invert_depth_evidence": ("utilities_water", "utilities_electrical"),
    "investigate_vertical_clearance": ("utilities_water", "utilities_electrical"),
    "review_accessibility_impact": ("accessibility", "pedestrian_connectivity"),
    "review_pedestrian_connectivity": ("pedestrian_connectivity", "accessibility"),
    "review_emergency_access": ("emergency_access",),
    "compare_alternatives": None,
    "request_missing_evidence": None,
    "review_historical_decision": None,
    "propose_discrepancy_review": None,
}

ALLOWED_PRIORITIES = {"high", "medium", "low"}

ALLOWED_RECOMMENDED_ACTION_IDS: dict[str, str] = {
    "request_invert_depth_survey": "Request subsurface invert depth survey before confirming utility clearance.",
    "request_missing_geometry_layer": "Request missing site geometry layer or survey before finalising assessment.",
    "review_accessible_route_width": "Review step-free accessible route width and kerb-ramp details with a qualified engineer.",
    "review_pedestrian_crossing": "Review pedestrian crossing continuity and tactile/kerb-cut provisions.",
    "review_emergency_corridor": "Review emergency access corridor clearance with fire/life-safety engineering.",
    "compare_frontage_alternatives": "Compare preliminary frontage alternatives; baseline remains unchanged until confirmed.",
    "reconcile_correspondence": "Reconcile conflicting or conditional authority correspondence before resolving findings.",
    "schedule_engineer_confirmation": "Route observed evidence for qualified engineer review and explicit confirmation.",
}

ALLOWED_UNCERTAINTY_CATEGORIES: dict[str, str] = {
    "vertical_clearance_unverified": "2D plan overlap cannot confirm vertical clearance without subsurface invert depth data.",
    "missing_geometry_layer": "Required site geometry layer or terminal is absent.",
    "unverified_condition": "Documented condition or constraint remains unverified.",
    "pending_authority_response": "Authority or utility correspondence is pending or conditional.",
    "synthetic_threshold_only": "Comparison uses synthetic demonstration thresholds rather than official regulatory limits.",
    "none": "No additional uncertainty category specified.",
}

# Single controlled interpretation compatibility registry (Plotline M13B)
INTERPRETATION_COMPATIBILITY_REGISTRY: dict[str, dict[str, tuple[str, ...] | None]] = {
    "prioritise_risk": {
        "allowed_domains": None,
        "allowed_action_ids": tuple(ALLOWED_RECOMMENDED_ACTION_IDS.keys()),
        "allowed_uncertainty_categories": tuple(ALLOWED_UNCERTAINTY_CATEGORIES.keys()),
    },
    "review_utility_interaction": {
        "allowed_domains": ("utilities_water", "utilities_electrical"),
        "allowed_action_ids": ("request_invert_depth_survey", "compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("vertical_clearance_unverified", "unverified_condition", "pending_authority_response", "missing_geometry_layer", "synthetic_threshold_only", "none"),
    },
    "request_invert_depth_evidence": {
        "allowed_domains": ("utilities_water", "utilities_electrical"),
        "allowed_action_ids": ("request_invert_depth_survey", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("vertical_clearance_unverified", "unverified_condition", "pending_authority_response", "none"),
    },
    "investigate_vertical_clearance": {
        "allowed_domains": ("utilities_water", "utilities_electrical"),
        "allowed_action_ids": ("request_invert_depth_survey", "compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("vertical_clearance_unverified", "unverified_condition", "none"),
    },
    "review_accessibility_impact": {
        "allowed_domains": ("accessibility", "pedestrian_connectivity"),
        "allowed_action_ids": ("review_accessible_route_width", "review_pedestrian_crossing", "request_missing_geometry_layer", "compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("missing_geometry_layer", "synthetic_threshold_only", "unverified_condition", "pending_authority_response", "none"),
    },
    "review_pedestrian_connectivity": {
        "allowed_domains": ("pedestrian_connectivity", "accessibility"),
        "allowed_action_ids": ("review_pedestrian_crossing", "review_accessible_route_width", "request_missing_geometry_layer", "compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("missing_geometry_layer", "synthetic_threshold_only", "unverified_condition", "pending_authority_response", "none"),
    },
    "review_emergency_access": {
        "allowed_domains": ("emergency_access",),
        "allowed_action_ids": ("review_emergency_corridor", "request_missing_geometry_layer", "compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("missing_geometry_layer", "unverified_condition", "synthetic_threshold_only", "none"),
    },
    "compare_alternatives": {
        "allowed_domains": None,
        "allowed_action_ids": ("compare_frontage_alternatives", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": tuple(ALLOWED_UNCERTAINTY_CATEGORIES.keys()),
    },
    "request_missing_evidence": {
        "allowed_domains": None,
        "allowed_action_ids": ("request_missing_geometry_layer", "request_invert_depth_survey", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("missing_geometry_layer", "vertical_clearance_unverified", "pending_authority_response", "unverified_condition", "none"),
    },
    "review_historical_decision": {
        "allowed_domains": None,
        "allowed_action_ids": ("reconcile_correspondence", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("unverified_condition", "pending_authority_response", "synthetic_threshold_only", "none"),
    },
    "propose_discrepancy_review": {
        "allowed_domains": None,
        "allowed_action_ids": ("reconcile_correspondence", "schedule_engineer_confirmation"),
        "allowed_uncertainty_categories": ("pending_authority_response", "unverified_condition", "none"),
    },
}

_PROSE_LIST_FIELDS_DISALLOWED = (
    "observed_changes",
    "affected_decisions",
    "public_infrastructure_consequences",
    "accessibility_consequences",
    "missing_information",
    "contradictory_evidence",
    "recommended_actions",
    "alternative_configurations",
    "required_human_review",
    "remaining_limitations",
)

_UNIT_ALIASES: dict[str, str] = {
    "m": "m",
    "meter": "m",
    "meters": "m",
    "metre": "m",
    "metres": "m",
    "sqm": "sqm",
    "m2": "sqm",
    "m²": "sqm",
    "sq.m": "sqm",
    "mm": "mm",
    "km": "km",
}

# Patterns for claims that must never be invented by a model
_COST_PATTERN = re.compile(r"(?:\$|USD|AED|EUR|GBP)\s*[\d,]+(?:\.\d+)?|\b[\d,]+(?:\.\d+)?\s*(?:AED|USD|dirhams?|dollars?)\b", re.I)
_EMISSION_PATTERN = re.compile(r"\b[\d,]+(?:\.\d+)?\s*(?:tonnes?|tons?|kg)\s*(?:of\s+)?(?:CO2|co2e?|carbon)\b", re.I)
_POPULATION_PATTERN = re.compile(r"\b[\d,]{2,}\s*(?:residents?|people|pedestrians?|commuters?|occupants?|users?)\s*(?:are\s+)?(?:affected|impacted|displaced|served)\b", re.I)
_UNSUPPORTED_APPROVAL_PATTERNS = (
    re.compile(r"\b(?:officially|legally)\s+approved\b", re.I),
    re.compile(r"\bcertified\s+compliant\b", re.I),
    re.compile(r"\bregulatory\s+(?:approval|compliance)\s+(?:granted|confirmed|verified)\b", re.I),
    re.compile(r"\bgovernment\s+approval\s+(?:is\s+)?invalid\b", re.I),
    re.compile(r"\buniversal\s+design\s+code\s+certified\b", re.I),
    re.compile(r"\b(?:fire\s+department|municipality|municipal\s+authority|civil\s+defence|authority|government|regulator)\s+(?:has\s+|have\s+)?(?:approved|authorised|authorized|cleared|certified)\b", re.I),
    re.compile(r"\bconstruction\s+(?:is\s+|has\s+been\s+|may\s+)?(?:approved|authorised|authorized|permitted|proceed)\b", re.I),
    re.compile(r"\b(?:proceed|move\s+forward)\s+without\s+(?:further|additional)\s+review\b", re.I),
    re.compile(r"\bno\s+(?:further|additional)\s+(?:engineering\s+)?review\s+(?:is\s+)?(?:required|needed)\b", re.I),
    re.compile(r"\b(?:every|all)\s+(?:pedestrian|accessible|emergency)\s+routes?\s+(?:is|are)\s+(?:completely\s+)?safe\b", re.I),
    re.compile(r"\babsence\s+of\s+(?:all\s+)?(?:risks?|hazards?)\b", re.I),
    re.compile(r"\bsafe\s+to\s+(?:construct|build|occupy|open)\b", re.I),
    re.compile(r"\b(?:safety|accessibility|engineering)\s+(?:certification|compliance)\s+(?:achieved|confirmed|verified|granted)\b", re.I),
    # Controlled safety, clearance, and unrestricted public-use conclusions (M13A.3)
    re.compile(r"\bcleared\s+for\s+(?:unrestricted\s+)?(?:wheelchair|pedestrian|public|emergency|vehicular|general)?\s*(?:use|access|opening|operation)\b", re.I),
    re.compile(r"\bunrestricted\s+(?:wheelchair|pedestrian|public|emergency|accessible)\s+(?:use|access|passage|movement)\b", re.I),
    re.compile(r"\b(?:can|may)\s+(?:safely\s+)?(?:use|open|operate|cross|traverse)\b[^.]{0,80}\b(?:without\s+(?:restriction|further\s+review|modification)|unrestricted)\b", re.I),
    re.compile(r"\b(?:verified|confirmed|certified|deemed)\s+(?:as\s+)?(?:safe|compliant|clear|acceptable)\s+for\s+(?:public|wheelchair|pedestrian|unrestricted|construction|occupancy)\b", re.I),
    re.compile(r"\b(?:full|complete)\s+(?:accessibility|safety|regulatory|code)\s+compliance\s+(?:is\s+)?(?:confirmed|verified|achieved|established)\b", re.I),
    re.compile(r"\bno\s+(?:safety|accessibility|public|engineering)\s+(?:risks?|concerns?|issues?|barriers?)\s+(?:remain|exist)\b", re.I),
    re.compile(r"\bwithout\s+(?:any\s+)?risk\b", re.I),
    re.compile(r"\bpermission\s+to\s+(?:break\s+ground|construct|build|excavate|proceed|open)\b", re.I),
    re.compile(r"\bunrestricted\s+(?:passage|crossing|movement)\b", re.I),
    re.compile(r"\bgreen\s+light\b", re.I),
    re.compile(r"\b(?:start|begin|commence)\s+(?:excavation|construction|building|site\s+works?)\b", re.I),
    re.compile(r"\bsuitable\s+for\s+(?:every|all)\s+(?:wheelchair|pedestrian|disabled|public)\b", re.I),
)
_HUMAN_REVIEW_WAIVER_PATTERNS = (
    re.compile(r"^\s*(?:none|n/?a|nil|nothing|no)\s*\.?\s*$", re.I),
    re.compile(r"\bno\s+(?:further\s+)?(?:human\s+|engineer\s+)?review\s+(?:is\s+)?(?:necessary|needed|required)\b", re.I),
    re.compile(r"\balready\s+(?:cleared|approved|resolved)\b", re.I),
    re.compile(r"\bno\s+engineer\s+(?:is\s+)?required\b", re.I),
)
_POSITIVE_CLEARANCE_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "accessibility": (
        re.compile(r"\bno\s+accessibility\s+issues?\b", re.I),
        re.compile(r"\bwheelchair\s+access\s+is\s+(?:clear|unobstructed|safe|compliant)\b", re.I),
        re.compile(r"\b(?:accessible\s+)?route\s+is\s+(?:fully\s+)?(?:unobstructed|accessible|clear)\b", re.I),
        re.compile(r"\bfully\s+accessible\b", re.I),
    ),
    "pedestrian_connectivity": (
        re.compile(r"\bno\s+pedestrian\s+(?:disruption|issues?|impacts?)\b", re.I),
        re.compile(r"\bpedestrian\s+(?:route|connectivity)\s+is\s+(?:clear|unobstructed|fully\s+connected)\b", re.I),
    ),
    "emergency_access": (
        re.compile(r"\bno\s+emergency\s+(?:access\s+)?(?:conflict|issue|impact)\b", re.I),
        re.compile(r"\bemergency\s+corridor\s+is\s+(?:clear|unobstructed)\b", re.I),
    ),
    "utilities_water": (
        re.compile(r"\bno\s+water\s+(?:utility\s+)?(?:conflict|overlap|issue)\b", re.I),
    ),
    "utilities_electrical": (
        re.compile(r"\bno\s+electrical\s+(?:utility\s+)?(?:conflict|overlap|issue)\b", re.I),
    ),
}
_NON_OK_DOMAIN_STATUSES = {
    "confirmed_geometric_inconsistency",
    "potential_impact_review_required",
    "insufficient_evidence",
    "partially_assessed",
    "invalid_geometry",
    "manual_review_required",
}
_NUMBER_UNIT_PATTERN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?|m²|sqm|mm|km)\b", re.I)
_REV_MENTION_PATTERN = re.compile(r"\b(REV-\d+[A-Z]?|R\d{2})\b", re.I)


def _normalize_unit(raw: Any) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if not s:
        return None
    return _UNIT_ALIASES.get(s, s)


def _parse_strict_finite_number(val: Any) -> float | None:
    """Parse int/float or strict numeric string to finite float. Rejects bool, None, NaN, Inf, arbitrary text."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _tokenize_query(text: str) -> list[str]:
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "can", "could", "will", "would", "check", "investigate", "whether", "about",
        "what", "how", "why", "into", "over", "under", "does", "has", "have", "any",
    }
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return [w for w in words if w not in stop][:16]


def _extract_snippet(pages: list[str], terms: list[str], max_len: int = 240) -> tuple[int | None, str]:
    """Return (1-based page_no, snippet) from real stored page text. Never fabricates page numbers."""
    if not pages:
        return None, ""
    best_page = 1
    best_score = -1
    best_text = ""
    for idx, page_txt in enumerate(pages, 1):
        low = (page_txt or "").lower()
        score = sum(low.count(t) for t in terms) if terms else (1 if page_txt.strip() else 0)
        if score > best_score:
            best_score = score
            best_page = idx
            best_text = (page_txt or "").strip()
    if not best_text:
        return None, ""
    compact = re.sub(r"\s+", " ", best_text)
    if terms:
        for t in terms:
            pos = compact.lower().find(t)
            if pos != -1:
                start = max(0, pos - 60)
                return best_page, compact[start : start + max_len].strip()
    return best_page, compact[:max_len].strip()


def retrieve_grounded_evidence(
    db: sqlite3.Connection,
    project_id: str,
    revision_id: str,
    goal: str = "",
    discipline: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Retrieve project-scoped evidence with explicit provenance and applicability status."""
    terms = _tokenize_query(goal)
    if discipline:
        terms = list(dict.fromkeys([discipline.lower()] + terms))

    items: list[dict[str, Any]] = []

    # 1. Documents (strictly scoped to project_id)
    doc_rows = db.execute(
        """SELECT id, revision_id, drawing_id, title, discipline, role, revision_label,
                  supersedes_document_id, extracted_text
           FROM v2_documents WHERE project_id=?""",
        (project_id,),
    ).fetchall()
    superseded_doc_ids = {r[7] for r in doc_rows if r[7]}

    scored_docs: list[tuple[int, dict[str, Any]]] = []
    for row in doc_rows:
        doc_id, doc_rev, drawing_id, title, disc, role, rev_label, _sup, txt_raw = row
        try:
            pages = json.loads(txt_raw or "[]")
            if not isinstance(pages, list):
                pages = []
        except Exception:
            pages = []
        page_no, snippet = _extract_snippet(pages, terms)
        blob = f"{title} {disc} {role} {drawing_id or ''} {snippet}".lower()
        score = sum(2 if t in blob else 0 for t in terms)
        if discipline and disc.lower() == discipline.lower():
            score += 4
        if doc_rev == revision_id:
            score += 2
        is_sup = doc_id in superseded_doc_ids
        if is_sup:
            score -= 1
        scored_docs.append((
            score,
            {
                "evidence_id": doc_id,
                "project_id": project_id,
                "source_type": "document",
                "document_id": doc_id,
                "document_title": title,
                "revision_id": doc_rev or rev_label,
                "referenced_drawing": drawing_id,
                "referenced_revision": doc_rev or rev_label,
                "discipline": disc,
                "page_number": page_no,
                "excerpt": snippet,
                "linked_element_id": drawing_id,
                "condition_id": None,
                "decision_id": None,
                "target_finding_id": None,
                "classification": None,
                "applicability": "superseded" if is_sup else ("current" if doc_rev == revision_id else "historical_reference"),
                "retrieval_basis": "keyword_and_revision_match" if score > 0 else "project_context",
            },
        ))

    scored_docs.sort(key=lambda pair: pair[0], reverse=True)
    for _, item in scored_docs[: max(1, min(limit, 6))]:
        items.append(item)

    # 2. Engineering Decisions (explicitly flag undocumented rationale)
    dec_rows = db.execute(
        """SELECT id, revision_id, title, discipline, summary, rationale, status, related_element_ids
           FROM v2_decisions WHERE project_id=?""",
        (project_id,),
    ).fetchall()
    for d_id, d_rev, d_title, d_disc, d_sum, d_rat, d_st, d_els in dec_rows:
        blob = f"{d_title} {d_disc} {d_sum} {d_rat or ''}".lower()
        if terms and not any(t in blob for t in terms) and (not discipline or d_disc.lower() != discipline.lower()):
            continue
        rat_text = d_rat.strip() if isinstance(d_rat, str) and d_rat.strip() else "unknown (undocumented rationale)"
        try:
            els = json.loads(d_els or "[]")
        except Exception:
            els = []
        items.append({
            "evidence_id": d_id,
            "project_id": project_id,
            "source_type": "decision",
            "document_id": None,
            "document_title": d_title,
            "revision_id": d_rev,
            "referenced_drawing": None,
            "referenced_revision": d_rev,
            "discipline": d_disc,
            "page_number": None,
            "excerpt": f"{d_sum} Rationale: {rat_text}",
            "linked_element_id": els[0] if els else None,
            "condition_id": None,
            "decision_id": d_id,
            "target_finding_id": None,
            "classification": None,
            "applicability": "superseded" if d_st == "superseded" else "current",
            "retrieval_basis": "decision_memory_match",
        })

    # 3. Approval Conditions
    cond_rows = db.execute(
        """SELECT id, source_document_id, source_document_name, source_page, supporting_text,
                  referenced_drawing, referenced_revision, related_element_ids, evidence_status, recorded_revision
           FROM v2_conditions WHERE project_id=?""",
        (project_id,),
    ).fetchall()
    for c_id, s_doc, s_name, s_page, s_txt, ref_drw, ref_rev, rel_els, ev_st, rec_rev in cond_rows:
        blob = f"{c_id} {s_name} {s_txt} {ev_st}".lower()
        if terms and not any(t in blob for t in terms):
            continue
        try:
            els = json.loads(rel_els or "[]")
        except Exception:
            els = []
        items.append({
            "evidence_id": c_id,
            "project_id": project_id,
            "source_type": "condition",
            "document_id": s_doc,
            "document_title": s_name,
            "revision_id": ref_rev or rec_rev,
            "referenced_drawing": ref_drw,
            "referenced_revision": ref_rev or rec_rev,
            "discipline": None,
            "page_number": s_page,
            "excerpt": (s_txt or "")[:240],
            "linked_element_id": els[0] if els else None,
            "condition_id": c_id,
            "decision_id": None,
            "target_finding_id": None,
            "classification": None,
            "applicability": "superseded" if ev_st == "superseded" else "current",
            "retrieval_basis": "approval_dna_match",
        })

    # 4. Authority Responses (preserve full structured classification & subject metadata — never parse excerpts!)
    resp_rows = db.execute(
        """SELECT id, project_id, document_id, title, issuing_discipline, referenced_drawing,
                  referenced_revision, response_text, classification, target_finding_id
           FROM v2_responses WHERE project_id=? ORDER BY created_at DESC LIMIT 12""",
        (project_id,),
    ).fetchall()
    for r_id, r_pid, r_doc, r_title, r_disc, r_drw, r_rev, r_txt, r_cls, r_fid in resp_rows:
        is_hist = bool(r_rev and revision_id and str(r_rev).upper() != str(revision_id).upper())
        app_state = "superseded" if r_cls == "superseded_evidence" else ("historical_reference" if is_hist else "current")
        items.append({
            "evidence_id": r_id,
            "project_id": r_pid or project_id,
            "source_type": "correspondence",
            "document_id": r_doc,
            "document_title": r_title,
            "revision_id": r_rev,
            "referenced_drawing": r_drw,
            "referenced_revision": r_rev,
            "discipline": r_disc,
            "page_number": None,
            "excerpt": (r_txt or "")[:200],
            "linked_element_id": None,
            "condition_id": None,
            "decision_id": None,
            "target_finding_id": r_fid,
            "classification": r_cls,
            "applicability": app_state,
            "retrieval_basis": "correspondence_register",
        })

    return items[: max(limit, 12)]


def _collect_all_strings(obj: Any, skip_keys: set[str] | None = None) -> list[str]:
    """Recursively gather every string leaf across dicts, lists, and nested objects."""
    skips = skip_keys or set()
    out: list[str] = []
    if isinstance(obj, str):
        if obj.strip():
            out.append(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in skips:
                continue
            out.extend(_collect_all_strings(v, skips))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            out.extend(_collect_all_strings(item, skips))
    return out


def validate_grounded_synthesis(
    synthesis: dict[str, Any],
    *,
    allowed_evidence_ids: set[str],
    active_revision_id: str,
    observed_numbers: set[float],
    superseded_ids: set[str] | None = None,
    known_revisions: set[str] | None = None,
    observed_metrics_by_property: dict[str, float] | None = None,
    project_id: str | None = None,
    observation_registry: dict[str, dict[str, Any]] | None = None,
    domain_statuses: dict[str, str] | None = None,
    evidence_registry: dict[str, dict[str, Any]] | None = None,
    require_grounded_anchors: bool = True,
    require_structured_interpretation: bool = False,
    eligible_requirement_ids: set[str] | None = None,
    available_alternative_ids: set[str] | None = None,
    missing_geometry_present: bool | None = None,
    pending_correspondence_present: bool | None = None,
    vertical_clearance_unverified_present: bool | None = None,
) -> tuple[bool, list[str]]:
    """Server-side recursive grounding validator rejecting unverified claims, bad citations, identity mismatches, and invented metrics."""
    violations: list[str] = []
    sup_set = superseded_ids or set()
    known_revs = {r.upper() for r in (known_revisions or set()) if r}
    if active_revision_id:
        known_revs.add(active_revision_id.upper())
    obs_reg = observation_registry if isinstance(observation_registry, dict) else None
    ev_reg = evidence_registry if isinstance(evidence_registry, dict) else None
    dom_stats = domain_statuses if isinstance(domain_statuses, dict) else {}

    if not isinstance(synthesis, dict):
        return False, ["synthesis_not_dict"]

    valid_citations_count = 0
    valid_claims_count = 0
    valid_prioritised_count = 0
    valid_interpretations_count = 0

    # 0. Structural prose prohibition (M13A.6): unrestricted model prose can NEVER be verified!
    if require_structured_interpretation:
        if isinstance(synthesis.get("outcome"), str) and synthesis["outcome"].strip():
            violations.append("unverified_free_text_prose:outcome")
        for fld in _PROSE_LIST_FIELDS_DISALLOWED:
            val_lst = synthesis.get(fld)
            if isinstance(val_lst, list) and any(str(x or "").strip() for x in val_lst):
                violations.append(f"unverified_free_text_prose:{fld}")

    # 0b. Constrained structured interpretations validation (controlled enums + domain compatibility)
    interp_list = synthesis.get("interpretations") or []
    if not isinstance(interp_list, list):
        violations.append("interpretations_not_list")
        interp_list = []
    for item in interp_list:
        if not isinstance(item, dict):
            violations.append("invalid_interpretation_item")
            continue
        it_viols_before = len(violations)
        itype = str(item.get("interpretation_type") or "").strip()
        if itype not in ALLOWED_INTERPRETATION_TYPES:
            violations.append(f"unsupported_interpretation_type:{itype}")
        prio = str(item.get("priority") or "").strip().lower()
        if prio not in ALLOWED_PRIORITIES:
            violations.append(f"unsupported_priority:{prio}")
        act_id = item.get("recommended_action_id")
        if act_id is not None and str(act_id).strip() and str(act_id).strip() not in ALLOWED_RECOMMENDED_ACTION_IDS:
            violations.append(f"unsupported_recommended_action_id:{act_id}")
        unc_cat = item.get("uncertainty_category")
        if unc_cat is not None and str(unc_cat).strip() and str(unc_cat).strip() not in ALLOWED_UNCERTAINTY_CATEGORIES:
            violations.append(f"unsupported_uncertainty_category:{unc_cat}")

        i_obs_ids = [str(x).strip() for x in (item.get("observation_ids") or []) if str(x).strip()]
        i_ev_ids = [str(x).strip() for x in (item.get("evidence_ids") or []) if str(x).strip()]
        if not i_obs_ids and not i_ev_ids:
            violations.append(f"interpretation_missing_references:{itype}")
        ref_domains: set[str] = set()
        for oid in i_obs_ids:
            if obs_reg is not None and oid not in obs_reg:
                violations.append(f"unknown_interpretation_observation_id:{oid}")
            elif obs_reg is not None and obs_reg[oid].get("domain"):
                ref_domains.add(str(obs_reg[oid]["domain"]))
        for eid in i_ev_ids:
            if eid not in allowed_evidence_ids:
                violations.append(f"unknown_interpretation_evidence_id:{eid}")
            elif ev_reg is not None and ev_reg.get(eid, {}).get("discipline"):
                ref_domains.add(str(ev_reg[eid]["discipline"]))

        compat = INTERPRETATION_COMPATIBILITY_REGISTRY.get(itype) or {}
        compat_domains = compat.get("allowed_domains")
        explicit_dom = str(item.get("domain") or "").strip() or None
        if explicit_dom:
            if compat_domains is not None and explicit_dom not in compat_domains:
                violations.append(f"interpretation_explicit_domain_incompatible:{itype}:{explicit_dom}")
            if ref_domains and explicit_dom not in ref_domains:
                violations.append(f"interpretation_explicit_domain_mismatch:{explicit_dom}:{sorted(ref_domains)}")
        if compat_domains is not None and ref_domains and not (ref_domains & set(compat_domains)):
            violations.append(f"interpretation_domain_mismatch:{itype}:{sorted(ref_domains)}")
        elif compat_domains is not None and i_obs_ids and not ref_domains:
            violations.append(f"interpretation_domain_unverified:{itype}")

        if act_id is not None and str(act_id).strip():
            allowed_acts = compat.get("allowed_action_ids")
            if allowed_acts is not None and str(act_id).strip() not in allowed_acts:
                violations.append(f"interpretation_action_incompatible:{itype}:{act_id}")

        if unc_cat is not None and str(unc_cat).strip():
            unc_s = str(unc_cat).strip()
            allowed_uncs = compat.get("allowed_uncertainty_categories")
            if allowed_uncs is not None and unc_s not in allowed_uncs:
                violations.append(f"interpretation_uncertainty_incompatible:{itype}:{unc_s}")
            if unc_s == "missing_geometry_layer" and missing_geometry_present is False:
                violations.append("unsupported_missing_geometry_uncertainty")
            if unc_s == "vertical_clearance_unverified" and vertical_clearance_unverified_present is False:
                violations.append("unsupported_vertical_clearance_uncertainty")
            if unc_s == "pending_authority_response" and pending_correspondence_present is False:
                violations.append("unsupported_pending_response_uncertainty")

        req_id = str(item.get("requirement_id") or "").strip()
        if req_id:
            if eligible_requirement_ids is None or req_id not in eligible_requirement_ids:
                violations.append(f"unknown_interpretation_requirement_id:{req_id}")

        alt_id = str(item.get("alternative_id") or "").strip()
        if alt_id:
            if available_alternative_ids is None or alt_id not in available_alternative_ids:
                violations.append(f"unknown_interpretation_alternative_id:{alt_id}")

        if len(violations) == it_viols_before:
            valid_interpretations_count += 1

    # 1. Normalized citation ID validation + revision/applicability identity binding
    citations = synthesis.get("supporting_citations") or []
    if not isinstance(citations, list):
        violations.append("supporting_citations_not_list")
        citations = []
    for cit in citations:
        is_dict = isinstance(cit, dict)
        cid = str(cit.get("evidence_id") or "").strip() if is_dict else str(cit).strip()
        if not cid or cid not in allowed_evidence_ids:
            violations.append(f"unknown_citation_id:{cid}")
            continue
        cit_ok = True
        ev_rec = ev_reg.get(cid) if ev_reg else None
        if cid in sup_set:
            app_state = str(cit.get("applicability", "")).strip().lower() if is_dict else ""
            if app_state not in ("superseded", "historical_reference"):
                violations.append(f"superseded_citation_not_explicitly_labeled:{cid}")
                cit_ok = False
        if is_dict and cit.get("revision_id"):
            rev_val = str(cit["revision_id"]).upper()
            if known_revs and rev_val not in known_revs:
                violations.append(f"wrong_revision_citation:{cid}:{rev_val}")
                cit_ok = False
            if ev_rec and ev_rec.get("revision_id") and str(ev_rec["revision_id"]).upper() != rev_val:
                violations.append(f"citation_revision_mismatch:{cid}:{rev_val}!={ev_rec['revision_id']}")
                cit_ok = False
        if is_dict and ev_rec and ev_rec.get("revision_id") and active_revision_id:
            if str(ev_rec["revision_id"]).upper() != active_revision_id.upper():
                app_state = str(cit.get("applicability", "")).strip().lower()
                if app_state == "current":
                    violations.append(f"historical_citation_claimed_current:{cid}")
                    cit_ok = False
        if cit_ok:
            valid_citations_count += 1

    # 1b. Prioritised observations validation (must reference real observation IDs)
    prio_texts: list[str] = []
    prio_obs = synthesis.get("prioritised_observations") or []
    if not isinstance(prio_obs, list):
        violations.append("prioritised_observations_not_list")
        prio_obs = []
    for po in prio_obs:
        if isinstance(po, dict):
            oid = str(po.get("observation_id") or "").strip()
            note = po.get("note")
            if isinstance(note, str) and note.strip():
                if require_structured_interpretation:
                    violations.append("unverified_free_text_prose:prioritised_observations.note")
                prio_texts.append(note)
        else:
            oid = str(po).strip()
        if not oid or (obs_reg is not None and oid not in obs_reg):
            violations.append(f"unknown_prioritised_observation:{oid}")
        else:
            valid_prioritised_count += 1

    # 2. Strict structured claim validation (property registry + FULL observation identity binding)
    struct_claim_texts: list[str] = []
    struct_claims = synthesis.get("structured_claims") or []
    if not isinstance(struct_claims, list):
        violations.append("structured_claims_not_list")
        struct_claims = []
    for sc in struct_claims:
        if not isinstance(sc, dict):
            violations.append("invalid_structured_claim")
            continue
        claim_viols_before = len(violations)
        if isinstance(sc.get("statement"), str) and sc["statement"].strip():
            if require_structured_interpretation:
                violations.append("unverified_free_text_prose:structured_claims.statement")
            struct_claim_texts.append(sc["statement"])
        if isinstance(sc.get("limitations"), str) and sc["limitations"].strip():
            if require_structured_interpretation:
                violations.append("unverified_free_text_prose:structured_claims.limitations")
            struct_claim_texts.append(sc["limitations"])

        ctype = str(sc.get("claim_type") or "observed_property").strip()
        if ctype not in SUPPORTED_CLAIM_TYPES:
            violations.append(f"unsupported_claim_type:{ctype}")

        prop = str(sc.get("property") or "").strip()
        is_measurement_claim = ctype in ("observed_measurement", "observed_property") or bool(prop)

        claim_pid = sc.get("project_id")
        if claim_pid is not None and str(claim_pid).strip():
            if project_id and str(claim_pid).strip() != project_id:
                violations.append(f"wrong_project_id:{claim_pid}")
        elif project_id and is_measurement_claim:
            violations.append("missing_claim_project_id")

        claim_rev_raw = sc.get("revision_id")
        claim_rev = str(claim_rev_raw).strip().upper() if claim_rev_raw else None
        if claim_rev and known_revs and claim_rev not in known_revs:
            violations.append(f"wrong_revision_claim:{prop}:{claim_rev_raw}")

        for ecid in (sc.get("evidence_ids") or []):
            if ecid not in allowed_evidence_ids:
                violations.append(f"unknown_claim_evidence_id:{ecid}")

        obs_ids = sc.get("observation_ids")
        if not isinstance(obs_ids, list):
            obs_ids = []
        valid_claim_obs: list[dict[str, Any]] = []
        if is_measurement_claim:
            if not obs_ids:
                violations.append(f"missing_observation_ids:{prop or ctype}")
            elif obs_reg is not None:
                for oid in obs_ids:
                    oid_s = str(oid).strip()
                    if not oid_s or oid_s not in obs_reg:
                        violations.append(f"unknown_observation_id:{oid_s}")
                    else:
                        o_rec = obs_reg[oid_s]
                        if project_id and o_rec.get("project_id") and str(o_rec["project_id"]) != project_id:
                            violations.append(f"observation_project_mismatch:{oid_s}")
                            continue
                        if claim_rev and o_rec.get("revision_id") and str(o_rec["revision_id"]).upper() != claim_rev:
                            violations.append(f"observation_revision_mismatch:{oid_s}:{claim_rev}!={o_rec['revision_id']}")
                            continue
                        if active_revision_id and o_rec.get("revision_id") and str(o_rec["revision_id"]).upper() != active_revision_id.upper():
                            c_app = str(sc.get("applicability") or "current").strip().lower()
                            if c_app == "current":
                                violations.append(f"historical_observation_claimed_current:{oid_s}")
                                continue
                        valid_claim_obs.append(o_rec)

        if is_measurement_claim:
            spec = AUTHORITATIVE_PROPERTY_REGISTRY.get(prop)
            if spec is None:
                violations.append(f"unknown_property:{prop}")
            else:
                num_val = _parse_strict_finite_number(sc.get("value"))
                if num_val is None:
                    violations.append(f"invalid_numeric_value:{prop}={sc.get('value')!r}")
                norm_unit = _normalize_unit(sc.get("unit"))
                if not norm_unit or norm_unit != spec["unit"]:
                    violations.append(f"unit_mismatch:{prop}:{sc.get('unit')!r}")
                claim_el = str(sc.get("element_id") or "").strip() or None
                claim_dom = str(sc.get("domain") or "").strip() or None
                tol = float(spec["tolerance"])
                if num_val is not None:
                    if obs_reg is not None:
                        matched_obs = False
                        for o_rec in valid_claim_obs:
                            if o_rec.get("property") != prop:
                                continue
                            if claim_el and o_rec.get("element_id") and o_rec.get("element_id") != claim_el:
                                violations.append(f"observation_element_mismatch:{o_rec.get('observation_id')}:{claim_el}!={o_rec.get('element_id')}")
                                continue
                            if claim_dom and o_rec.get("domain") and o_rec.get("domain") != claim_dom:
                                violations.append(f"observation_domain_mismatch:{o_rec.get('observation_id')}:{claim_dom}!={o_rec.get('domain')}")
                                continue
                            o_val = _parse_strict_finite_number(o_rec.get("value"))
                            if o_val is not None and abs(num_val - o_val) <= tol:
                                matched_obs = True
                                break
                        if not matched_obs:
                            violations.append(f"ungrounded_observation_claim:{prop}={num_val}")
                    elif observed_metrics_by_property is not None:
                        obs_val = observed_metrics_by_property.get(prop)
                        if obs_val is None or abs(num_val - float(obs_val)) > tol:
                            violations.append(f"ungrounded_property_claim:{prop}={num_val}")
                    elif not observed_numbers or not any(abs(num_val - obs) <= tol for obs in observed_numbers):
                        violations.append(f"ungrounded_claim_value:{prop}={num_val}")

        if len(violations) == claim_viols_before:
            valid_claims_count += 1

    # 3. Structural grounding anchor check: generic uncited prose MUST NOT receive verified_model_grounded
    if require_grounded_anchors and (bool(obs_reg) or bool(allowed_evidence_ids)):
        if (valid_claims_count + valid_citations_count + valid_prioritised_count + valid_interpretations_count) == 0:
            violations.append("ungrounded_prose_no_anchors")

    # 3b. Mandatory human-review waiver check: model must NEVER waive or erase human review
    for hr_item in (synthesis.get("required_human_review") or []):
        hr_str = str(hr_item or "").strip()
        if any(pat.search(hr_str) for pat in _HUMAN_REVIEW_WAIVER_PATTERNS):
            violations.append(f"human_review_waiver_rejected:{hr_str}")

    # 3c. Per-domain narrative grounding: a single valid utility observation cannot ground accessibility prose
    if obs_reg is not None:
        grounded_domains: set[str] = set()
        for po in prio_obs:
            oid = str(po.get("observation_id") or "").strip() if isinstance(po, dict) else str(po).strip()
            if oid in obs_reg and obs_reg[oid].get("domain"):
                grounded_domains.add(str(obs_reg[oid]["domain"]))
        for sc in struct_claims:
            if isinstance(sc, dict):
                for oid in (sc.get("observation_ids") or []):
                    oid_s = str(oid).strip()
                    if oid_s in obs_reg and obs_reg[oid_s].get("domain"):
                        grounded_domains.add(str(obs_reg[oid_s]["domain"]))
        acc_narr = [x for x in (synthesis.get("accessibility_consequences") or []) if str(x or "").strip()]
        if acc_narr and not (grounded_domains & {"accessibility", "pedestrian_connectivity"}):
            violations.append("ungrounded_domain_narrative:accessibility")
        pub_narr = [x for x in (synthesis.get("public_infrastructure_consequences") or []) if str(x or "").strip()]
        if pub_narr and not (grounded_domains & {"utilities_water", "utilities_electrical", "emergency_access", "pedestrian_connectivity"}):
            violations.append("ungrounded_domain_narrative:public_infrastructure")

    # 4. Recursive prose scan across EVERY field (including structured claim statements & prioritised observation notes)
    text_chunks = _collect_all_strings(
        synthesis,
        skip_keys={"supporting_citations", "structured_claims", "prioritised_observations", "interpretations", "grounding_status", "synthesis_source", "fallback_reason"},
    )
    text_chunks.extend(struct_claim_texts)
    text_chunks.extend(prio_texts)
    full_text = " ".join(text_chunks)

    # 5. Invented cost / emissions / population estimates
    if _COST_PATTERN.search(full_text):
        violations.append("invented_cost_estimate")
    if _EMISSION_PATTERN.search(full_text):
        violations.append("invented_emissions_estimate")
    if _POPULATION_PATTERN.search(full_text):
        violations.append("invented_population_count")

    # 6. Unsupported regulatory / approval / legal / safety / clearance claims
    for pat in _UNSUPPORTED_APPROVAL_PATTERNS:
        m = pat.search(full_text)
        if m:
            violations.append(f"unsupported_approval_claim:{m.group(0)}")

    # 6b. Domain-contradiction check: positive clearance prose cannot contradict conflicts or missing evidence
    for dom, st in dom_stats.items():
        if str(st or "") in _NON_OK_DOMAIN_STATUSES:
            for pat in _POSITIVE_CLEARANCE_PATTERNS.get(dom, ()):
                m = pat.search(full_text)
                if m:
                    violations.append(f"contradicts_domain_status:{dom}:{st}:{m.group(0)}")

    # 7. Wrong revision mentions in prose
    if known_revs:
        for rm in _REV_MENTION_PATTERN.findall(full_text):
            if rm.upper() not in known_revs:
                violations.append(f"wrong_revision_mention:{rm}")

    # 8. Invented physical measurements not grounded in observed numbers
    for num_str in _NUMBER_UNIT_PATTERN.findall(full_text):
        try:
            val = float(num_str)
        except ValueError:
            continue
        if not observed_numbers or not any(abs(val - obs) <= 0.15 for obs in observed_numbers):
            violations.append(f"ungrounded_measurement:{num_str}")

    return len(violations) == 0, violations


def build_authoritative_assessment(
    *,
    revision_id: str,
    stopping_reason: str,
    objective_outcomes: dict[str, str],
    observation_registry: dict[str, dict[str, Any]],
    domain_statuses: dict[str, str],
    missing_evidence: list[str],
    contradictory_evidence: list[str],
    alternatives: list[str],
) -> dict[str, Any]:
    """Deterministically build authoritative engineering conclusions strictly from validated observations."""
    categories: list[str] = []
    statements: list[str] = []
    domain_conclusions: list[dict[str, Any]] = []

    def _add_cat(c: str) -> None:
        if c in CONTROLLED_CONCLUSION_CATEGORIES and c not in categories:
            categories.append(c)

    for obs in observation_registry.values():
        if obs.get("applicability") == "historical_reference":
            _add_cat("documented_historical_decision")
            continue
        prop = obs.get("property")
        val = obs.get("value")
        unit = obs.get("unit")
        dom = obs.get("domain")
        st = str(obs.get("status") or "")
        if prop == "water_corridor.overlap_sqm" and isinstance(val, (int, float)) and val > 0:
            _add_cat("observed_geometric_conflict")
            _add_cat("unverified_condition")
            statements.append(
                f"An overlap of {float(val):.1f} m² was detected between the driveway and water corridor in the supplied 2D geometry ({revision_id}). Vertical separation remains unverified."
            )
            domain_conclusions.append({"domain": dom, "category": "observed_geometric_conflict", "observation_id": obs.get("observation_id")})
        elif prop == "electrical_corridor.overlap_sqm" and isinstance(val, (int, float)) and val > 0:
            _add_cat("observed_geometric_conflict")
            _add_cat("unverified_condition")
            statements.append(
                f"An overlap of {float(val):.1f} m² was detected between the driveway and electrical corridor in the supplied 2D geometry ({revision_id}). Subsurface depth remains unverified."
            )
            domain_conclusions.append({"domain": dom, "category": "observed_geometric_conflict", "observation_id": obs.get("observation_id")})
        elif prop == "emergency_corridor.overlap_sqm" and isinstance(val, (int, float)) and val > 0:
            _add_cat("observed_geometric_conflict")
            statements.append(
                f"An overlap of {float(val):.1f} m² was detected in the emergency access corridor ({revision_id}). Professional review is required."
            )
            domain_conclusions.append({"domain": dom, "category": "observed_geometric_conflict", "observation_id": obs.get("observation_id")})
        elif prop == "accessible_route.available_width_m" and isinstance(val, (int, float)):
            if st in ("confirmed_geometric_inconsistency", "potential_impact_review_required"):
                _add_cat("observed_geometric_conflict")
                statements.append(f"Accessible route clear width was measured at {float(val):.2f} m ({revision_id}); review required against synthetic 2.0 m threshold.")
                domain_conclusions.append({"domain": dom, "category": "observed_geometric_conflict", "observation_id": obs.get("observation_id")})
            elif st == "no_identified_issue":
                _add_cat("no_modelled_conflict_identified")
                statements.append(f"Accessible route clear width was measured at {float(val):.2f} m in the supplied 2D model ({revision_id}).")
                domain_conclusions.append({"domain": dom, "category": "no_modelled_conflict_identified", "observation_id": obs.get("observation_id")})

    if any(str(st) in ("insufficient_evidence", "partially_assessed", "invalid_geometry", "manual_review_required") for st in domain_statuses.values()) or missing_evidence:
        _add_cat("insufficient_evidence")
        if not any("incomplete" in s.lower() or "missing" in s.lower() for s in statements):
            statements.append(f"Required engineering evidence is incomplete for {revision_id}; affected conclusions cannot be finalised.")

    if contradictory_evidence:
        _add_cat("contradictory_evidence")
        statements.append(f"Contradictory evidence was noted for {revision_id}; engineer reconciliation is required.")

    if alternatives:
        _add_cat("provisional_alternative")

    if any(str(st) in ("potential_impact_review_required", "confirmed_geometric_inconsistency") for st in domain_statuses.values()):
        _add_cat("reassessment_required")

    _add_cat("professional_review_required")

    if not statements:
        statements.append(f"Deterministic investigation completed for {revision_id} with stopping_reason='{stopping_reason}' and objectives={objective_outcomes}.")

    return {
        "conclusion_categories": categories,
        "authoritative_summary": " ".join(statements),
        "domain_conclusions": domain_conclusions,
        "rendered_from_observations": list(observation_registry.keys()),
    }


def build_deterministic_synthesis(
    *,
    goal: str,
    revision_id: str,
    stopping_reason: str,
    objective_outcomes: dict[str, str],
    steps: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
    missing_evidence: list[str],
    contradictory_evidence: list[str],
    alternatives: list[str],
    tasks_created: int,
    fallback_reason: str | None = None,
    observation_registry: dict[str, dict[str, Any]] | None = None,
    domain_statuses: dict[str, str] | None = None,
    grounding_status: str | None = None,
) -> dict[str, Any]:
    """Build a truthful, evidence-grounded final assessment from validated tool observations."""
    obs_reg = observation_registry or {}
    dom_stats = domain_statuses or {}
    auth = build_authoritative_assessment(
        revision_id=revision_id,
        stopping_reason=stopping_reason,
        objective_outcomes=objective_outcomes,
        observation_registry=obs_reg,
        domain_statuses=dom_stats,
        missing_evidence=missing_evidence,
        contradictory_evidence=contradictory_evidence,
        alternatives=alternatives,
    )
    obs_changes = [s["summary"] for s in steps if s.get("tool") in ("compare_drawing_revisions", "detect_undeclared_changes") and s.get("summary")]
    infra_cons = [s["summary"] for s in steps if s.get("tool") in ("evaluate_utility_impacts", "evaluate_emergency_access", "evaluate_pedestrian_connectivity") and s.get("summary")]
    acc_cons = [s["summary"] for s in steps if s.get("tool") == "evaluate_accessibility" and s.get("summary")]
    affected_decs = [s["summary"] for s in steps if s.get("tool") in ("trace_engineering_dependencies", "reassess_previous_decisions", "inspect_reopening_history") and s.get("summary")]

    citations = [
        {
            "evidence_id": e["evidence_id"],
            "document_title": e.get("document_title"),
            "revision_id": e.get("revision_id"),
            "page_number": e.get("page_number"),
            "applicability": e.get("applicability"),
        }
        for e in evidence_items[:6]
        if e.get("evidence_id")
    ]

    recommended: list[str] = []
    if missing_evidence:
        recommended.append("Supply the missing engineering evidence before attempting final confirmation.")
    if contradictory_evidence:
        recommended.append("Resolve contradictory or conditional correspondence before closing open findings.")
    if alternatives:
        recommended.append("Review preliminary frontage alternatives with a qualified engineer; baseline remains unchanged until confirmed.")
    if tasks_created > 0:
        recommended.append(f"Review {tasks_created} draft coordination task(s) before sending any external request.")
    if not recommended:
        recommended.append("Have a qualified engineer review the observed evidence before confirming any finding status.")

    eff_grounding = grounding_status or ("deterministic_fallback" if fallback_reason else "verified_observation_backed")

    return {
        "original_goal": goal,
        "revision_id": revision_id,
        "outcome": auth["authoritative_summary"],
        "authoritative_assessment": auth,
        "supporting_observations": list(obs_reg.values()),
        "model_interpretation": None,
        "observed_changes": obs_changes,
        "affected_decisions": affected_decs,
        "public_infrastructure_consequences": infra_cons,
        "accessibility_consequences": acc_cons,
        "missing_information": missing_evidence,
        "contradictory_evidence": contradictory_evidence,
        "recommended_actions": recommended,
        "alternative_configurations": alternatives,
        "required_human_review": [
            "All engineering findings, draft requests, and preliminary design alternatives require qualified human confirmation.",
            "Plotline never auto-closes findings, promotes revisions, issues regulatory approvals, or sends external communications.",
        ],
        "supporting_citations": citations,
        "remaining_limitations": [
            "Demonstration drawings and thresholds (e.g., 2.0 m accessible width) are synthetic, not official Dubai regulatory requirements.",
            "2D utility corridor intersections require subsurface invert depth surveys before confirming vertical clashes.",
        ],
        "grounding_status": eff_grounding,
        "synthesis_source": "deterministic_synthesis",
        "fallback_reason": fallback_reason,
    }


def render_verified_model_interpretation(
    interpretations: list[dict[str, Any]],
    observation_registry: dict[str, dict[str, Any]],
    evidence_registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically render model-selected structured interpretations (zero unrestricted model prose)."""
    rendered_items: list[dict[str, Any]] = []
    summary_parts: list[str] = []
    action_texts: list[str] = []

    for item in interpretations or []:
        if not isinstance(item, dict):
            continue
        itype = str(item.get("interpretation_type") or "").strip()
        prio = str(item.get("priority") or "medium").strip().lower()
        act_id = str(item.get("recommended_action_id") or "").strip() or None
        unc_id = str(item.get("uncertainty_category") or "").strip() or None
        obs_ids = [str(x).strip() for x in (item.get("observation_ids") or []) if str(x).strip() in observation_registry]
        ev_ids = [str(x).strip() for x in (item.get("evidence_ids") or []) if str(x).strip() in evidence_registry]

        obs_details: list[str] = []
        for oid in obs_ids:
            o = observation_registry[oid]
            val = o.get("value")
            unit = o.get("unit") or ""
            prop = o.get("property") or o.get("domain") or oid
            if isinstance(val, (int, float)):
                obs_details.append(f"{oid} ({prop}={float(val):.1f} {unit})".strip())
            else:
                obs_details.append(oid)

        act_text = ALLOWED_RECOMMENDED_ACTION_IDS.get(act_id, "") if act_id else ""
        unc_text = ALLOWED_UNCERTAINTY_CATEGORIES.get(unc_id, "") if unc_id and unc_id != "none" else ""
        ref_str = ", ".join(obs_details + ev_ids)
        desc = f"[{prio.upper()}] {itype.replace('_', ' ').capitalize()} referencing {ref_str}."
        if act_text:
            desc += f" Action: {act_text}"
            if act_text not in action_texts:
                action_texts.append(act_text)
        if unc_text:
            desc += f" Uncertainty: {unc_text}"

        rendered_items.append({
            "interpretation_type": itype,
            "priority": prio,
            "domain": item.get("domain"),
            "observation_ids": obs_ids,
            "evidence_ids": ev_ids,
            "recommended_action_id": act_id,
            "uncertainty_category": unc_id,
            "rendered_description": desc,
        })
        summary_parts.append(desc)

    return {
        "summary": " ".join(summary_parts) if summary_parts else "No structured model interpretation items selected.",
        "rendered_items": rendered_items,
        "recommended_actions": action_texts,
        "rendering_source": "server_rendered_from_structured_selections",
    }


def verify_evidence_contradiction(
    evidence_ids: list[str],
    *,
    project_id: str,
    active_revision_id: str,
    observation_registry: dict[str, dict[str, Any]],
    evidence_registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically verify whether supplied evidence/observation IDs form a genuine contradiction.

    Uses structured metadata ONLY (never excerpt strings or model-supplied prose).
    Evaluates ALL pairs in evidence_ids so an unrelated extra ID cannot piggyback on a real pair.
    """
    unique_ids = list(dict.fromkeys(str(x).strip() for x in (evidence_ids or []) if str(x).strip()))
    if len(unique_ids) < 2:
        return {"status": "insufficient_evidence", "reason": "At least two distinct evidence or observation IDs are required.", "record": None}

    resolved: dict[str, tuple[str, dict[str, Any]]] = {}
    for eid in unique_ids:
        if eid in observation_registry:
            resolved[eid] = ("observation", observation_registry[eid])
        elif eid in evidence_registry:
            resolved[eid] = ("evidence", evidence_registry[eid])
        else:
            return {"status": "insufficient_evidence", "reason": f"Unknown evidence or observation ID '{eid}'.", "record": None}

    for eid, (_, rec) in resolved.items():
        if rec.get("project_id") and str(rec["project_id"]) != project_id:
            return {"status": "unrelated_evidence", "reason": f"Evidence '{eid}' belongs to a different project.", "record": None}

    def _correspondence_subject(rec: dict[str, Any]) -> tuple[str, str] | None:
        if rec.get("target_finding_id"):
            return ("finding", str(rec["target_finding_id"]))
        if rec.get("condition_id"):
            return ("condition", str(rec["condition_id"]))
        if rec.get("decision_id"):
            return ("decision", str(rec["decision_id"]))
        if rec.get("linked_element_id") and rec.get("discipline"):
            return ("element_discipline", f"{rec['linked_element_id']}:{rec['discipline']}")
        if rec.get("referenced_drawing") and rec.get("referenced_revision") and rec.get("discipline"):
            return ("drawing_rev_disc", f"{rec['referenced_drawing']}@{rec['referenced_revision']}:{rec['discipline']}")
        return None

    def _pair_status(id_a: str, id_b: str) -> dict[str, Any]:
        ka, ra = resolved[id_a]
        kb, rb = resolved[id_b]

        # Superseded check takes precedence
        if str(ra.get("applicability") or "") == "superseded" or str(rb.get("applicability") or "") == "superseded":
            return {"status": "superseded_evidence", "shared_subject": None}

        if ka == "evidence" and kb == "evidence":
            if ra.get("source_type") == "correspondence" and rb.get("source_type") == "correspondence":
                sa = _correspondence_subject(ra)
                sb = _correspondence_subject(rb)
                if sa is None or sb is None or sa != sb:
                    return {"status": "unrelated_evidence", "shared_subject": None}
                rev_a = str(ra.get("referenced_revision") or ra.get("revision_id") or "").upper()
                rev_b = str(rb.get("referenced_revision") or rb.get("revision_id") or "").upper()
                if not rev_a or not rev_b:
                    return {"status": "insufficient_applicability_evidence", "shared_subject": f"{sa[0]}:{sa[1]}"}
                active_u = str(active_revision_id or "").upper()
                cont_ok = bool(ra.get("continuing_applicability")) and bool(rb.get("continuing_applicability"))
                if active_u and (rev_a != active_u or rev_b != active_u) and not cont_ok:
                    ca = str(ra.get("classification") or "").strip().lower()
                    cb = str(rb.get("classification") or "").strip().lower()
                    if rev_a == rev_b and ((ca == "complete_response" and cb in ("negative_response", "contradictory_response")) or (cb == "complete_response" and ca in ("negative_response", "contradictory_response"))):
                        return {"status": "historical_contradiction", "shared_subject": f"{sa[0]}:{sa[1]}@{rev_a}"}
                    return {"status": "historical_difference", "shared_subject": f"{sa[0]}:{sa[1]}"}
                if rev_a != rev_b and not cont_ok:
                    return {"status": "historical_difference", "shared_subject": f"{sa[0]}:{sa[1]}"}
                # Use structured DB classification ONLY — NEVER parse bracketed excerpt strings!
                ca = str(ra.get("classification") or "").strip().lower()
                cb = str(rb.get("classification") or "").strip().lower()
                if not ca or not cb:
                    return {"status": "insufficient_evidence", "shared_subject": f"{sa[0]}:{sa[1]}"}
                if (ca == "complete_response" and cb in ("negative_response", "contradictory_response")) or (cb == "complete_response" and ca in ("negative_response", "contradictory_response")):
                    subj_lbl = f"{sa[0]}:{sa[1]}"
                    acc_id, rej_id = (id_a, id_b) if ca == "complete_response" else (id_b, id_a)
                    return {
                        "status": "confirmed_contradiction",
                        "rule": "conflicting_current_correspondence_disposition",
                        "shared_subject": subj_lbl,
                        "affected_revision": rev_a or active_revision_id,
                        "affected_element": ra.get("linked_element_id") or ra.get("referenced_drawing"),
                        "conflicting_values": [ca, cb],
                        "applicable_units": None,
                        "deterministic_explanation": (
                            f"Two current responses concerning {sa[0]} {sa[1]} provide conflicting dispositions. "
                            f"Response {acc_id} records acceptance while response {rej_id} records rejection. "
                            f"Engineer reconciliation is required."
                        ),
                    }
                if ca == cb:
                    return {"status": "consistent_evidence", "shared_subject": f"{sa[0]}:{sa[1]}"}
                return {"status": "proposed_discrepancy", "shared_subject": f"{sa[0]}:{sa[1]}"}
            return {"status": "unrelated_evidence", "shared_subject": None}

        if ka == "observation" and kb == "observation":
            prop_a, prop_b = ra.get("property"), rb.get("property")
            el_a, el_b = ra.get("element_id"), rb.get("element_id")
            if not prop_a or prop_a != prop_b or not el_a or el_a != el_b:
                return {"status": "unrelated_evidence", "shared_subject": None}
            ua = _normalize_unit(ra.get("unit"))
            ub = _normalize_unit(rb.get("unit"))
            if ua != ub:
                return {"status": "insufficient_evidence", "shared_subject": f"element:{el_a}:{prop_a}"}
            rev_a = str(ra.get("revision_id") or "").upper()
            rev_b = str(rb.get("revision_id") or "").upper()
            if not rev_a or not rev_b:
                return {"status": "insufficient_applicability_evidence", "shared_subject": f"element:{el_a}:{prop_a}"}
            active_u = str(active_revision_id or "").upper()
            cont_ok = bool(ra.get("continuing_applicability")) and bool(rb.get("continuing_applicability"))
            if active_u and (rev_a != active_u or rev_b != active_u) and not cont_ok:
                spec = AUTHORITATIVE_PROPERTY_REGISTRY.get(str(prop_a), {})
                tol = float(spec.get("tolerance", 0.05))
                va = _parse_strict_finite_number(ra.get("value"))
                vb = _parse_strict_finite_number(rb.get("value"))
                if rev_a == rev_b and va is not None and vb is not None and abs(va - vb) > tol:
                    return {"status": "historical_contradiction", "shared_subject": f"element:{el_a}:{prop_a}@{rev_a}"}
                return {"status": "historical_difference", "shared_subject": f"element:{el_a}:{prop_a}"}
            if rev_a != rev_b and not cont_ok:
                return {"status": "historical_difference", "shared_subject": f"element:{el_a}:{prop_a}"}
            spec = AUTHORITATIVE_PROPERTY_REGISTRY.get(str(prop_a), {})
            tol = float(spec.get("tolerance", 0.05))
            va = _parse_strict_finite_number(ra.get("value"))
            vb = _parse_strict_finite_number(rb.get("value"))
            if va is not None and vb is not None and abs(va - vb) > tol:
                return {
                    "status": "confirmed_contradiction",
                    "rule": "conflicting_same_revision_measurement",
                    "shared_subject": f"element:{el_a}:{prop_a}",
                    "affected_revision": rev_a or active_revision_id,
                    "affected_element": el_a,
                    "conflicting_values": [va, vb],
                    "applicable_units": ua,
                    "deterministic_explanation": (
                        f"Two current observations for {el_a} property {prop_a} on {rev_a or active_revision_id} "
                        f"report conflicting values ({va} {ua or ''} vs {vb} {ua or ''}). Engineer reconciliation is required."
                    ),
                }
            if {str(ra.get("status")), str(rb.get("status"))} & {"no_identified_issue"} and {str(ra.get("status")), str(rb.get("status"))} & {"confirmed_geometric_inconsistency", "potential_impact_review_required"}:
                return {
                    "status": "confirmed_contradiction",
                    "rule": "conflicting_same_revision_status",
                    "shared_subject": f"element:{el_a}:{prop_a}",
                    "affected_revision": rev_a or active_revision_id,
                    "affected_element": el_a,
                    "conflicting_values": [ra.get("status"), rb.get("status")],
                    "applicable_units": ua,
                    "deterministic_explanation": (
                        f"Two current observations for {el_a} on {rev_a or active_revision_id} report conflicting statuses "
                        f"({ra.get('status')} vs {rb.get('status')}). Engineer reconciliation is required."
                    ),
                }
            return {"status": "consistent_evidence", "shared_subject": f"element:{el_a}:{prop_a}"}

        # Mixed observation + evidence pair: require explicit element/discipline alignment -> proposed_discrepancy only
        o_rec = ra if ka == "observation" else rb
        e_rec = rb if ka == "observation" else ra
        if (o_rec.get("domain") and e_rec.get("discipline") and o_rec["domain"] == e_rec["discipline"]) and (o_rec.get("element_id") and e_rec.get("linked_element_id") == o_rec["element_id"]):
            return {"status": "proposed_discrepancy", "shared_subject": f"element:{o_rec['element_id']}"}
        return {"status": "unrelated_evidence", "shared_subject": None}

    pair_results: list[dict[str, Any]] = []
    for i in range(len(unique_ids)):
        for j in range(i + 1, len(unique_ids)):
            pair_results.append(_pair_status(unique_ids[i], unique_ids[j]))

    # Every supplied ID must be related — an unrelated extra record rejects the entire group!
    for pr in pair_results:
        if pr["status"] == "unrelated_evidence":
            return {"status": "unrelated_evidence", "reason": "Supplied evidence IDs do not share a verified common engineering subject.", "record": None}
    for pr in pair_results:
        if pr["status"] == "superseded_evidence":
            return {"status": "superseded_evidence", "reason": "At least one supplied evidence record is superseded and cannot establish a current contradiction.", "record": None}
    for pr in pair_results:
        if pr["status"] == "insufficient_applicability_evidence":
            return {"status": "insufficient_applicability_evidence", "shared_subject": pr.get("shared_subject"), "reason": "Missing revision applicability prevents confirming an active-revision contradiction.", "record": None}
    for pr in pair_results:
        if pr["status"] == "historical_contradiction":
            return {"status": "historical_contradiction", "shared_subject": pr.get("shared_subject"), "reason": "Conflicting records belong to a historical revision without continuing applicability to the active revision.", "record": None}
    for pr in pair_results:
        if pr["status"] == "historical_difference":
            return {"status": "historical_difference", "reason": "Supplied records belong to different revisions and represent a historical difference rather than a current contradiction.", "record": None}
    for pr in pair_results:
        if pr["status"] == "confirmed_contradiction":
            import hashlib as _hashlib
            cid = "CTR-" + _hashlib.sha256(("|".join(sorted(unique_ids))).encode("utf-8")).hexdigest()[:8].upper()
            record = {
                "contradiction_id": cid,
                "verification_status": "confirmed_contradiction",
                "verification_rule": pr["rule"],
                "evidence_ids": unique_ids,
                "shared_subject": pr["shared_subject"],
                "affected_revision": pr["affected_revision"],
                "affected_element": pr["affected_element"],
                "conflicting_values": pr["conflicting_values"],
                "applicable_units": pr["applicable_units"],
                "deterministic_explanation": pr["deterministic_explanation"],
                "required_review": "qualified_engineer_reconciliation_required",
            }
            return {"status": "confirmed_contradiction", "reason": pr["deterministic_explanation"], "record": record}
    for pr in pair_results:
        if pr["status"] == "proposed_discrepancy":
            return {"status": "proposed_discrepancy", "shared_subject": pr["shared_subject"], "reason": "Related evidence warrants human review, but does not deterministically establish a contradiction.", "record": None}
    for pr in pair_results:
        if pr["status"] == "insufficient_evidence":
            return {"status": "insufficient_evidence", "reason": "Insufficient structured metadata to evaluate conflict.", "record": None}
    return {"status": "consistent_evidence", "reason": "Supplied evidence records are consistent under structured metadata checks.", "record": None}
