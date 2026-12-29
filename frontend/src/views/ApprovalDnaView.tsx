import { useState } from 'react';
import { FileText, AlertCircle, CheckCircle2, Info, XCircle, Pencil } from 'lucide-react';
import type { ApprovalCondition, V2Finding } from '../types';
import { statusLabel, statusTone } from '../api';

interface Props {
  conditions: ApprovalCondition[];
  dependencyPaths?: any[];
  hasHistoricalCorrespondence?: boolean;
  findings: V2Finding[];
  staleDocs: any[];
  busy?: boolean;
  onOpenDoc: (docId: string, title?: string, page?: number) => void;
  onUpdateCondition?: (
    conditionId: string,
    patch: {
      property_key?: string;
      operator?: string;
      expected_value?: any;
      expected_unit?: string;
      verification_state?: 'verified' | 'rejected' | 'pending_review' | 'superseded';
    },
  ) => void;
}

export function ApprovalDnaView({ conditions, dependencyPaths = [], hasHistoricalCorrespondence = false, findings, staleDocs, busy = false, onOpenDoc, onUpdateCondition }: Props) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editProp, setEditProp] = useState('');
  const [editOp, setEditOp] = useState('');
  const [editVal, setEditVal] = useState('');
  const [editUnit, setEditUnit] = useState('');

  const startEdit = (c: ApprovalCondition) => {
    setEditingId(c.id);
    setEditProp(c.property_key || '');
    setEditOp(c.operator || '');
    setEditVal(c.expected_value !== null && c.expected_value !== undefined ? String(c.expected_value) : '');
    setEditUnit(c.expected_unit || 'metres');
  };

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Condition checks</h1>

        </div>
      </div>

      {!hasHistoricalCorrespondence ? (
        <div className="pl-banner info" style={{ marginBottom: 14 }}>
          <Info size={16} />
          <span>
            <strong>Historical rationale unavailable:</strong> No historical approval correspondence or NOC records exist for this project.
          </span>
        </div>
      ) : (
        <div className="pl-card" style={{ marginBottom: 16 }}>
          <div className="pl-card-head">
            <h2>Evidence-Linked Dependency Paths ({dependencyPaths.length})</h2>
            <span className="pl-badge neutral">Derived from real project records</span>
          </div>
          {dependencyPaths.map((dp: any) => (
            <div key={dp.id} className="dependency-path">
              <div className="dependency-track">
                <div><small>Historical decision</small><strong>{dp.decision_id}</strong><span>{dp.source_document_name}</span></div>
                <span className="dependency-arrow">→</span>
                <div><small>Condition / property</small><strong>{String(dp.original_property || 'Unspecified').replace(/_/g,' ')}</strong><span>{String(dp.relationship_type || '').replace(/_/g,' ')}</span></div>
                <span className="dependency-arrow">→</span>
                <div><small>Current element</small><strong>{String(dp.affected_element || 'site geometry').replace(/_/g,' ')}</strong></div>
                <span className="dependency-arrow">→</span>
                <div><small>Public consequence</small><strong>{String(dp.community_domain || 'Requires review').replace(/_/g,' ')}</strong>{dp.community_status&&<span className={`pl-badge ${statusTone(dp.community_status)}`}>{statusLabel(dp.community_status)}</span>}</div>
              </div>
              <div className="pl-muted" style={{ fontSize: 14, display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span><strong>Source:</strong> {dp.source_document_name} (rev {dp.referenced_revision}, p.{dp.source_page})</span>
                {dp.source_document_id && (
                  <button className="pl-btn sm" onClick={() => onOpenDoc(dp.source_document_id, dp.source_document_name, dp.source_page)}>
                    <FileText size={11} /> View PDF
                  </button>
                )}
              </div>
              <div style={{ marginTop: 4 }}>{dp.community_consequence}</div>
              <div className="pl-muted" style={{ fontSize: 14, marginTop: 2 }}>
                <strong>Required action:</strong> <span dir="auto">{dp.outstanding_evidence}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-card-head">
          <h2>Documented & Extracted Conditions ({conditions.length})</h2>

        </div>
        <div className="pl-table-wrap">
          <table className="pl-table">
            <thead>
              <tr>
                <th>Condition</th>
                <th>Documented Requirement</th>
                <th>Expected</th>
                <th>Observed</th>
                <th>Verification / Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {conditions.map(c => {
                const vstate = c.verification_state || 'verified';
                const isEditing = editingId === c.id;
                return (
                  <tr key={c.id}>
                    <td>
                      <span className="pl-mono" style={{ fontWeight: 700 }}>{c.id}</span>
                      <div className="pl-muted" style={{ fontSize: 14 }}>{c.referenced_drawing || '—'} · {c.referenced_revision || '—'}</div>
                      {c.property_key && <div className="pl-mono pl-muted" style={{ fontSize: 14 }}>{c.property_key}</div>}
                    </td>
                    <td>
                      <div className="pl-quote" dir="auto">{c.supporting_text}</div>
                      <div className="pl-muted" dir="auto" style={{ fontSize: 14, marginTop: 4 }}>{c.assessment_summary}</div>
                      {isEditing && onUpdateCondition && (
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                          <input className="pl-input" style={{ width: 170, padding: '4px 6px' }} value={editProp} onChange={e => setEditProp(e.target.value)} placeholder="property_key" />
                          <select className="pl-select" style={{ width: 85, padding: '4px 6px' }} value={editOp} onChange={e => setEditOp(e.target.value)}>
                            <option value=">=">&gt;=</option>
                            <option value="<=">&lt;=</option>
                            <option value="=">=</option>
                            <option value="!=">!=</option>
                            <option value=">">&gt;</option>
                            <option value="<">&lt;</option>
                          </select>
                          <input className="pl-input" style={{ width: 80, padding: '4px 6px' }} value={editVal} onChange={e => setEditVal(e.target.value)} placeholder="value" />
                          <input className="pl-input" style={{ width: 80, padding: '4px 6px' }} value={editUnit} onChange={e => setEditUnit(e.target.value)} placeholder="unit" />
                          <button
                            className="pl-btn sm primary"
                            disabled={busy}
                            onClick={() => {
                              const parsedVal = Number.isFinite(Number(editVal)) && editVal.trim() !== '' ? Number(editVal) : editVal;
                              onUpdateCondition(c.id, { property_key: editProp || undefined, operator: editOp || undefined, expected_value: parsedVal, expected_unit: editUnit || undefined });
                              setEditingId(null);
                            }}
                          >Save</button>
                          <button className="pl-btn sm" onClick={() => setEditingId(null)}>Cancel</button>
                        </div>
                      )}
                    </td>
                    <td className="pl-mono">{String(c.expected_value)}{c.expected_unit ? ` ${c.expected_unit}` : ''}</td>
                    <td className="pl-mono" style={{ fontWeight: 700 }}>{String(c.observed_value)}</td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                        <span className={`pl-badge ${vstate === 'verified' ? 'ok' : vstate === 'rejected' ? 'err' : 'warn'}`}>
                          {vstate}
                        </span>
                        <span className={`pl-badge ${statusTone(c.evidence_status)}`}>
                          {c.evidence_status === 'supported_by_available_evidence' ? <CheckCircle2 size={11} /> : <AlertCircle size={11} />}
                          {statusLabel(c.evidence_status)}
                        </span>
                      </div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                        <button className="pl-btn sm" disabled={!c.source_document_id||c.source_document_id==="MANUAL"} onClick={() => onOpenDoc(c.source_document_id, c.source_document_name, c.source_page)}>
                          <FileText size={12} /> p.{c.source_page}
                        </button>
                        {onUpdateCondition && (
                          <>
                            <button className="pl-btn sm" disabled={busy} title="Edit condition" onClick={() => startEdit(c)}>
                              <Pencil size={12} />
                            </button>
                            {vstate !== 'verified' && (
                              <button className="pl-btn sm primary" disabled={busy} onClick={() => onUpdateCondition(c.id, { verification_state: 'verified' })}>
                                Confirm
                              </button>
                            )}
                            {vstate !== 'rejected' && (
                              <button className="pl-btn sm danger" disabled={busy} onClick={() => onUpdateCondition(c.id, { verification_state: 'rejected' })}>
                                <XCircle size={11} /> Reject
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {!conditions.length && <tr><td colSpan={6} className="pl-muted">No conditions recorded for this project yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {/* Findings with Prior Resolution Preservation */}
      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-card-head">
          <h2>Active & Reopened Findings ({findings.length})</h2>
        </div>
        {findings.map(f => (
          <div key={f.id} style={{ padding: '12px 0', borderBottom: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <strong style={{ fontSize: 14 }}>{f.title}</strong>
              <span className={`pl-badge ${statusTone(f.verification_status)}`}>{statusLabel(f.verification_status)}</span>
            </div>
            <p className="pl-muted" style={{ fontSize: 14, marginTop: 4 }}>{f.reason_for_reassessment}</p>
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 6, fontSize: 14 }}>
              <span><strong>Previous:</strong> <span className="pl-mono">{String(f.previous_observed_value)}</span></span>
              <span><strong>Current:</strong> <span className="pl-mono">{String(f.current_observed_value)}</span></span>
              <span><strong>Discipline:</strong> {f.discipline}</span>
            </div>
            {f.prior_resolutions?.length > 0 && (
              <div className="pl-banner warn" style={{ marginTop: 8, marginBottom: 0 }}>
                <Info size={14} />
                <span><strong>Preserved prior engineer resolution(s):</strong> {f.prior_resolutions.length} — reopened after revision changed supporting evidence.</span>
              </div>
            )}
          </div>
        ))}
        {!findings.length && <p className="pl-muted">No active findings recorded for this revision.</p>}
      </div>

      {staleDocs.length > 0 && (
        <div className="pl-card">
          <div className="pl-card-head">
            <h3>Supporting Documents Referencing Earlier Revisions ({staleDocs.length})</h3>
          </div>
          <div className="pl-table-wrap">
            <table className="pl-table">
              <thead><tr><th>Drawing</th><th>Title</th><th>Discipline</th><th>Referenced</th><th>Action</th></tr></thead>
              <tbody>
                {staleDocs.map((d: any) => (
                  <tr key={d.document_id}>
                    <td className="pl-mono">{d.drawing_id}</td>
                    <td>{d.title}</td>
                    <td>{d.discipline}</td>
                    <td><span className="pl-badge warn">{d.referenced_revision}</span></td>
                    <td><button className="pl-btn sm" onClick={() => onOpenDoc(d.document_id, d.title)}>Inspect PDF</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
