import {Comparison} from '../Comparison'
import { useEffect, useState } from 'react';
import { Bot, Eye, Layers, AlertTriangle, CheckCircle2, LoaderCircle, Upload, Download, Box, Radar } from 'lucide-react';
import type { V2Workspace, ChangesResponse, AgentRun } from '../types';
import { SiteCanvas, drivewayDimensions } from '../components/SiteCanvas';
import { Site3DView } from '../components/Site3DView';
import { NeighborRadarView } from '../components/NeighborRadarView';
import { api, jsonPost } from '../api';
import { InvestigationProgress, type InvestigationJob } from '../features/InvestigationProgress';

interface Props {
  workspace: V2Workspace;
  changes: ChangesResponse | null;
  agentRuns: AgentRun[];
  busy: boolean;
  job?: InvestigationJob | null;
  onCancelJob?: () => void;
  onActivateRevision: (revId: string) => void;
  onRefresh:()=>void;
  modelOptions?: React.ReactNode;
  onRunAgent: (goal?: string, executionMode?: string, provider?: string) => void;
  onResumeAgent?: (runId: string) => void;
  onOpenDoc: (docId: string, title?: string,page?:number) => void;
  onUploadRevision: (payload: { revision_code: string; stated_description: string; save_as_draft?: boolean; site_geometry: Record<string, any> }) => void;
  onPromoteDraft?: (
    revId: string,
    forceReconcile?: boolean,
    extra?: {
      expected_active_revision_id?: string | null;
      expected_active_fingerprint?: string;
      expected_draft_revision_id?: string;
      expected_draft_fingerprint?: string;
      expected_reconciliation_fingerprint?: string;
      conflict_resolutions?: Record<string, string>;
    },
  ) => void;
  onDiscardDraft?: (revId: string) => void;
}

export function DesignWorkspaceView({
  workspace, changes, agentRuns, busy, job, onCancelJob, onRefresh, onActivateRevision, modelOptions, onRunAgent, onResumeAgent, onOpenDoc, onUploadRevision, onPromoteDraft, onDiscardDraft,
}: Props) {
  const [viewMode, setViewMode] = useState<'canvas' | '3d' | 'radar' | 'overlay' | 'sidebyside'>('canvas');
  const [inspectorWidth, resizeInspector] = useState(29);
  const [focusDrawing, setFocusDrawing] = useState(false);
  const [changeFilter, setChangeFilter] = useState<'all' | 'undeclared' | 'declared'>('all');
  const [selectedEl, setSelectedEl] = useState<string>('EL-DRIVEWAY');
  const [showImport, setShowImport] = useState<boolean>(!workspace.active_revision);
  const usedCodes = new Set([...workspace.revisions, ...(workspace.draft_revisions || [])].map(r => r.revision_code.trim().toUpperCase()));
  function nextCode() {
    let n = 1;
    for (const code of usedCodes) {
      if (/^R[0-9]{1,10}$/.test(code)) n = Math.max(n, Number(code.slice(1)) + 1);
    }
    return 'R' + String(n).padStart(2, '0');
  }
  const [revCode, setRevCode] = useState(nextCode);
  const duplicate = usedCodes.has(revCode.trim().toUpperCase());
  const invalidCode = duplicate || !revCode.trim() || revCode.trim().length > 24;
  useEffect(() => {
    if (usedCodes.has(revCode.trim().toUpperCase())) {
      setRevCode(nextCode());
      setRevNote('');
    }
  }, [JSON.stringify([...usedCodes])]);
  const [revNote, setRevNote] = useState<string>('');
  const [geomJson, setGeomJson] = useState<string>('');
  const [valMsg, setValMsg] = useState<string>('');
  const [valOk, setValOk] = useState<boolean | null>(null);
  const [reconPreview, setReconPreview] = useState<any | null>(null);
  const [conflictChoices, setConflictChoices] = useState<Record<string, string>>({});

  useEffect(() => {
    setReconPreview(null);
    setConflictChoices({});
  }, [workspace.project.active_revision_id, workspace.draft_revisions]);

  async function loadReconPreview(revId: string, choices?: Record<string, string>) {
    try {
      const res = await api<any>(
        `/api/v2/projects/${workspace.project.id}/revisions/${revId}/reconcile-preview`,
        jsonPost({ conflict_resolutions: choices ?? {}, replace_all_from_draft: false }),
      );
      setReconPreview(res);
      if (!choices) setConflictChoices({});
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Failed to load reconciliation preview.');
    }
  }
  const [agentGoal, setAgentGoal] = useState<string>('');

  const [importMode, setImportMode] = useState<'pdf' | 'json'>('pdf');
  const [pageNumber,setPageNumber]=useState(1);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfExtraction, setPdfExtraction] = useState<any | null>(null);
  const [pdfRoleOverrides, setPdfRoleOverrides] = useState<Record<string, string>>({});
  const [pdfScalePtPerM, setPdfScalePtPerM] = useState<string>('');
  const [pdfPlotWidthM, setPdfPlotWidthM] = useState<string>('');
  const [pdfObjSearch, setPdfObjSearch] = useState<string>('');
  const [pdfObjFilter, setPdfObjFilter] = useState<'all' | 'mapped' | 'ambiguous' | 'unassigned'>('all');
  const [pdfPreviewStale, setPdfPreviewStale] = useState<boolean>(false);
  const [pdfBusy, setPdfBusy] = useState<boolean>(false);
const [panel,setPanel]=useState('Changes');
  const extractPdf = async () => {
    if (!pdfFile) return;
    setPdfBusy(true);
    setValMsg('');
    try {
      const fd = new FormData();
      fd.append('file', pdfFile);fd.append('page_number',String(pageNumber));
      const calOvr: Record<string, any> = {};
      if (pdfScalePtPerM.trim()) calOvr.pt_per_m = Number(pdfScalePtPerM.trim());
      if (pdfPlotWidthM.trim()) calOvr.plot_width_m = Number(pdfPlotWidthM.trim());
      if (Object.keys(calOvr).length > 0) fd.append('calibration_override_json', JSON.stringify(calOvr));
      if (Object.keys(pdfRoleOverrides).length > 0) fd.append('role_overrides_json', JSON.stringify(pdfRoleOverrides));
      const resp = await fetch(`/api/v2/projects/${workspace.project.id}/pdf/extract`, { method: 'POST', body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data?.detail || 'PDF extraction failed.');
      setPdfExtraction(data);
      setPdfPreviewStale(false);
      if (!revCode.trim() && data.metadata?.revision_code && !usedCodes.has(data.metadata.revision_code.toUpperCase())) setRevCode(data.metadata.revision_code);
      if (!revNote.trim() && data.metadata?.stated_description) setRevNote(data.metadata.stated_description);
      setValOk(Boolean(data.calibration_confirmed && data.site_geometry));
      setValMsg(
        data.calibration_confirmed
          ? `Extracted ${data.extracted_roles?.length || 0} element(s) via ${data.calibration?.calibration_method} (${data.input_mode}).`
          : `Manual review required: ${(data.warnings || data.errors || ['uncalibrated']).join('; ')}`,
      );
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'PDF extraction failed.');
    } finally {
      setPdfBusy(false);
    }
  };

  const commitPdf = async (asDraft = false) => {
    if (!pdfExtraction?.upload_id) return;
    setPdfBusy(true);
    try {
      const calOvr: Record<string, any> = {};
      if (pdfScalePtPerM.trim()) calOvr.pt_per_m = Number(pdfScalePtPerM.trim());
      if (pdfPlotWidthM.trim()) calOvr.plot_width_m = Number(pdfPlotWidthM.trim());
      const res = await api<any>(`/api/v2/projects/${workspace.project.id}/pdf/commit-revision`, jsonPost({
        upload_id: pdfExtraction.upload_id, page_number:pageNumber,
        revision_code: revCode.trim() || 'R01',
        stated_description: revNote.trim(),
        drawing_id: pdfExtraction.metadata?.drawing_id || revCode.trim(),
        save_as_draft: asDraft,
        confirmed_by_engineer: Object.keys(pdfRoleOverrides).length > 0 || Object.keys(calOvr).length > 0,
        calibration_override: Object.keys(calOvr).length > 0 ? calOvr : null,
        role_overrides: Object.keys(pdfRoleOverrides).length > 0 ? pdfRoleOverrides : null,
      }));
      setValOk(true);
      setValMsg(`Committed vector PDF revision ${res.revision_id} (${res.input_mode}). `);
      setPdfExtraction(null);
      setPdfFile(null);
      setPdfRoleOverrides({});
      if(asDraft)onRefresh();else onActivateRevision(res.revision_id);
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Commit failed.');
    } finally {
      setPdfBusy(false);
    }
  };

  const downloadJson = () => {
    if (!geomJson.trim()) return;
    const blob = new Blob([geomJson], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${revCode || 'site'}_geometry.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const validateJson = async () => {
    try {
      const parsed = JSON.parse(geomJson);
      const res = await api<any>(`/api/v2/projects/${workspace.project.id}/validate-geometry`, jsonPost({ site_geometry: parsed }));
      setValOk(Boolean(res.valid));
      setValMsg(res.valid ? `Valid geometry (${res.frontage_status}, ${res.frontages?.length || 0} permitted frontage(s)).` : `Invalid: ${(res.errors || []).join('; ')}`);
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Invalid JSON.');
    }
  };

  const submitImport = (asDraft = false) => {
    try {
      const parsed = JSON.parse(geomJson);
      onUploadRevision({ revision_code: revCode.trim() || 'R01', stated_description: revNote.trim(), save_as_draft: asDraft, site_geometry: parsed });
      setValMsg('');
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Invalid JSON.');
    }
  };

  const drafts = workspace.draft_revisions || [];
  const draftsPanel = drafts.length > 0 ? (
    <div className="pl-card" style={{ marginBottom: 16 }}>
      <div className="pl-card-head">
        <h3>Isolated Drafts ({drafts.length})</h3>
        <span className="pl-badge neutral">Active revision unchanged until promoted</span>
      </div>
      {drafts.map(d => {
        const lstate = d.lifecycle_state || 'draft';
        const errs = d.validation_summary?.errors || [];
        return (
          <div key={d.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '8px 0', borderBottom: '1px solid var(--border)', flexWrap: 'wrap' }}>
            <div>
              <strong className="pl-mono">{d.id}</strong>{' '}
              <span className={`pl-badge ${lstate === 'validation_failed' ? 'err' : 'warn'}`}>{lstate}</span>
              {d.is_stale && <span className="pl-badge err" style={{ marginLeft: 4 }}>Stale Draft</span>}
              <div className="pl-muted" style={{ fontSize: 14 }}>{d.stated_description || 'No description'}</div>
              {d.is_stale && d.stale_reason && <div style={{ fontSize: 14, color: 'var(--red)', marginTop: 2 }}>{d.stale_reason}</div>}
              {errs.length > 0 && <div style={{ fontSize: 14, color: 'var(--red)' }}>{errs.join('; ')}</div>}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {onPromoteDraft && lstate !== 'validation_failed' && (
                <button className="pl-btn sm primary" disabled={busy} onClick={() => {if(confirm("Promote this draft to the active revision?"))onPromoteDraft(d.id, false)}}>Promote</button>
              )}
              {onPromoteDraft && lstate !== 'validation_failed' && d.is_stale && (
                <>
                  <button className="pl-btn sm" disabled={busy} onClick={() => void loadReconPreview(d.id)}>Preview Reconciliation</button>
                  <button
                    className="pl-btn sm"
                    disabled={busy || reconPreview?.draft_revision_id !== d.id}
                    title={reconPreview?.draft_revision_id !== d.id ? 'Click Preview Reconciliation first' : 'Reconcile and promote using reviewed preview'}
                    onClick={() => {
                      const extra = reconPreview?.draft_revision_id === d.id
                        ? {
                            expected_active_revision_id: reconPreview.current_revision_id,
                            expected_active_fingerprint: reconPreview.current_active_fingerprint,
                            expected_draft_revision_id: reconPreview.draft_revision_id,
                            expected_draft_fingerprint: reconPreview.draft_fingerprint,
                            expected_reconciliation_fingerprint: reconPreview.reconciliation_fingerprint,
                            conflict_resolutions: conflictChoices,
                          }
                        : {};
                      onPromoteDraft(d.id, true, extra);
                      setReconPreview(null);
                    }}
                  >
                    Reconcile &amp; Promote
                  </button>
                </>
              )}
              {onDiscardDraft && (
                <button className="pl-btn sm danger" disabled={busy} onClick={() => onDiscardDraft(d.id)}>Discard</button>
              )}
            </div>
          </div>
        );
      })}
      {reconPreview && (
        <div style={{ marginTop: 10, padding: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 6, fontSize: 14 }}>
          <div style={{ fontWeight: 700, marginBottom: 4 }}>
            3-Way Reconciliation Preview: <span className="pl-mono">{reconPreview.draft_revision_id}</span> (base: {reconPreview.base_revision_id || 'none'} → current: {reconPreview.current_revision_id || 'none'})
          </div>
          <div>Retained from current: <span className="pl-mono">{(reconPreview.retained_from_current || []).join(', ') || 'none'}</span></div>
          <div>Applied from draft: <span className="pl-mono">{(reconPreview.applied_from_draft || []).join(', ') || 'none'}</span></div>
          {(reconPreview.conflicts || []).length > 0 && (
            <div style={{ marginTop: 6 }}>
              <strong style={{ color: 'var(--red)' }}>Conflicts requiring explicit resolution:</strong>
              {reconPreview.conflicts.map((c: any) => (
                <div key={c.layer} style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
                  <span className="pl-mono">{c.layer} ({c.conflict_type})</span>
                  <select
                    className="pl-select"
                    style={{ width: 170 }}
                    value={conflictChoices[c.layer] || ''}
                    onChange={e => {
                      const next = { ...conflictChoices, [c.layer]: e.target.value };
                      setConflictChoices(next);
                      void loadReconPreview(reconPreview.draft_revision_id, next);
                    }}
                  >
                    <option value="">Select resolution…</option>
                    <option value="keep_current">Keep Current</option>
                    <option value="apply_draft">Apply Draft</option>
                  </select>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  ) : null;

  const importPanel = (
    <div className="pl-card" style={{ marginBottom: 16 }}>
      <div className="pl-card-head">
        <h3>Drawing Ingestion & Revision Upload</h3>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <button className={`pl-btn sm ${importMode === 'pdf' ? 'primary' : ''}`} onClick={() => setImportMode('pdf')}>Vector PDF</button>
          <button className={`pl-btn sm ${importMode === 'json' ? 'primary' : ''}`} onClick={() => setImportMode('json')}>Geometry JSON</button>
          {importMode === 'json' && (
            <>
              {geomJson && <button className="pl-btn sm" onClick={downloadJson}><Download size={12} /> Download JSON</button>}
            </>
          )}
        </div>
      </div>
      <div className="pl-grid pl-grid-2" style={{ marginBottom: 8 }}>
        <div>
          <label className="pl-label">Revision code</label>
          <input className="pl-input" value={revCode} onChange={e => setRevCode(e.target.value)} placeholder="e.g. R01" maxLength={24} />
          {duplicate && <span role="alert">Revision already saved. <button type="button" onClick={()=>setRevCode(nextCode())}>Use {nextCode()}</button></span>}
        </div>
        <div>
          <label className="pl-label">Stated revision description</label>
          <input className="pl-input" value={revNote} onChange={e => setRevNote(e.target.value)} placeholder="e.g. Minor internal bedroom modification" />
        </div>
      </div>
      {importMode === 'pdf' ? (
        <div>
          <div className="pl-grid pl-grid-2" style={{ marginBottom: 8 }}>
            <div>
              <label className="pl-label">Upload supported vector engineering PDF</label>
              <label>PDF page<input className="pl-input" type="number" min="1" max="50" value={pageNumber} onChange={e=>{setPageNumber(Number(e.target.value));setPdfPreviewStale(Boolean(pdfExtraction));setPdfRoleOverrides({})}}/></label>
              <input
                type="file"
                accept=".pdf,application/pdf"
                aria-label="Upload vector PDF"
                onChange={e => {
                  const f = e.target.files?.[0] || null;
                  setPdfFile(f);
                  setPdfPreviewStale(false);
                  setPdfExtraction(null);
                  setPdfRoleOverrides({});
                }}
              />
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
              <div>
                <label className="pl-label">Manual plot width (m, optional)</label>
                <input className="pl-input" style={{ width: 140 }} value={pdfPlotWidthM} onChange={e => { setPdfPlotWidthM(e.target.value); if (pdfExtraction) setPdfPreviewStale(true); }} placeholder="e.g. 60" />
              </div>
              <div>
                <label className="pl-label">Scale pt/m (optional)</label>
                <input className="pl-input" style={{ width: 120 }} value={pdfScalePtPerM} onChange={e => { setPdfScalePtPerM(e.target.value); if (pdfExtraction) setPdfPreviewStale(true); }} placeholder="e.g. 8.2" />
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
            <button className="pl-btn sm primary" disabled={busy || pdfBusy || !pdfFile} onClick={() => void extractPdf()}>
              {pdfPreviewStale ? 'Recalculate Preview' : 'Extract Vector Geometry'}
            </button>
            <button className="pl-btn sm" disabled={invalidCode || busy || pdfBusy || !pdfExtraction?.upload_id || pdfPreviewStale} onClick={() => void commitPdf(true)}>
              Save as Draft
            </button>
            <button className="pl-btn sm primary" disabled={invalidCode || busy || pdfBusy || !pdfExtraction?.calibration_confirmed || pdfPreviewStale || (pdfExtraction?.critical_ambiguities || []).length > 0} onClick={() => void commitPdf(false)}>
              <Upload size={13} /> Confirm &amp; Save Revision
            </button>
          </div>
          {pdfPreviewStale && (
            <div className="pl-banner warn" style={{ marginBottom: 6 }}>
              <span>Page, calibration or role overrides changed. Click <strong>Recalculate Preview</strong> before committing so the preview matches backend geometry.</span>
            </div>
          )}
          {pdfExtraction && (
            <div style={{ padding: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 6, fontSize: 14 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 6, alignItems: 'center' }}>
                <span className={`pl-badge ${pdfExtraction.calibration_confirmed ? 'ok' : 'warn'}`}>{pdfExtraction.status}</span>
                <span className="pl-badge neutral">{pdfExtraction.input_mode}</span>
                {pdfExtraction.calibration?.calibration_method && (
                  <span className="pl-badge neutral">Calibration: {pdfExtraction.calibration.calibration_method}</span>
                )}
                <span className="pl-muted" style={{ fontSize: 14 }}>
                  Page {pdfExtraction.page_number}/{pdfExtraction.page_count || 1} · {(pdfExtraction.vector_objects || []).length} vector object(s)
                </span>
              </div>
              {(pdfExtraction.warnings || []).length > 0 && (
                <div className="pl-banner warn" style={{ marginBottom: 6 }}>
                  <span>{pdfExtraction.warnings.join(' · ')}</span>
                </div>
              )}
              <div style={{ display: 'flex', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                <input
                  className="pl-input"
                  style={{ width: 200, padding: '4px 7px' }}
                  placeholder="Search object ID, role or label…"
                  value={pdfObjSearch}
                  onChange={e => setPdfObjSearch(e.target.value)}
                />
                <select
                  className="pl-select"
                  style={{ width: 140, padding: '4px 6px' }}
                  aria-label="Filter vector objects"
                  value={pdfObjFilter}
                  onChange={e => setPdfObjFilter(e.target.value as any)}
                >
                  <option value="all">All ({(pdfExtraction.vector_objects || []).length})</option>
                  <option value="mapped">Mapped</option>
                  <option value="ambiguous">Ambiguous</option>
                  <option value="unassigned">Unassigned</option>
                </select>
              </div>
              <div style={{ maxHeight: 240, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 4, padding: '2px 6px', background: 'var(--surface)' }}>
                {(pdfExtraction.vector_objects || [])
                  .filter((vo: any) => {
                    const role = pdfRoleOverrides[vo.object_id] ?? vo.assigned_role ?? '';
                    if (pdfObjFilter === 'mapped' && !role) return false;
                    if (pdfObjFilter === 'ambiguous' && vo.confidence !== 'ambiguous') return false;
                    if (pdfObjFilter === 'unassigned' && role) return false;
                    const q = pdfObjSearch.trim().toLowerCase();
                    if (!q) return true;
                    return `${vo.object_id} ${role} ${(vo.contained_labels || []).join(' ')}`.toLowerCase().includes(q);
                  })
                  .map((vo: any) => (
                    <div key={vo.object_id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 0', borderBottom: '1px solid var(--border)', flexWrap: 'wrap' }}>
                      <span className="pl-mono" style={{ width: 68 }}>{vo.object_id}</span>
                      <span className={`pl-badge ${vo.confidence === 'high' || vo.confidence === 'engineer_confirmed' ? 'ok' : vo.confidence === 'ambiguous' ? 'warn' : 'neutral'}`}>
                        {vo.confidence}
                      </span>
                      <select
                        className="pl-select"
                        style={{ width: 185, padding: '3px 5px' }}
                        aria-label={`Role for ${vo.object_id}`}
                        value={pdfRoleOverrides[vo.object_id] ?? vo.assigned_role ?? ''}
                        onChange={e => {
                          setPdfRoleOverrides(prev => ({ ...prev, [vo.object_id]: e.target.value }));
                          setPdfPreviewStale(true);
                        }}
                      >
                        <option value="">unassigned</option>
                        {['plot_boundary', 'building_footprint', 'driveway', 'public_road_frontage', 'public_pavement', 'pedestrian_crossing', 'accessible_route_branch', 'pedestrian_route_main', 'water_corridor', 'electrical_corridor', 'emergency_corridor', 'parking_ramp'].map(r => (
                          <option key={r} value={r}>{r}</option>
                        ))}
                      </select>
                      <span className="pl-muted" style={{ fontSize: 14 }}>
                        {(vo.strict_labels || vo.contained_labels || []).join(', ') || vo.geom_type}
                        {vo.eng_bbox ? ` · [${vo.eng_bbox.join(', ')}] m` : ''}
                      </span>
                    </div>
                  ))}
              </div>
            </div>
          )}
          {valMsg && (
            <div className={`pl-banner ${valOk ? 'info' : 'err'}`} style={{ marginTop: 8, marginBottom: 0 }}>
              <span>{valMsg}</span>
            </div>
          )}
        </div>
      ) : (
        <>
          <div style={{ marginBottom: 8 }}>
            <label className="pl-label">Upload JSON file or edit directly</label>
            <input
              type="file"
              accept=".json,application/json"
              onChange={e => {
                const f = e.target.files?.[0];
                if (!f) return;
                f.text().then(txt => setGeomJson(txt));
              }}
            />
          </div>
          <textarea
            className="pl-textarea pl-mono"
            rows={5}
            value={geomJson}
            onChange={e => setGeomJson(e.target.value)}
            placeholder='Paste structured site_geometry JSON (units, coordinate_reference, plot_boundary, ...)'
          />
          {valMsg && (
            <div className={`pl-banner ${valOk ? 'info' : 'err'}`} style={{ marginTop: 8, marginBottom: 0 }}>
              <span>{valMsg}</span>
            </div>
          )}
          <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
            <button className="pl-btn sm" disabled={busy || !geomJson.trim()} onClick={() => void validateJson()}>Validate Geometry</button>
            <button className="pl-btn sm" disabled={busy || !geomJson.trim() || invalidCode} onClick={() => submitImport(true)}>
              Save as Draft
            </button>
            <button className="pl-btn sm primary" disabled={busy || !geomJson.trim() || invalidCode} onClick={() => submitImport(false)}>
              <Upload size={13} /> {workspace.revisions.length === 0 ? 'Upload Baseline Revision' : 'Upload Revision'}
            </button>
          </div>
        </>
      )}
    </div>
  );

  const activeRev = workspace.active_revision;
  const baseRev = workspace.revisions.find(r => r.is_baseline === 1) || workspace.revisions[0];

  if (!activeRev || !baseRev) {
    return (
      <div>
        <div className="pl-page-header">
          <div>

<h1>Baseline drawing</h1>
          </div>
        </div>
        <div className="pl-banner info" style={{ marginBottom: 14 }}>
          <span style={{ flex: 1 }}>This project has no established baseline. Upload and validate a baseline before comparing revisions.</span>
        </div>
        {importPanel}
        {job && onCancelJob && <InvestigationProgress job={job} onCancel={onCancelJob}/>}
        {draftsPanel}
      </div>
    );
  }

  const filteredChanges = (changes?.changes || []).filter(c =>
    changeFilter === 'all' ? true : changeFilter === 'undeclared' ? !c.declared : c.declared
  );
  const latestRun = agentRuns.find(r => r.revision_id === activeRev.id);
  const interpretation=latestRun?.final_model_synthesis_accepted && latestRun.inference_provenance==='validated_live_inference'
    ? latestRun.final_assessment?.model_interpretation : undefined;
  const priorities=[...new Set((interpretation?.rendered_items||[]).map(item=>
    (item.priority==='high'?'High priority: ':'')+(item.interpretation_type||'review evidence').replaceAll('_',' ')
  ))];
  const readableFinding=(summary:string)=>summary
    .replace(/^[^:]+:\s*[a-z]+(?:_[a-z]+)+\s*[^a-zA-Z0-9]+/,'')
    .replace('synthetic 2.0 m threshold','2.0 m test threshold (not a regulatory limit)');
  const checks = [
    ['Accessibility','evaluate_accessibility'],
    ['Pedestrian routes','evaluate_pedestrian_connectivity'],
    ['Utilities','evaluate_utility_impacts'],
    ['Emergency access','evaluate_emergency_access']
  ].map(([label,tool])=>({label,step:latestRun?.steps.filter(s=>s.tool===tool).at(-1)}))
  const activeDims = drivewayDimensions(activeRev.site_geometry?.driveway);
  const baseDims = drivewayDimensions(baseRev.site_geometry?.driveway);
  const baselineDoc = workspace.documents.find(d => d.role!=="supporting" && d.revision_id === baseRev.id);
  const activeDoc = workspace.documents.find(d => d.role!=="supporting" && d.revision_id === activeRev.id);

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Drawings</h1>
          <p>Stated revision note for <strong>{activeRev.revision_code}</strong>: “{activeRev.stated_description}”</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <select
            className="pl-select"
            style={{ width: 250 }}
            aria-label="Select revision"
            value={activeRev.id}
            disabled={busy}
            onChange={e => onActivateRevision(e.target.value)}
          >
            {workspace.revisions.map(r => (
              <option key={r.id} value={r.id}>{r.revision_code}</option>
            ))}
          </select>
          <button className="pl-btn sm" onClick={() => setShowImport(v => !v)}>
            <Upload size={13} /> {showImport ? 'Hide Import' : 'Import Revision'}
          </button>
        </div>
      </div>

      {showImport && importPanel}
      {draftsPanel}

      {changes?.has_undeclared_changes && (
        <div className="pl-banner warn">
          <AlertTriangle size={16} />
          <span>
            <strong>Undeclared modification detected:</strong> {changes.undeclared_count} geometric change(s) are not disclosed in the stated revision note (“{changes.stated_revision_note}”).
          </span>
        </div>
      )}

      {/* View mode switcher */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        <button className={`pl-btn sm ${viewMode === 'canvas' ? 'primary' : ''}`} onClick={() => setViewMode('canvas')}><Layers size={13} /> Geometry</button>
        <button className={`pl-btn sm ${viewMode === '3d' ? 'primary' : ''}`} onClick={() => setViewMode('3d')}><Box size={13} /> 3D Site &amp; Utilities</button>
        <button className={`pl-btn sm ${viewMode === 'radar' ? 'primary' : ''}`} onClick={() => setViewMode('radar')}><Radar size={13} /> Neighbor Radar</button>
        <button className={`pl-btn sm ${viewMode === 'overlay' ? 'primary' : ''}`} onClick={() => setViewMode('overlay')}><Eye size={13} /> Differences</button>
        <button className={`pl-btn sm ${viewMode === 'sidebyside' ? 'primary' : ''}`} onClick={() => setViewMode('sidebyside')}>Side by side</button>
        {!focusDrawing && <label className="resizeInspector">Inspector width <input type="range" min="24" max="48" value={inspectorWidth} onChange={event=>resizeInspector(Number(event.target.value))}/></label>}
        <button className="pl-btn sm" aria-pressed={focusDrawing} onClick={() => setFocusDrawing(v => !v)}>{focusDrawing ? 'Show inspector' : 'Focus drawing'}</button>
      </div>

      <div style={{"--inspector-width":inspectorWidth+"%"} as React.CSSProperties} className={`workspace-grid ${focusDrawing ? 'drawing-focus' : ''}`}>
        <div>
          {viewMode === 'canvas' && (
            <SiteCanvas
              siteGeometry={activeRev.site_geometry}
              baselineGeometry={baseRev.site_geometry}
              undeclaredDriveway={Boolean(changes?.changes?.some(c => !c.declared && c.element_id === "EL-DRIVEWAY"))}
              onSelectElement={id=>{setSelectedEl(id);setPanel('Properties')}}
              selectedElementId={selectedEl}
            />
          )}
          {viewMode === '3d' && (
            <Site3DView
              projectId={workspace.project.id}
              revisionId={activeRev.id}
              siteGeometry={activeRev.site_geometry}
              baselineGeometry={baseRev.site_geometry}
              undeclaredDriveway={Boolean(changes?.changes?.some(c => !c.declared && c.element_id === "EL-DRIVEWAY"))}
            />
          )}
          {viewMode === 'radar' && (
            <NeighborRadarView projectId={workspace.project.id} revisionId={activeRev.id} />
          )}
          {(viewMode === 'overlay' || viewMode === 'sidebyside') && <Comparison key={[viewMode,baseRev.id,activeRev.id].join(':')} left={baselineDoc} right={activeDoc} overlay={viewMode==='overlay'} open={onOpenDoc}/>}
        </div>
        {/* Right inspector panel */}
        <div className="workspace-inspector" hidden={focusDrawing}>
<div className="tabs">{['Changes','Properties','Evidence','Ask Plotline'].map(n=><button key={n} aria-pressed={panel===n} onClick={()=>setPanel(n)}>{n}</button>)}</div>
{panel==='Evidence' && <section className="pl-card"><h3>Source documents</h3>{workspace.documents.map(d=><button key={d.id} className="rowlink" onClick={()=>onOpenDoc(d.id,d.title,d.selected_page)}>{d.title || d.drawing_id || d.id}</button>)}{!workspace.documents.length && <p>No documents linked.</p>}</section>}
          {panel==='Ask Plotline' && job && job.status!=='completed' && onCancelJob && <InvestigationProgress job={job} onCancel={onCancelJob}/>}

          <div hidden={panel!=="Changes"} className="pl-card">
            <div className="pl-card-head">
              <h3>Detected Changes ({filteredChanges.length})</h3>
              <select className="pl-select" style={{ width: 125, padding: '4px 6px' }} value={changeFilter} onChange={e => setChangeFilter(e.target.value as any)}>
                <option value="all">All</option>
                <option value="undeclared">Undeclared</option>
                <option value="declared">Declared</option>
              </select>
            </div>
            {filteredChanges.map(ch => (
              <div key={ch.id} style={{ padding: '9px 0', borderBottom: '1px solid var(--border)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 3 }}>
                  <button className="studio-change-select" onClick={() => {setPanel("Properties");setSelectedEl(ch.element_id);setViewMode('canvas');}}>{ch.element_name}</button>
                  <span className={`pl-badge ${ch.declared ? 'warn' : 'purple'}`}>{ch.declared ? 'DECLARED' : 'UNDECLARED'}</span>
                </div>
                <details className="change-explanation"><summary>{typeof ch.delta_m === 'number' ? `Displacement: ${ch.delta_m.toFixed(1)} m` : String(ch.change_type).replace(/_/g,' ')} · Evidence</summary><p className="pl-muted">{ch.explanation}</p></details>
              </div>
            ))}
            {!filteredChanges.length && <p className="pl-muted" style={{ fontSize: 14 }}><CheckCircle2 size={13} style={{ verticalAlign: 'middle' }} /> No changes match the selected filter.</p>}
          </div>

<section hidden={panel!=='Ask Plotline'} className="pl-card"><h3>Ask Plotline</h3><textarea className="pl-input" aria-label="Review question" value={agentGoal} onChange={e=>setAgentGoal(e.target.value)} placeholder="What changed in this revision?"/>{modelOptions}<button className="pl-btn primary" disabled={busy} onClick={()=>onRunAgent(agentGoal.trim()||undefined)}>Run review</button></section>
          <div hidden={panel!=="Properties"} className="pl-card">
            <div className="pl-card-head">
              <h3>Selected Element</h3>
              <span className="pl-mono pl-badge neutral">{selectedEl}</span>
            </div>
            <div style={{ fontSize: 14 }}>
              {selectedEl === 'EL-DRIVEWAY' && (
                <>
                  <p><strong>Main Vehicle Driveway</strong></p>
                  <p className="pl-muted">Centre X: {activeDims ? activeDims.center.toFixed(1) + " m" : "Unknown"} · Width: {activeDims ? activeDims.width.toFixed(1) + " m" : "Unknown"}</p>
                  <p className="pl-muted">Baseline X: {baseDims ? baseDims.center.toFixed(1) + " m" : "Unknown"}</p>
                </>
              )}
              {selectedEl !== 'EL-DRIVEWAY' && <p className="pl-muted">Selected supplied geometry. See layer details and engineering findings for available evidence.</p>}
            </div>
          </div>

          {panel==='Ask Plotline' && latestRun && !['queued','running'].includes(job?.status||'') && <section className="pl-card review-result">
            <h3>Review findings</h3>
            <p>{latestRun.inference_provenance==='validated_live_inference' ?
              (latestRun.investigation_trace?.actual_provider || latestRun.provider) + (latestRun.final_model_synthesis_accepted
                ? ' · Verified model summary' : (latestRun.model_selected_validated_tools||0)>0
                ? ' · Model selected checks, local summary' : ' · Response received, local findings only') :
              ['deepseek','nvidia','groq','gemini'].includes(latestRun.investigation_trace?.requested_provider||latestRun.provider) ? 'No verified provider response. Local findings only.' : 'Local checks'} · {activeRev.revision_code}</p>
            <details><summary>Review question</summary><p>{latestRun.goal}</p></details>
            {priorities.length>0 && <ul>{priorities.map(priority=><li key={priority}>{priority}</li>)}</ul>}
            {(changes?.changes||[]).slice(0,3).map(c=><p key={c.id}>{c.element_name}{typeof c.delta_m==='number'?' moved '+c.delta_m.toFixed(1)+' m':' changed'}. {c.declared?'Listed in the revision note.':'Missing from the revision note.'}</p>)}
            {latestRun.final_assessment?.authoritative_assessment?.authoritative_summary && <p>{readableFinding(latestRun.final_assessment.authoritative_assessment.authoritative_summary)}</p>}
            {checks.map(({label,step})=><div key={label} style={{padding:'9px 0',borderTop:'1px solid var(--border)'}}>
              <strong>{label}</strong>
              <div>{!step?'Not checked in this review':step.execution_status==='succeeded' && !['tool_error','malformed_output'].includes(step.observation_status||'') ? readableFinding(step.summary||'No conclusion recorded'):'Unable to verify. Inspect evidence.'}</div>
            </div>)}
            <button className="pl-btn" onClick={()=>setPanel('Evidence')}>Inspect evidence</button>
            <details><summary>Technical details and review steps</summary>
            {interpretation?.summary && <p>{interpretation.summary}</p>}
            <p>Validated model-selected checks: {latestRun.model_selected_validated_tools ?? 0}</p>
            {latestRun.investigation_trace?.synthesis_calls!=null && <p>Summary requests: {latestRun.investigation_trace.synthesis_calls}. {latestRun.investigation_trace.synthesis_reason}</p>}
            {latestRun ? (
              <div>
                <p style={{ fontSize: 14, marginBottom: 6 }}><strong>{latestRun.summary}</strong></p>
                {latestRun.investigation_trace && (
                  <details style={{ marginBottom: 6, fontSize: 14 }}>
                    <summary className="pl-muted" style={{ cursor: 'pointer' }}>Technical provenance &amp; provider details</summary>
                    <div className="pl-muted" style={{ marginTop: 4 }}>
                      Requested: <span className="pl-mono">{latestRun.investigation_trace.requested_provider || latestRun.provider}</span>
                      {' · '}Actual: <span className="pl-mono">{latestRun.investigation_trace.actual_provider || latestRun.provider}</span>
                      {latestRun.investigation_trace.model ? ` (${latestRun.investigation_trace.model})` : ''}
                      {' · '}HTTP: <span className="pl-mono">{latestRun.investigation_trace.actual_http_attempts ?? 0}</span>
                      {' · '}OK: <span className="pl-mono">{latestRun.investigation_trace.successful_generation_count ?? 0}</span>
                      {latestRun.investigation_trace.token_usage && typeof latestRun.investigation_trace.token_usage.total_tokens === 'number'
                        ? ` · Tokens: ${latestRun.investigation_trace.token_usage.input_tokens ?? '–'}/${latestRun.investigation_trace.token_usage.output_tokens ?? '–'} (${latestRun.investigation_trace.token_usage.total_tokens})`
                        : ''}
                      {latestRun.inference_provenance ? ` · Proof: ${latestRun.inference_provenance}` : ''}
                      {typeof latestRun.investigation_trace.remaining_calls === 'number' ? ` · Rem: ${latestRun.investigation_trace.remaining_calls}` : ''}
                      {typeof latestRun.investigation_trace.duration_ms === 'number' ? ` · ${latestRun.investigation_trace.duration_ms.toFixed(0)} ms` : ''}
                    </div>
                  </details>
                )}
                {latestRun.requested_execution_mode && latestRun.requested_execution_mode !== latestRun.execution_mode && (
                  <div className="pl-muted" style={{ fontSize: 14, marginBottom: 6 }}>
                    Requested: <span className="pl-mono">{latestRun.requested_execution_mode}</span> · Actual: <span className="pl-mono">{latestRun.execution_mode}</span>
                    {latestRun.fallback_reason ? ` (${latestRun.fallback_reason})` : ''}
                  </div>
                )}
                {!latestRun.synthetic_isolated_demo && onResumeAgent && (latestRun.stopping_reason === 'insufficient_evidence' || latestRun.status === 'awaiting_evidence' || latestRun.status === 'partially_completed') && (
                  <button className="pl-btn sm primary" style={{ marginBottom: 8 }} disabled={busy} onClick={() => onResumeAgent(latestRun.id)}>
                    Resume investigation with new evidence
                  </button>
                )}
                {(latestRun as any).investigation_state?.objective_outcomes && (
                  <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', marginBottom: 8 }}>
                    {Object.entries((latestRun as any).investigation_state.objective_outcomes as Record<string, string>).map(([k, v]) => (
                      <span key={k} className={`pl-badge ${v === 'satisfied' ? 'ok' : v.startsWith('blocked') ? 'err' : 'warn'}`}>{k}: {v}</span>
                    ))}
                  </div>
                )}
                {latestRun.final_assessment && (
                  <div style={{ marginBottom: 8, padding: 8, background: 'var(--surface-alt)', borderRadius: 6, border: '1px solid var(--border)', fontSize: 14 }}>
                    <div style={{ fontWeight: 700, marginBottom: 3 }}>
                      Authoritative Assessment ({latestRun.final_assessment.grounding_status || 'verified_observation_backed'})
                    </div>
                    {latestRun.final_assessment.authoritative_assessment?.conclusion_categories && (
                      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginBottom: 4 }}>
                        {latestRun.final_assessment.authoritative_assessment.conclusion_categories.map((cat) => (
                          <span key={cat} className={`pl-badge ${cat === 'observed_geometric_conflict' ? 'err' : cat === 'insufficient_evidence' || cat === 'unverified_condition' ? 'warn' : 'neutral'}`} style={{ fontSize: 14 }}>
                            {cat}
                          </span>
                        ))}
                      </div>
                    )}
                    {latestRun.final_assessment.outcome && (
                      <div style={{ marginBottom: 4 }}>{latestRun.final_assessment.outcome}</div>
                    )}
                    {latestRun.final_assessment.model_interpretation?.summary && (
                      <div className="pl-muted" style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Model-selected investigation priorities (server-rendered):</strong> {latestRun.final_assessment.model_interpretation.summary}
                      </div>
                    )}
                    {(latestRun.final_assessment.confirmed_contradictions || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong style={{ color: 'var(--red)' }}>Confirmed evidence contradictions:</strong>
                        {(latestRun.final_assessment.confirmed_contradictions || []).map((c, idx) => (
                          <div key={c.contradiction_id || idx} className="pl-muted">• {c.deterministic_explanation}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.proposed_discrepancies || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Proposed discrepancies (requires review):</strong>
                        {(latestRun.final_assessment.proposed_discrepancies || []).map((d, idx) => (
                          <div key={idx} className="pl-muted">• {(d.evidence_ids || []).join(', ')}: {d.reason}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.missing_information || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Missing evidence:</strong>
                        {(latestRun.final_assessment.missing_information || []).slice(0, 3).map((m, idx) => (
                          <div key={idx} className="pl-muted">• {m}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.required_human_review || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Professional review required:</strong>
                        {(latestRun.final_assessment.required_human_review || []).slice(0, 2).map((r, idx) => (
                          <div key={idx} className="pl-muted">• {r}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.recommended_actions || []).slice(0, 2).map((act, idx) => (
                      <div key={idx} className="pl-muted">• {act}</div>
                    ))}
                    {!latestRun.synthetic_isolated_demo && (latestRun.final_assessment.supporting_citations || []).length > 0 && (
                      <div style={{ marginTop: 4, display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                        {(latestRun.final_assessment.supporting_citations || []).slice(0, 4).map((cit) => (
                          <button
                            key={cit.evidence_id}
                            className="pl-btn sm"
                            style={{ fontSize: 14, padding: '2px 5px' }}
                            onClick={() => cit.evidence_id.startsWith('DOC-') ? onOpenDoc(cit.evidence_id, cit.document_title) : undefined}
                          >
                            {cit.evidence_id}{cit.revision_id ? ` (${cit.revision_id})` : ''}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {latestRun.steps.slice(0, 8).map(st => (
                  <div className="pl-timeline-item" key={st.step} style={{ padding: '6px 0' }}>
                    <span className="pl-timeline-dot" />
                    <div>
                      <div className="pl-mono" style={{ fontWeight: 700, fontSize: 14 }}>
                        {st.tool}{' '}
                        {st.execution_status === 'failed' && <span className="pl-badge err">failed</span>}
                        {st.observation_status === 'invalid_request' && <span className="pl-badge err">invalid_request</span>}
                      </div>
                      <div className="pl-muted" style={{ fontSize: 14 }}>{st.summary}</div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="pl-muted" style={{ fontSize: 14 }}>Click “Investigate with Agent” to run the adaptive tool workflow.</p>
            )}
          </details></section>}
        </div>
      </div>
    </div>
  );
}
