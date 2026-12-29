import { useEffect, useState } from 'react';
import { Sparkles, CheckCircle2, XCircle, ArrowRight } from 'lucide-react';
import type { V2Workspace, ScenarioResult, DesignAlternative, CommunityImpactResponse } from '../types';
import { SiteCanvas, drivewayDimensions, geometryBounds } from '../components/SiteCanvas';

interface Props {
  workspace: V2Workspace;
  scenario: ScenarioResult | null;
  impact: CommunityImpactResponse | null;
  busy: boolean;
  onSimulate: (centerX: number, width: number) => void;
  onNlSimulate: (text: string) => void;
  onApplyScenario: (scenarioId: string, altId: string) => void;
}

export function DesignAlternativesView({ workspace, scenario, impact, busy, onSimulate, onNlSimulate, onApplyScenario }: Props) {
  const activeDv = workspace.active_revision?.site_geometry?.driveway;
  const dims = drivewayDimensions(activeDv);
  const baseline = workspace.revisions.find(r => r.is_baseline === 1);
  const baseDims = drivewayDimensions(baseline?.site_geometry?.driveway);
  const plot = geometryBounds(workspace.active_revision?.site_geometry?.plot_boundary);
  const [reqX, setReqX] = useState<number>(dims?.center ?? 0);
  const [widthM, setWidthM] = useState<number>(dims?.width ?? 0);
  const [nlText, setNlText] = useState('Find an entrance location that preserves the accessible pedestrian route.');
  const [showCandidate, setShowCandidate] = useState(false);
  const [previewAlt, setPreviewAlt] = useState<DesignAlternative | null>(null);

  useEffect(() => {
    setReqX(dims?.center ?? 0); setWidthM(dims?.width ?? 0); setPreviewAlt(null); setShowCandidate(false);
  }, [workspace.project.id, workspace.active_revision?.id]);
  useEffect(() => {
    if (scenario && scenario.base_revision_id === workspace.active_revision?.id) {
      setReqX(scenario.requested_center_x_m); setWidthM(scenario.requested_width_m); setPreviewAlt(null); setShowCandidate(true);
    }
  }, [scenario?.id]);
  if (!workspace.active_revision || !dims || !plot) {
    return (
      <div className="pl-card">
        <h2>Project Setup Required</h2>
        <p className="pl-muted" style={{ marginTop: 8 }}>Upload valid baseline site geometry with driveway and plot boundary in Design Workspace before simulating driveway alternatives.</p>
      </div>
    );
  }

  const selected = showCandidate ? ((previewAlt && [...(scenario?.alternatives || []), ...(scenario?.provisional_alternatives || [])].find(a => a.id === previewAlt.id)) || scenario?.alternatives?.[0] || null) : null;
  const currentDomains = Object.fromEntries((impact?.domains || []).map(d => [d.domain, d]));
  const fmt = (v: unknown) => typeof v === "number" ? v.toFixed(1) + " m²" : "Unknown";

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Design alternatives</h1>
          <p>Save a verified proposal as a draft, then review it in Drawings before promotion.</p>
        </div>
      </div>

      <div className="workspace-grid">
        <SiteCanvas
          siteGeometry={workspace.active_revision.site_geometry}
          baselineGeometry={baseline?.site_geometry}
          draggable
          onDrivewayCenterChange={x => {setReqX(x); setShowCandidate(false)}}
          requestedPosition={!showCandidate ? {center:reqX,width:widthM}:undefined}
          candidateDriveway={selected ? { center_x_m: selected.driveway_center_x_m, width_m: selected.driveway_width_m, label: selected.label, feasible: selected.feasible, geometry: (selected.geometry as any)?.frontage_id === "FRT-UNVERIFIED" ? undefined : selected.geometry } : undefined}
        />

        <div className="workspace-inspector scenario-inspector">
      {/* Controls */}
      <section className="pl-card scenario-controls">
        <div className="scenario-control-fields">
          <div>
            <label className="pl-label">Natural language modification request</label>
            <div style={{ display: 'flex', gap: 8 }}>
              <input className="pl-input" value={nlText} onChange={e => setNlText(e.target.value)} placeholder="e.g. Move the driveway six metres east" />
              <button className="pl-btn primary" disabled={busy || !nlText.trim()} onClick={() => onNlSimulate(nlText)}>
                <Sparkles size={14} /> Run
              </button>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
              {[
                'Find an entrance location that preserves the accessible pedestrian route',
                'Move the driveway six metres east',
                'Minimise interference with public infrastructure',
              ].map((q, i) => (
                <button key={i} className="pl-btn sm" onClick={() => setNlText(q)}>{q.slice(0, 34)}…</button>
              ))}
            </div>
          </div>

          <div>
            <div className="pl-grid pl-grid-2" style={{ gap: 10 }}>
              <div>
                <label className="pl-label">Requested centre X (m): {reqX.toFixed(1)}</label>
                <input aria-label="Requested centre X" type="range" min={plot[0]} max={plot[2]} step={0.5} value={reqX} onChange={e => {setReqX(Number(e.target.value));setShowCandidate(false)}} style={{ width: '100%' }} />
              </div>
              <div>
                <label className="pl-label">Driveway width (m): {widthM.toFixed(1)}</label>
                <input aria-label="Driveway width" type="range" min={0.5} max={Math.max(0.5, plot[2] - plot[0])} step={0.5} value={widthM} onChange={e => {setWidthM(Number(e.target.value));setShowCandidate(false)}} style={{ width: '100%' }} />
              </div>
            </div>
            <div style={{ marginTop: 10, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button className="pl-btn primary" disabled={busy} onClick={() => onSimulate(reqX, widthM)}>
                Find a less disruptive driveway configuration
              </button>
              <button className="pl-btn" disabled={!baseDims} onClick={() => { if(baseDims) { setReqX(baseDims.center); setWidthM(baseDims.width); setPreviewAlt(null); setShowCandidate(false); } }}>Restore Baseline</button>
            </div>
          </div>
        </div>
      </section>


          <div className="pl-card">
            <div className="pl-card-head">
              <h3>Ranked Candidates {scenario ? `(${scenario.feasible_count} feasible of ${scenario.total_positions_evaluated})` : ''}</h3>
              {scenario && <span className="pl-badge neutral">Isolated scenario</span>}
            </div>
            {scenario?.explanation && <div className="pl-banner warn">{scenario.explanation}</div>}
            {scenario?.alternatives.map((alt, i) => (
              <div
                key={alt.id}
                onClick={() => {setPreviewAlt(alt);setShowCandidate(true)}}
                style={{
                  padding: 12, borderRadius: 6, marginBottom: 8, cursor: 'pointer',
                  border: selected?.id === alt.id ? '2px solid var(--accent)' : '1px solid var(--border)',
                  background: selected?.id === alt.id ? 'var(--accent-soft)' : 'var(--surface)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <strong style={{ fontSize: 14 }}>#{i + 1} · {alt.feasible ? `Candidate at X=${alt.driveway_center_x_m.toFixed(2)} m (w=${alt.driveway_width_m.toFixed(2)} m)` : alt.label}</strong>
                  <span className={`pl-badge ${alt.feasible ? 'ok' : 'err'}`}>
                    {alt.feasible ? <CheckCircle2 size={11} /> : <XCircle size={11} />}
                    {alt.feasible ? `J=${alt.objective_score?.toFixed(3)}` : 'INFEASIBLE'}
                  </span>
                </div>
                <p className="pl-muted" style={{ fontSize: 14 }}>{alt.ranking_reason}</p>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 8 }}>
                  <span className="pl-muted" style={{ fontSize: 14 }}>{alt.affected_document_ids.length} doc review(s) · {alt.affected_decision_ids.length} decision(s)</span>
                  {alt.feasible && (
                    <button
                      className="pl-btn sm primary"
                      disabled={busy || scenario.applied}
                      onClick={e => { e.stopPropagation(); if(confirm("Save this alternative for review in Drawings?")) onApplyScenario(scenario.id, alt.id); }}
                    >
                      {scenario.applied ? 'Applied' : <>Save as draft <ArrowRight size={12} /></>}
                    </button>
                  )}
                </div>
              </div>
            ))}
            {!scenario && <p className="pl-muted" style={{ fontSize: 14 }}>Run the natural language prompt or click “Generate 3 Feasible Candidates” to evaluate valid frontage positions.</p>}
            {scenario && scenario.feasible_count === 0 && (scenario.provisional_alternatives || []).length > 0 && (
              <div style={{ marginTop: 12, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 6 }}>
                  Provisional Non-Worsening Options (NOT Verified Feasible)
                </div>
                <p className="pl-muted" style={{ fontSize: 14, marginBottom: 8 }}>
                  Driveway relocation alone cannot resolve pre-existing or unverified accessibility deficiencies.
                  These options are displayed separately for manual engineering review and cannot be applied as verified alternatives.
                </p>
                {(scenario.provisional_alternatives || []).map((alt) => (
                  <div
                    key={alt.id}
                    onClick={() => {setPreviewAlt(alt);setShowCandidate(true)}}
                    style={{
                      padding: 10, borderRadius: 6, marginBottom: 6, cursor: 'pointer',
                      border: selected?.id === alt.id ? '2px solid var(--amber)' : '1px solid var(--border)',
                      background: 'var(--surface-alt)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
                      <strong style={{ fontSize: 14 }}>{alt.feasible ? `Candidate at X=${alt.driveway_center_x_m.toFixed(2)} m (w=${alt.driveway_width_m.toFixed(2)} m)` : alt.label}</strong>
                      <span className="pl-badge warn">{alt.candidate_status || 'provisional_incomplete_evidence'}</span>
                    </div>
                    <p className="pl-muted" style={{ fontSize: 14 }}>{alt.ranking_reason}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="pl-disclaimer" style={{ marginTop: 0 }}>
            All generated alternatives are <strong>preliminary engineering scenarios subject to professional review</strong>.
          </div>
        </div>
      </div>
      {/* Before-and-After Comparison Table */}
      {scenario && scenario.alternatives.length > 0 && (
        <div className="pl-card" style={{ marginTop: 16 }}>
          <div className="pl-card-head">
            <h3>Before-and-After Engineering Comparison</h3>
            <span className="pl-badge neutral">{scenario.feasible_count} feasible of {scenario.total_positions_evaluated} evaluated</span>
          </div>
          <div className="pl-table-wrap">
            <table className="pl-table">
              <thead>
                <tr>
                  <th>Configuration</th>
                  <th>Centre X</th>
                  <th>Width</th>
                  <th>Crossing Overlap</th>
                  <th>Water Overlap</th>
                  <th>Accessible Route</th>
                  <th>Emergency</th>
                  <th>Reviews</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                <tr style={{ background: 'var(--surface-alt)' }}>
                  <td><strong>Current ({workspace.active_revision.revision_code})</strong></td>
                  <td className="pl-mono">{dims.center.toFixed(1)} m</td>
                  <td className="pl-mono">{dims.width.toFixed(1)} m</td>
                  <td className="pl-mono">{fmt(currentDomains.pedestrian_connectivity?.metrics?.pedestrian_crossing_overlap_sqm)}</td>
                  <td className="pl-mono">{fmt(currentDomains.public_utilities?.metrics?.water_corridor_overlap_sqm)}</td>
                  <td>{String(currentDomains.accessibility?.metrics?.connectivity_status || "Unknown").replace(/_/g," ")}</td>
                  <td>{currentDomains.emergency_access?.metrics?.corridor_unobstructed === true ? "Clear in 2D" : "Review"}</td>
                  <td>—</td>
                  <td><span className="pl-badge neutral">Active</span></td>
                </tr>
                {scenario.alternatives.map((alt, i) => {
                  const doms = Object.fromEntries((alt.community_impacts || []).map(d => [d.domain, d]));
                  const xOv = doms.pedestrian_connectivity?.metrics?.pedestrian_crossing_overlap_sqm;
                  const wOv = doms.public_utilities?.metrics?.water_corridor_overlap_sqm;
                  const accSt = doms.accessibility?.metrics?.connectivity_status || doms.accessibility?.status || '—';
                  const emgSt = doms.emergency_access?.metrics?.corridor_unobstructed === true ? 'Clear in 2D' : (doms.emergency_access?.status || '—');
                  return (
                    <tr key={alt.id} style={{ cursor: 'pointer', fontWeight: selected?.id === alt.id ? 700 : 400 }} onClick={() => {setPreviewAlt(alt);setShowCandidate(true)}}>
                      <td>Candidate #{i + 1}</td>
                      <td className="pl-mono">{alt.driveway_center_x_m.toFixed(2)} m</td>
                      <td className="pl-mono">{alt.driveway_width_m.toFixed(2)} m</td>
                      <td className="pl-mono">{typeof xOv === 'number' ? `${xOv.toFixed(1)} m²` : '—'}</td>
                      <td className="pl-mono">{typeof wOv === 'number' ? `${wOv.toFixed(1)} m²` : '—'}</td>
                      <td>{String(accSt)}</td>
                      <td>{String(emgSt)}</td>
                      <td className="pl-mono">{alt.affected_decision_ids.length}</td>
                      <td><span className={`pl-badge ${alt.feasible ? 'ok' : 'err'}`}>{alt.feasible ? 'Feasible' : 'Infeasible'}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
