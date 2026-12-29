"""Shared engineering data contracts for Plotline (Pydantic v2).

All 23 entities are mirrored in frontend/src/types.ts.
Information is strictly separated into three categories:
  - explicit_condition: Explicitly documented requirements quoted from source documents.
  - observed_property: Deterministically observed/computed from geometry or extracted text.
  - ai_inferred: AI-inferred relationships requiring engineer verification.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class InfoCategory(str, Enum):
    explicit_condition = "explicit_condition"
    observed_property = "observed_property"
    ai_inferred = "ai_inferred"


class ReviewState(str, Enum):
    supported_by_available_evidence = "supported_by_available_evidence"
    reassessment_required = "reassessment_required"
    insufficient_evidence = "insufficient_evidence"
    contradictory_evidence = "contradictory_evidence"
    awaiting_response = "awaiting_response"
    awaiting_corrected_document = "awaiting_corrected_document"
    awaiting_engineer_confirmation = "awaiting_engineer_confirmation"
    resolved_by_engineer = "resolved_by_engineer"
    reopened = "reopened"
    superseded = "superseded"


class ImpactStatus(str, Enum):
    no_identified_issue = "no_identified_issue"
    potential_impact_review_required = "potential_impact_review_required"
    confirmed_geometric_inconsistency = "confirmed_geometric_inconsistency"
    insufficient_evidence = "insufficient_evidence"


class RelationType(str, Enum):
    references = "references"
    depends_on = "depends_on"
    supported_by = "supported_by"
    applies_to = "applies_to"
    supersedes = "supersedes"
    conflicts_with = "conflicts_with"
    potentially_affects = "potentially_affects"
    located_near = "located_near"
    intersects = "intersects"
    requires_evidence = "requires_evidence"
    resolved_by = "resolved_by"
    verified_by = "verified_by"
    derived_from = "derived_from"


# 1. Project
class Project(BaseModel):
    id: str
    name: str
    location: str = "Dubai, UAE (Synthetic)"
    description: str = ""
    active_revision_id: str = "REV-06"
    is_demo: bool = False
    is_synthetic: bool = True
    coordinate_reference: str = "LOCAL_PLOT_METRES"
    units: str = "metres"
    plot_width_m: float = 60.0
    plot_depth_m: float = 45.0
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


# 2. Document
class Document(BaseModel):
    id: str
    project_id: str
    revision_id: str
    drawing_id: str | None = None
    title: str
    filename: str
    discipline: str
    role: str
    revision_label: str = "REV-06"
    page_count: int = 1
    extraction_method: str = "pdf"
    has_text: bool = True
    is_fictional_demo: bool = True
    supersedes_document_id: str | None = None
    referenced_drawing: str | None = None
    referenced_revision: str | None = None
    file_path: str | None = None
    extracted_text: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


# 3. DocumentRevision
class DocumentRevision(BaseModel):
    id: str
    project_id: str
    revision_code: str
    label: str
    stated_description: str
    parent_revision_id: str | None = None
    is_baseline: bool = False
    is_active: bool = False
    site_geometry: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


# 4. DrawingSheet
class DrawingSheet(BaseModel):
    id: str
    document_id: str
    sheet_number: str
    page_number: int = 1
    title: str
    width_pt: float = 842.0
    height_pt: float = 595.0
    scale_label: str = "1:200 (Synthetic)"
    extraction_method: str = "pdf"
    alignment_status: str = "aligned"


# 5. SpatialReference
class SpatialReference(BaseModel):
    crs_name: str = "LOCAL_PLOT_METRES"
    origin_description: str = "South-west plot corner (0, 0); +X East, +Y North"
    units: str = "metres"
    synthetic: bool = True


# 6. Geometry
class Geometry(BaseModel):
    type: Literal["Polygon", "LineString", "Point"]
    coordinates: Any
    bbox: list[float] | None = None
    area_sqm: float | None = None
    length_m: float | None = None


# 7. EngineeringElement
class EngineeringElement(BaseModel):
    id: str
    project_id: str
    revision_id: str
    discipline: str
    element_type: str
    name: str
    geometry: Geometry
    coordinate_reference: str = "LOCAL_PLOT_METRES"
    units: str = "metres"
    attributes: dict[str, Any] = Field(default_factory=dict)
    document_refs: list[str] = Field(default_factory=list)
    source_page: int = 1
    source_region: list[float] | None = None
    extraction_method: str = "structured_geometry"
    verification_status: str = "observed"
    info_category: InfoCategory = InfoCategory.observed_property


# 8. SupportingEvidence
class SupportingEvidence(BaseModel):
    id: str
    document_id: str
    document_name: str
    page: int = 1
    quote: str = ""
    region: list[float] | None = None
    geometry_ref: str | None = None
    extraction_method: str = "pdf"
    info_category: InfoCategory = InfoCategory.observed_property
    recorded_at: str = Field(default_factory=utc_now_iso)


# 9. EngineeringDecision
class EngineeringDecision(BaseModel):
    id: str
    project_id: str
    revision_id: str
    title: str
    discipline: str
    summary: str
    rationale: str | None = None  # None => explicitly reported as undocumented
    status: ReviewState = ReviewState.supported_by_available_evidence
    related_element_ids: list[str] = Field(default_factory=list)
    supporting_evidence: list[SupportingEvidence] = Field(default_factory=list)
    decided_by: str = "Project Engineer (Synthetic Record)"
    decided_at: str = Field(default_factory=utc_now_iso)
    info_category: InfoCategory = InfoCategory.explicit_condition
    history: list[dict[str, Any]] = Field(default_factory=list)


# 10. ApprovalCondition
class ApprovalCondition(BaseModel):
    id: str
    project_id: str
    source_document_id: str
    source_document_name: str
    source_page: int = 1
    supporting_text: str
    referenced_drawing: str | None = None
    referenced_revision: str | None = None
    related_element_ids: list[str] = Field(default_factory=list)
    condition_type: str  # numeric_max, numeric_min, revision_match, continuity, clearance, document_required
    operator: str | None = None  # <=, >=, ==, !=, intersects_none
    expected_value: Any = None
    observed_value: Any = None
    evidence_status: ReviewState = ReviewState.supported_by_available_evidence
    recorded_revision: str = "REV-06"
    recorded_at: str = Field(default_factory=utc_now_iso)
    dependencies: list[str] = Field(default_factory=list)
    reassessment_history: list[dict[str, Any]] = Field(default_factory=list)
    info_category: InfoCategory = InfoCategory.explicit_condition


# 11. Dependency
class Dependency(BaseModel):
    id: str
    project_id: str
    source_id: str
    target_id: str
    relation: RelationType
    revision_id: str
    provenance: dict[str, Any] = Field(default_factory=dict)
    info_category: InfoCategory = InfoCategory.observed_property
    created_at: str = Field(default_factory=utc_now_iso)


# 12. DesignChange
class DesignChange(BaseModel):
    id: str
    project_id: str
    from_revision_id: str
    to_revision_id: str
    element_id: str
    element_type: str
    element_name: str
    discipline: str
    change_type: Literal["added", "removed", "relocated", "resized", "text_modified", "unchanged"]
    declared: bool
    stated_revision_note: str
    previous_value: dict[str, Any] = Field(default_factory=dict)
    current_value: dict[str, Any] = Field(default_factory=dict)
    delta_m: float | None = None
    affected_geometry: Geometry | None = None
    color_code: str = "purple"  # red, green, orange, purple
    explanation: str = ""
    detection_method: str = "geometry_comparison"


# 13. PublicInfrastructureAsset
class PublicInfrastructureAsset(BaseModel):
    id: str
    project_id: str
    asset_type: str  # pavement, pedestrian_route, accessible_route, crossing, water_corridor, electrical_corridor, emergency_corridor
    name: str
    operator: str  # Municipality, RTA, DEWA, Civil Defence (Synthetic)
    geometry: Geometry
    protected: bool = True
    vertical_depth_available: bool = False
    attributes: dict[str, Any] = Field(default_factory=dict)


# 14. CommunityImpact
class CommunityImpact(BaseModel):
    domain: Literal[
        "pedestrian_connectivity",
        "accessibility",
        "public_utilities",
        "emergency_access",
        "sustainability_rework",
    ]
    title: str
    status: ImpactStatus
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    affected_element_ids: list[str] = Field(default_factory=list)
    evidence_limitations: list[str] = Field(default_factory=list)
    disclaimer: str = ""


# 15. ReviewFinding
class ReviewFinding(BaseModel):
    id: str
    project_id: str
    finding_key: str
    revision_id: str
    title: str
    element_affected: str
    element_id: str | None = None
    discipline: str
    previous_observed_value: Any = None
    current_observed_value: Any = None
    original_condition: str = ""
    condition_id: str | None = None
    source_document_id: str | None = None
    source_document_name: str = ""
    source_page: int = 1
    supporting_text: str = ""
    reason_for_reassessment: str
    recommended_action: str
    verification_status: ReviewState = ReviewState.reassessment_required
    info_category: InfoCategory = InfoCategory.observed_property
    prior_resolutions: list[dict[str, Any]] = Field(default_factory=list)
    linked_response_id: str | None = None
    engineer_note: str = ""
    severity: Literal["low", "medium", "high"] = "high"
    updated_at: str = Field(default_factory=utc_now_iso)


# 16. CoordinationTask
class CoordinationTask(BaseModel):
    id: str
    project_id: str
    finding_id: str | None = None
    title: str
    discipline: str
    description: str
    status: ReviewState = ReviewState.awaiting_response
    required_evidence: str = ""
    draft_request: str = ""
    assigned_role: str = ""
    linked_document_ids: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


# 17. AuthorityResponse
class AuthorityResponse(BaseModel):
    id: str
    project_id: str
    document_id: str | None = None
    title: str
    issuing_discipline: str
    referenced_drawing: str | None = None
    referenced_revision: str | None = None
    response_text: str
    classification: Literal[
        "complete_response",
        "conditional_response",
        "irrelevant_response",
        "superseded_evidence",
        "insufficient_response",
    ]
    extracted_conditions: list[str] = Field(default_factory=list)
    target_finding_id: str | None = None
    recommended_state: ReviewState = ReviewState.awaiting_response
    explanation: str = ""
    is_fictional_demo: bool = True
    inference_mode: str = "deterministic_fallback"
    created_at: str = Field(default_factory=utc_now_iso)


# 18. DesignAlternative
class DesignAlternative(BaseModel):
    id: str
    label: str
    driveway_center_x_m: float
    driveway_width_m: float
    feasible: bool
    hard_constraint_violations: list[str] = Field(default_factory=list)
    objective_score: float | None = None
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    community_impacts: list[CommunityImpact] = Field(default_factory=list)
    affected_decision_ids: list[str] = Field(default_factory=list)
    affected_document_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    ranking_reason: str = ""
    geometry: Geometry
    disclaimer: str = "Preliminary engineering scenario — subject to professional review."


# 19. DesignScenario
class DesignScenario(BaseModel):
    id: str
    project_id: str
    base_revision_id: str
    name: str
    natural_language_request: str | None = None
    requested_center_x_m: float | None = None
    requested_width_m: float = 6.0
    weights: dict[str, float] = Field(default_factory=dict)
    alternatives: list[DesignAlternative] = Field(default_factory=list)
    selected_alternative_id: str | None = None
    applied: bool = False
    inference_mode: str = "deterministic_fallback"
    created_at: str = Field(default_factory=utc_now_iso)


# 20. AgentExecution
class AgentExecution(BaseModel):
    id: str
    project_id: str
    goal: str
    revision_id: str
    status: Literal["completed", "stopped_max_steps", "failed"] = "completed"
    inference_mode: str = "deterministic_fallback"
    provider: str = "deterministic_fallback"
    steps: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""
    findings_created: int = 0
    tasks_created: int = 0
    started_at: str = Field(default_factory=utc_now_iso)
    completed_at: str = Field(default_factory=utc_now_iso)


# 21. AuditEvent
class AuditEvent(BaseModel):
    id: str
    project_id: str
    event_type: str
    actor: str = "plotline_system"
    detail: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


# 22. BenchmarkCase
class BenchmarkCase(BaseModel):
    id: str
    category: str
    held_out: bool = False
    title: str
    description: str
    domain_tags: list[str] = Field(default_factory=list)
    input_payload: dict[str, Any] = Field(default_factory=dict)


# 23. BenchmarkResult
class BenchmarkResult(BaseModel):
    run_id: str
    system_name: str
    timestamp: str = Field(default_factory=utc_now_iso)
    total_cases: int
    held_out_cases: int
    metrics: dict[str, Any] = Field(default_factory=dict)
    category_breakdown: dict[str, Any] = Field(default_factory=dict)
    per_case_logs: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
