import { useEffect, useState } from 'react';
import { Printer, ShieldCheck, Languages, ClipboardCheck, Archive } from 'lucide-react';
import type { V2Workspace, ChangesResponse, CommunityImpactResponse, AgentRun, ScenarioResult } from '../types';
import { SiteCanvas } from '../components/SiteCanvas';
import { api, jsonPost } from '../api';
import { useLang } from '../i18n';

interface PilotScoreResult {
  is_synthetic_preset: boolean;
  important_issues_missed: number;
  issues_incorrectly_cleared: number;
  minutes_to_review: number;
  manual_baseline_minutes: number;
  minutes_saved: number;
  speedup_factor: number;
  total_expected_issues: number;
  breakdown?: Array<{
    key: string;
    title: string;
    important: boolean;
    expected_status: string;
    plotline_status: string;
    outcome: 'matched' | 'missed' | 'incorrectly_cleared';
  }>;
  note: string;
}

interface PassportData {
  bundle_sha256: string;
  short_code: string;
  generated_at: string;
  readiness: string;
  hashes: Record<string, string>;
  counts: { documents: number; findings_total: number; findings_open: number; findings_resolved: number };
  bilingual: {
    en: { title: string; subtitle: string; verdict: string; disclaimer: string };
    ar: { title: string; subtitle: string; verdict: string; disclaimer: string };
  };
}

function HashMatrixSvg({ hash }: { hash: string }) {
  // Deterministic 11x11 tamper-evident verification matrix derived from the SHA-256 hex digest
  const cells: React.ReactNode[] = [];
  const size = 11;
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) {
      const finder =
        (r < 3 && c < 3) ||
        (r < 3 && c >= size - 3) ||
        (r >= size - 3 && c < 3);
      const idx = (r * size + c) % Math.max(1, hash.length);
      const bit = parseInt(hash[idx] || '0', 16) % 2 === 1;
      if (finder || bit) {
        cells.push(<rect key={`${r}-${c}`} x={c * 8 + 4} y={r * 8 + 4} width={7} height={7} rx={1.2} fill={finder ? '#2156d9' : '#101b31'} />);
      }
    }
  }
  return (
    <svg viewBox="0 0 96 96" width={88} height={88} aria-label="SHA-256 passport verification matrix" style={{ background: '#ffffff', border: '1px solid var(--border)', borderRadius: 8, flexShrink: 0 }}>
      {cells}
    </svg>
  );
}

export function ReviewReport({ workspace, changes, impact, agentRuns, scenario, registers }: { registers?: React.ReactNode; workspace: V2Workspace; changes: ChangesResponse | null; impact: CommunityImpactResponse | null; agentRuns: AgentRun[]; scenario: ScenarioResult | null }) {
  const { lang } = useLang();
  const [passport, setPassport] = useState<PassportData | null>(null);
  const [passportLang, setPassportLang] = useState<'en' | 'ar'>(lang);
  const [pilotScore, setPilotScore] = useState<PilotScoreResult | null>(null);
  const [reviewMinutes, setReviewMinutes] = useState(4.2);
  const [engineerInput, setEngineerInput] = useState('');
  const [pilotError, setPilotError] = useState('');

  useEffect(() => {
    setPassportLang(lang);
  }, [lang]);

  useEffect(() => {
    let cancelled = false;
    api<PassportData>(`/api/v2/projects/${workspace.project.id}/passport`)
      .then(res => { if (!cancelled) setPassport(res); })
      .catch(() => { if (!cancelled) setPassport(null); });
    api<PilotScoreResult>(`/api/v2/projects/${workspace.project.id}/pilot-score`, jsonPost({ minutes: reviewMinutes, manual_baseline_minutes: 45 }))
      .then(res => { if (!cancelled) setPilotScore(res); })
      .catch(() => { if (!cancelled) setPilotScore(null); });
    return () => { cancelled = true; };
  }, [workspace.project.id, workspace.project.active_revision_id, workspace.findings.length]);

  const recalcPilot = (customLines?: string) => {
    setPilotError('');
    const raw = (customLines !== undefined ? customLines : engineerInput).trim();
    const parsedIssues = raw
      ? raw
          .split('\n')
          .map(line => line.trim())
          .filter(Boolean)
          .map((line, idx) => {
            const parts = line.split('|').map(s => s.trim());
            const title = parts[0] || `Issue ${idx + 1}`;
            const key = parts[1] || title;
            const expected = (parts[2] || 'open').toLowerCase() === 'resolved' ? 'resolved' : 'open';
            const important = (parts[3] || 'important').toLowerCase() !== 'minor';
            return { key, title, important, expected_status: expected };
          })
      : undefined;
    api<PilotScoreResult>(
      `/api/v2/projects/${workspace.project.id}/pilot-score`,
      jsonPost({ minutes: reviewMinutes, manual_baseline_minutes: 45, ...(parsedIssues ? { issues: parsedIssues } : {}) }),
    )
      .then(setPilotScore)
      .catch(e => setPilotError(e instanceof Error ? e.message : 'Unable to score checklist.'));
  };

  const loadSampleEngineerList = () => {
    const sample = [
      'Accessible Pedestrian Route requires reassessment | COND-ACC-01 | open | important',
      'Main Vehicle Driveway requires reassessment | COND-RTA-01 | open | important',
      'Water Corridor requires reassessment | COND-UTIL-01 | open | important',
    ].join('\n');
    setEngineerInput(sample);
    recalcPilot(sample);
  };

  const active = workspace.active_revision;
  const base = workspace.revisions.find(r => r.id === changes?.from_revision_id) || workspace.revisions.find(r => r.is_baseline);
  const run = agentRuns.find(r => r.revision_id === active?.id && !r.synthetic_isolated_demo);
  return <article className="review-report">
    <div className="report-toolbar no-print" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 14 }}>
      <button className="pl-btn primary" onClick={() => window.print()}><Printer size={16}/> Print / Save PDF</button>
      <a className="pl-btn" href={`/api/v2/projects/${workspace.project.id}/export-bundle`} download>
        <Archive size={16} /> Download Pre-Submission Bundle (.zip)
      </a>
      {passport && (
        <button className="pl-btn" onClick={() => setPassportLang(l => l === 'en' ? 'ar' : 'en')}>
          <Languages size={16} /> {passportLang === 'en' ? 'عرض بالعربية (AR)' : 'Switch to English (EN)'}
        </button>
      )}
    </div>

    {passport && (
      <section className="pl-card" style={{ marginBottom: 18 }} dir={passportLang === 'ar' ? 'rtl' : 'ltr'}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
          <div style={{ flex: '1 1 320px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
              <ShieldCheck size={17} color="#475569" />
              <strong style={{ color: 'var(--ink)', fontSize: 17 }}>{passport.bilingual[passportLang].title}</strong>
              <span className={`pl-badge ${passport.readiness === 'ready_for_submission_check' ? 'ok' : 'warn'}`}>{passport.bilingual[passportLang].verdict}</span>
            </div>
            <p className="pl-muted" style={{ margin: '0 0 8px', fontSize: 14 }}>{passport.bilingual[passportLang].subtitle}</p>
            <div className="pl-mono" style={{ fontSize: 13, color: 'var(--ink)', background: 'var(--surface-alt)', padding: '8px 10px', borderRadius: 6, border: '1px solid var(--border)' }}>
              <div><strong>Passport ID:</strong> {passport.short_code} · <strong>Docs:</strong> {passport.counts.documents} · <strong>Open Findings:</strong> {passport.counts.findings_open} · <strong>Resolved:</strong> {passport.counts.findings_resolved}</div>
              <div style={{ marginTop: 4, wordBreak: 'break-all' }}><strong>SHA-256:</strong> {passport.bundle_sha256}</div>
            </div>
            <p className="pl-muted" style={{ margin: '6px 0 0', fontSize: 12 }}>{passport.bilingual[passportLang].disclaimer}</p>
          </div>
          <HashMatrixSvg hash={passport.bundle_sha256} />
        </div>
      </section>
    )}

    {pilotScore && (
      <section className="pl-card" style={{ marginBottom: 18 }}>
        <div className="pl-card-head" style={{ marginBottom: 10 }}>
          <h3 style={{ margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <ClipboardCheck size={17} color="#475569" /> Review scorecard
          </h3>
          <span className="pl-badge neutral">{pilotScore.is_synthetic_preset ? 'Synthetic Walkthrough' : 'Consultant Labels'}</span>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12, marginBottom: 10 }}>
          <div style={{ padding: 14, borderRadius: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)' }}>
            <div className="pl-muted" style={{ fontSize: 13 }}>Important Issues Missed</div>
            <div style={{ fontSize: 28, fontWeight: 700, color: pilotScore.important_issues_missed === 0 ? '#147a52' : '#b94738' }}>
              {pilotScore.important_issues_missed}
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)' }}>
            <div className="pl-muted" style={{ fontSize: 13 }}>Issues Incorrectly Cleared</div>
            <div style={{ fontSize: 28, fontWeight: 700, color: pilotScore.issues_incorrectly_cleared === 0 ? '#147a52' : '#b94738' }}>
              {pilotScore.issues_incorrectly_cleared}
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)' }}>
            <div className="pl-muted" style={{ fontSize: 13 }}>Minutes to Review</div>
            <div style={{ fontSize: 28, fontWeight: 700, color: '#2156d9' }}>
              {pilotScore.minutes_to_review} min
            </div>
            <div className="pl-muted" style={{ fontSize: 12 }}>vs. {pilotScore.manual_baseline_minutes} min manual ({pilotScore.speedup_factor}× faster)</div>
          </div>
        </div>
        <div className="no-print" style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0, fontSize: 14 }}>
            Recorded review minutes:
            <input type="number" step="0.5" min="0.5" max="240" value={reviewMinutes} onChange={e => setReviewMinutes(Number(e.target.value) || 1)} style={{ width: 80 }} />
          </label>
          <button type="button" className="pl-btn sm" onClick={() => recalcPilot()}>Update Scorecard</button>
        </div>
        <details className="no-print" style={{ marginTop: 8, marginBottom: 8 }}>
          <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: 14, color: 'var(--accent)' }}>
            Compare against independent engineer checklist (Pilot Ground-Truth Evaluator)
          </summary>
          <div style={{ marginTop: 10, padding: 12, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8 }}>
            <p className="pl-muted" style={{ fontSize: 13.5, marginBottom: 8 }}>
              Enter one engineer-identified issue per line as <code>Title | Condition/Keyword | open or resolved | important or minor</code> to score Plotline against an independent consultant review.
            </p>
            <textarea
              className="pl-textarea"
              rows={4}
              value={engineerInput}
              onChange={e => setEngineerInput(e.target.value)}
              placeholder="Water Corridor requires reassessment | COND-UTIL-01 | open | important"
              style={{ marginBottom: 8 }}
            />
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button type="button" className="pl-btn sm primary" onClick={() => recalcPilot()}>Score Plotline vs. Engineer</button>
              <button type="button" className="pl-btn sm" onClick={loadSampleEngineerList}>Load sample Dubai engineer checklist (3 issues)</button>
              {engineerInput && <button type="button" className="pl-btn sm" onClick={() => { setEngineerInput(''); recalcPilot(''); }}>Reset to preset</button>}
            </div>
            {pilotError && <p role="alert" style={{ marginTop: 8 }}>{pilotError}</p>}
            {pilotScore.breakdown && pilotScore.breakdown.length > 0 && (
              <div className="pl-table-wrap" style={{ marginTop: 10 }}>
                <table className="pl-table">
                  <thead>
                    <tr><th>Engineer Issue</th><th>Expected</th><th>Plotline Status</th><th>Outcome</th></tr>
                  </thead>
                  <tbody>
                    {pilotScore.breakdown.map((b, i) => (
                      <tr key={`${b.key}-${i}`}>
                        <td>{b.title}</td>
                        <td>{b.expected_status}</td>
                        <td>{b.plotline_status}</td>
                        <td>
                          <span className={`pl-badge ${b.outcome === 'matched' ? 'ok' : 'err'}`}>
                            {b.outcome === 'matched' ? 'Matched' : b.outcome === 'missed' ? 'Missed' : 'Incorrectly cleared'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </details>
        <p className="pl-muted" style={{ margin: 0, fontSize: 13 }}>{pilotScore.note}</p>
      </section>
    )}

    <header><p className="library-kicker">Plotline / Engineering review</p><h1>{workspace.project.name}</h1><p>{workspace.project.id} · {base?.revision_code || 'No baseline'} → {active?.revision_code || 'No active revision'}</p><p>{workspace.project.is_demo ? 'FICTIONAL DEMONSTRATION DOCUMENT - NOT AN OFFICIAL APPROVAL.' : 'Preliminary engineering review requiring professional confirmation.'}</p><p>Prepared {new Date().toLocaleDateString()}</p></header>
    {registers}
    <section><h2>Revision comparison</h2><p>{changes?.stated_revision_note || 'No revision comparison available'}</p>{active && <SiteCanvas siteGeometry={active.site_geometry} baselineGeometry={base?.site_geometry}/>}</section>
    <section className="source-drawings"><h2>Source drawings</h2>{workspace.documents.filter(d=>d.role!=="supporting"&&(d.revision_id===base?.id||d.revision_id===active?.id)).map(d=><figure key={d.id}><figcaption>{d.revision_id} · {d.title} · page {d.selected_page||1}</figcaption><img style={{maxWidth:"100%",maxHeight:"60vh"}} alt={d.title} src={'/api/v2/documents/'+d.id+'/pages/'+(d.selected_page||1)}/></figure>)}</section>
    <section><h2>Detected changes</h2>{changes?.changes.length ? changes.changes.map(c => <p key={c.id}><strong>{c.declared ? 'Declared' : 'Undeclared'} · {c.element_name}</strong> — {c.explanation}</p>) : <p>No changes reported for the available comparison.</p>}</section>
    <section><h2>Conditions and findings</h2>{!workspace.findings.some(f=>f.revision_id===active?.id)&&<p>No engineering findings recorded for this revision.</p>}{workspace.findings.filter(f => f.revision_id === active?.id).map(f => <div className="report-entry" key={f.id}><h3>{f.title}</h3><p>{f.verification_status.replaceAll('_',' ')} · {f.reason_for_reassessment}</p><p>{f.original_condition}</p><p>Evidence: {f.source_document_name || 'Unavailable'}{f.source_page ? `, page ${f.source_page}` : ''}</p><p>{f.recommended_action}</p></div>)}</section>
    <section><h2>Public infrastructure and accessibility</h2>{impact?.domains.map(d => <div className="report-entry" key={d.domain}><h3>{d.title}</h3><p>{d.status.replaceAll('_',' ')} · {d.summary}</p>{d.evidence_limitations.map((l,i) => <p key={i}>{l}</p>)}</div>)}{impact?.missing_evidence.map((m,i) => <p key={i}>Missing: {m}</p>)}</section>
    <section><h2>Investigation</h2>{run?<p>{run.inference_provenance==='live_model'?'Model-assisted':'Local'} review · {run.status.replaceAll('_',' ')} · {run.steps.length} checks recorded.</p>:<p>No saved review for this revision.</p>}</section>
    <section><h2>Design alternatives</h2>{scenario && scenario.base_revision_id === active?.id ? [...scenario.alternatives,...(scenario.provisional_alternatives || [])].map(a => <div key={a.id}><h3>{a.label}</h3><p>{a.candidate_status || (a.feasible ? 'Feasible' : 'Not verified')} · {a.ranking_reason}</p><p>{a.missing_evidence.join('; ')}</p></div>) : <p>No candidate assessment for this revision.</p>}</section>
    <section><h2>Human review and decision history</h2>{workspace.findings.filter(f=>f.engineer_note).map(f=><div className="report-entry" key={f.id}><h3>{f.title}</h3><p>{f.verification_status.replaceAll('_',' ')} · {f.engineer_note}</p></div>)} {workspace.events.filter(e=>e.actor==='engineer').map(e=><p key={e.id}>{new Date(e.created_at).toLocaleString()} · {e.event_type.replaceAll('_',' ')}</p>)}</section>
    <section><h2>Review limitations</h2><p>Findings relate to supplied evidence and configured engineering assumptions. Absence of a detected conflict does not establish compliance. Human engineering review is required before any consequential action.</p></section>
  </article>;
}
