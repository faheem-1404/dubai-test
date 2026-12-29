export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${response.status}).`);
  }
  return response.json();
}

export const jsonPost = (data: unknown, method = 'POST'): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
});

export const v2DocFileUrl = (docId: string, page = 1) =>
  `/api/v2/documents/${docId}/file#page=${page}&toolbar=0&navpanes=0`;

export const v2DocPageImg = (docId: string, page = 1) =>
  `/api/v2/documents/${docId}/pages/${page}`;

export function statusLabel(state: string): string {
  const map: Record<string, string> = {
    supported_by_available_evidence: 'Supported',
    reassessment_required: 'Reassessment required',
    insufficient_evidence: 'Insufficient evidence',
    contradictory_evidence: 'Contradictory evidence',
    awaiting_response: 'Awaiting response',
    awaiting_corrected_document: 'Awaiting corrected doc',
    awaiting_engineer_confirmation: 'Ready for confirmation',
    resolved_by_engineer: 'Confirmed by engineer',
    reopened: 'Reopened',
    superseded: 'Superseded',
    no_identified_issue: 'No modelled issue',
    potential_impact_review_required: 'Potential impact — review',
    confirmed_geometric_inconsistency: 'Geometric inconsistency',
    partially_assessed: 'Partially assessed',
    invalid_geometry: 'Invalid geometry',
    manual_review_required: 'Manual review required',
    negative_response: 'Negative / rejected',
    contradictory_response: 'Contradictory response',
    irrelevant_response: 'Irrelevant response',
  };
  return map[state] || state.replace(/_/g, ' ');
}

export function statusTone(state: string): 'ok' | 'warn' | 'err' | 'purple' | 'neutral' {
  if (state === 'supported_by_available_evidence' || state === 'resolved_by_engineer' || state === 'no_identified_issue') return 'ok';
  if (state === 'reassessment_required' || state === 'reopened' || state === 'confirmed_geometric_inconsistency' || state === 'contradictory_evidence' || state === 'invalid_geometry' || state === 'negative_response' || state === 'contradictory_response') return 'err';
  if (state === 'awaiting_corrected_document' || state === 'potential_impact_review_required' || state === 'awaiting_response' || state === 'insufficient_evidence' || state === 'partially_assessed' || state === 'manual_review_required' || state === 'irrelevant_response') return 'warn';
  if (state === 'awaiting_engineer_confirmation') return 'purple';
  return 'neutral';
}
