export type InfoCategory = 'explicit_condition' | 'observed_property' | 'ai_inferred';

export type ReviewState =
  | 'supported_by_available_evidence'
  | 'reassessment_required'
  | 'insufficient_evidence'
  | 'contradictory_evidence'
  | 'awaiting_response'
  | 'awaiting_corrected_document'
  | 'awaiting_engineer_confirmation'
  | 'resolved_by_engineer'
  | 'reopened'
  | 'superseded';

export type ImpactStatus =
  | 'no_identified_issue'
  | 'potential_impact_review_required'
  | 'confirmed_geometric_inconsistency'
  | 'insufficient_evidence'
  | 'partially_assessed'
  | 'invalid_geometry'
  | 'manual_review_required';

export interface Geometry {
  type: 'Polygon' | 'MultiPolygon' | 'LineString' | 'MultiLineString' | 'Point';
  coordinates: any;
  bbox?: number[];
  area_sqm?: number;
  length_m?: number;
  center_x_m?: number;
  width_m?: number;
  diameter_mm?: number;
  voltage_kv?: number;
  min_clear_width_m?: number;
}

export interface SiteGeometry {
  plot_boundary: Geometry;
  building_footprint: Geometry;
  public_road_frontage: Geometry;
  public_pavement: Geometry;
  pedestrian_route_main: Geometry;
  accessible_route_branch: Geometry;
  pedestrian_entrance: Geometry;
  pedestrian_crossing: Geometry;
  water_corridor: Geometry;
  electrical_corridor: Geometry;
  emergency_corridor: Geometry;
  driveway: Geometry;
  parking_ramp: Geometry;
  units?: string;
  synthetic?: boolean;
}

export interface V2Project {
  id: string;
  name: string;
  location: string;
  description: string;
  active_revision_id: string;
  is_demo: number;
  is_synthetic: number;
  coordinate_reference: string;
  units: string;
  plot_width_m: number;
  plot_depth_m: number;
  metadata: Record<string, any>;
  updated_at: string;
}

export interface V2Revision {
  id: string;
  project_id: string;
  revision_code: string;
  label: string;
  stated_description: string;
  parent_revision_id: string | null;
  is_baseline: number;
  is_active: number;
  lifecycle_state?: 'draft' | 'validation_failed' | 'validated' | 'active' | 'superseded' | 'archived';
  validation_summary?: { valid?: boolean; errors?: string[]; frontage_status?: string };
  is_stale?: boolean;
  stale_reason?: string | null;
  draft_base_revision_id?: string | null;
  site_geometry: SiteGeometry;
  created_at: string;
}

export interface V2Document {
  selected_page?: number;
  id: string;
  project_id: string;
  revision_id: string;
  drawing_id: string | null;
  title: string;
  filename: string;
  discipline: string;
  role: string;
  revision_label: string;
  page_count: number;
  extraction_method: string;
  has_text: number;
  is_fictional_demo: number;
  supersedes_document_id: string | null;
  referenced_drawing: string | null;
  referenced_revision: string | null;
  created_at: string;
}

export interface V2Finding {
  id: string;
  finding_key: string;
  revision_id: string;
  title: string;
  element_affected: string;
  element_id?: string;
  discipline: string;
  previous_observed_value: any;
  current_observed_value: any;
  original_condition: string;
  condition_id?: string;
  source_document_id?: string;
  source_document_name: string;
  source_page: number;
  supporting_text: string;
  reason_for_reassessment: string;
  recommended_action: string;
  verification_status: ReviewState;
  info_category: InfoCategory;
  prior_resolutions: any[];
  linked_response_id?: string | null;
  engineer_note: string;
  severity: 'low' | 'medium' | 'high';
  updated_at: string;
}

export interface V2Task {
  id: string;
  finding_id: string | null;
  title: string;
  discipline: string;
  description: string;
  status: ReviewState;
  required_evidence: string;
  draft_request: string;
  assigned_role: string;
  created_at: string;
  updated_at: string;
}

export interface V2Event {
  id: string;
  event_type: string;
  actor: string;
  detail: string;
  metadata: Record<string, any>;
  created_at: string;
}

export interface V2Workspace {
  project: V2Project;
  active_revision: V2Revision | null;
  revisions: V2Revision[];
  draft_revisions?: V2Revision[];
  documents: V2Document[];
  findings: V2Finding[];
  tasks: V2Task[];
  events: V2Event[];
  ai_provider: {
    provider: string;
    model: string;
    status?: string;
    supported_providers?: string[];
    nvidia_model?: string;
    credentials_available?: Record<string,boolean>;
    authorized_providers?: string[];
    nvidia_synthetic_demo_enabled?: boolean;
    external_configured: boolean;
    inference_mode: string;
    privacy_note: string;
  };
}

export interface DesignChange {
  id: string;
  element_id: string;
  element_type: string;
  element_name: string;
  discipline: string;
  change_type: string;
  declared: boolean;
  stated_revision_note: string;
  previous_value: Record<string, any>;
  current_value: Record<string, any>;
  delta_m: number | null;
  color_code: string;
  explanation: string;
}

export interface ChangesResponse {
  from_revision_id: string;
  to_revision_id: string;
  stated_revision_note: string;
  comparison_status?: string;
  reason?: string;
  total_changes: number;
  declared_count: number;
  undeclared_count: number;
  has_undeclared_changes: boolean;
  changes: DesignChange[];
}

export interface ApprovalCondition {
  id: string;
  source_document_id: string;
  source_document_name: string;
  source_page: number;
  supporting_text: string;
  referenced_drawing: string | null;
  referenced_revision: string | null;
  related_element_ids: string[];
  condition_type: string;
  operator: string | null;
  expected_value: any;
  observed_value: any;
  evidence_status: ReviewState;
  verification_state?: 'unverified_extracted' | 'pending_review' | 'verified' | 'rejected' | 'superseded' | 'invalidated';
  subject_element_type?: string | null;
  property_key?: string | null;
  expected_unit?: string | null;
  unit_evaluation?: Record<string, any> | null;
  recorded_revision: string;
  reassessment_history: any[];
  info_category: InfoCategory;
  assessment_summary: string;
}

export interface CommunityDomain {
  domain: string;
  title: string;
  status: ImpactStatus;
  summary: string;
  metrics: Record<string, any>;
  affected_element_ids: string[];
  evidence_limitations: string[];
  disclaimer: string;
}

export interface CommunityImpactResponse {
  project_id: string;
  revision_id: string;
  domains: CommunityDomain[];
  missing_evidence: string[];
  transparent_comparison_index: {
    label: string;
    value: number;
    weights: Record<string, number>;
    component_penalties: Record<string, number>;
    note: string;
  };
}

export interface DesignAlternative {
  id: string;
  label: string;
  driveway_center_x_m: number;
  driveway_width_m: number;
  feasible: boolean;
  candidate_status?: string;
  accessibility_delta?: Record<string, any>;
  hard_constraint_violations: string[];
  objective_score: number | null;
  score_breakdown: Record<string, any>;
  community_impacts: CommunityDomain[];
  affected_decision_ids: string[];
  affected_document_ids: string[];
  missing_evidence: string[];
  ranking_reason: string;
  geometry: Geometry;
  disclaimer: string;
}

export interface ScenarioResult {
  id: string;
  name: string;
  base_revision_id: string;
  natural_language_request?: string | null;
  requested_center_x_m: number;
  requested_width_m: number;
  total_positions_evaluated: number;
  feasible_count: number;
  alternatives: DesignAlternative[];
  provisional_alternatives?: DesignAlternative[];
  requested_evaluation?: DesignAlternative;
  explanation?: string | null;
  applied: boolean;
  disclaimer: string;
}

export interface AgentRun {
  synthetic_isolated_demo?: boolean;
  persisted_in_workspace?: boolean;
  id: string;
  goal: string;
  revision_id: string;
  status: string;
  stopping_reason?: string;
  inference_mode: string;
  inference_provenance?: string;
  requested_execution_mode?: string;
  execution_mode?: string;
  fallback_reason?: string | null;
  rejected_actions?: Array<Record<string, any>>;
  model_turns?: number;
  final_model_synthesis_accepted?: boolean;
  model_selected_validated_tools?: number;
  deterministic_tool_executions?: number;
  plan_version?: number;
  resumed_from_run_id?: string | null;
  evidence_changed?: boolean;
  provider: string;
  provider_status?: string;
  historical_contradictions?: Array<Record<string, any>>;
  investigation_trace?: {
    investigation_id?: string;
    requested_provider?: string;
    actual_provider?: string;
    model?: string | null;
    requested_execution_mode?: string;
    actual_execution_mode?: string;
    synthesis_calls?: number;
    synthesis_reason?: string | null;
    actual_http_attempts?: number;
    successful_generation_count?: number;
    model_call_count?: number;
    remaining_calls?: number | null;
    token_usage?: Record<string, number | null> | null;
    duration_ms?: number;
    grounding_status?: string;
    final_synthesis_accepted?: boolean;
    stopping_reason?: string;
    fallback_reason?: string | null;
  };
  objective_outcomes?: Record<string, string>;
  execution_ledger?: Array<Record<string, any>>;
  decision_timeline?: Array<{ event: string; rationale: string; source: string; tool?: string; timestamp?: string }>;
  acquired_evidence?: Array<{ evidence_id: string; document_id?: string | null; document_title?: string; revision_id?: string; page_number?: number | null; excerpt?: string; applicability?: string }>;
  final_assessment?: {
    original_goal?: string;
    outcome?: string;
    authoritative_assessment?: {
      conclusion_categories?: string[];
      authoritative_summary?: string;
      domain_conclusions?: Array<Record<string, any>>;
      rendered_from_observations?: string[];
    };
    model_interpretation?: {
      summary?: string;
      rendered_items?: Array<{
        interpretation_type?: string;
        priority?: string;
        domain?: string | null;
        observation_ids?: string[];
        evidence_ids?: string[];
        rendered_description?: string;
      }>;
      prioritised_observations?: Array<any>;
      recommended_actions?: string[];
      rendering_source?: string;
    } | null;
    confirmed_contradictions?: Array<{
      contradiction_id?: string;
      verification_status?: string;
      shared_subject?: string;
      evidence_ids?: string[];
      deterministic_explanation?: string;
    }>;
    proposed_discrepancies?: Array<{
      status?: string;
      evidence_ids?: string[];
      shared_subject?: string;
      reason?: string;
    }>;
    required_human_review?: string[];
    observed_changes?: string[];
    public_infrastructure_consequences?: string[];
    accessibility_consequences?: string[];
    missing_information?: string[];
    recommended_actions?: string[];
    supporting_citations?: Array<{ evidence_id: string; document_title?: string; revision_id?: string; page_number?: number | null }>;
    grounding_status?: string;
    synthesis_source?: string;
  };
  steps: { step: number; tool: string; summary: string; timestamp: string; execution_status?: string; observation_status?: string }[];
  summary: string;
  findings_created: number;
  findings_reopened: number;
  tasks_created: number;
  started_at: string;
}
