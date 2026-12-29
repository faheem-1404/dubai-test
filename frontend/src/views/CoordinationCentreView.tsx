import { useEffect, useState } from 'react';
import { CheckCircle2, Send, AlertTriangle, FileText, ShieldAlert, Languages, Copy } from 'lucide-react';
import type { V2Workspace } from '../types';
import { api, statusLabel, statusTone } from '../api';
import { useLang } from '../i18n';

interface Props {
  workspace: V2Workspace;
  busy: boolean;
  onSubmitResponse: (findingId: string | null, preset: 'A' | 'B' | 'C' | 'D' | 'custom', discipline: string, text: string) => void;
  onConfirmFinding: (
    findingId: string,
    status: 'resolved_by_engineer' | 'reopened',
    note: string,
    confirmed: boolean,
    resolutionType?: 'evidence_backed' | 'engineer_override',
    overrideReason?: string,
  ) => void;
  onOpenDoc: (docId: string, title?: string, page?: number) => void;
}

interface EligibilityResult {
  eligible_for_evidence_backed_resolution: boolean;
  classification: string;
  blocking_reasons: string[];
  recommended_next_action: string;
  expected_drawings?: string[];
  matched_drawings?: string[];
}

export function CoordinationCentreView({ workspace, busy, onSubmitResponse, onConfirmFinding, onOpenDoc }: Props) {
  const defaultFindingId =
    workspace.findings.find(f => f.verification_status === 'reopened')?.id ||
    workspace.findings[0]?.id ||
    '';
  const [selectedFindingId, setSelectedFindingId] = useState<string>(defaultFindingId);
  const [confirmNote, setConfirmNote] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [useOverride, setUseOverride] = useState(false);
  const [overrideReason, setOverrideReason] = useState('');
  const [customText, setCustomText] = useState('');
  const [customDiscipline, setCustomDiscipline] = useState('roads');
  const { lang } = useLang();
  const [eligibility, setEligibility] = useState<EligibilityResult | null>(null);
  const [letterLang, setLetterLang] = useState<'en' | 'ar' | 'both'>(lang === 'ar' ? 'ar' : 'both');
  const [copiedLetter, setCopiedLetter] = useState(false);

  useEffect(() => {
    setLetterLang(lang === 'ar' ? 'ar' : 'both');
  }, [lang]);

  const targetId = selectedFindingId || workspace.findings[0]?.id || '';
  const targetFinding = workspace.findings.find(f => f.id === targetId);

  const activeCode = workspace.active_revision?.revision_code || 'REV-07';
  const expectedDocs = (eligibility?.expected_drawings && eligibility.expected_drawings.length > 0)
    ? eligibility.expected_drawings.join(', ')
    : `A-101 (${activeCode})`;

  const trapPresets = [
    {
      id: 'clean',
      label: 'Clean Authority Reply (Eligible)',
      tone: 'ok',
      discipline: targetFinding?.discipline || 'roads',
      text: `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL. We have reviewed updated drawing ${expectedDocs} for revision ${activeCode}. No objection to the relocated driveway access and updated road interface shown in ${activeCode}. All prior comments for this discipline are addressed.`,
    },
    {
      id: 'conditional',
      label: 'Trap: Conditional ("provided that...")',
      tone: 'warn',
      discipline: targetFinding?.discipline || 'roads',
      text: `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL. No objection to ${expectedDocs} on condition that the developer submits a verified DEWA subsurface invert depth survey and obtains separate kerb clearance prior to excavation.`,
    },
    {
      id: 'stale',
      label: 'Trap: Stale / Limited Scope ("for landscaping only")',
      tone: 'err',
      discipline: targetFinding?.discipline || 'roads',
      text: `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL. Previous clearance for landscaping only on Drawing A-101 REV-06 remains noted. Does not cover vehicle driveway relocation in ${activeCode}.`,
    },
    {
      id: 'withdrawn',
      label: 'Trap: Rescinded / Withdrawn',
      tone: 'err',
      discipline: targetFinding?.discipline || 'roads',
      text: `FICTIONAL DEMONSTRATION DOCUMENT — NOT AN OFFICIAL APPROVAL. Earlier no-objection correspondence is hereby rescinded pending full geometric resubmission and updated right-of-way review under Administrative Resolution No. 273 of 2025.`,
    },
  ];

  const enLetter = `Subject: Pre-Submission Clarification Request — ${workspace.project.name} (${activeCode})
To: ${targetFinding?.discipline === 'utilities' ? 'DEWA Infrastructure NOC Liaison' : 'RTA Right-of-Way & Access Liaison'}
Reference: ${targetFinding?.title || 'Relocated site access / supporting drawing reconciliation'} (Evidence: ${targetFinding?.source_document_name || 'Active revision'}, p.${targetFinding?.source_page || 1})

Dear Team,
Following revision ${activeCode}, Plotline flagged a potential discrepancy between the updated site geometry and earlier supporting correspondence (${targetFinding?.reason_for_reassessment || 'updated driveway location'}).
Please confirm in writing whether the earlier NOC / drawing remains valid for ${activeCode} or whether a revised Right-of-Way / Infrastructure NOC submission is required under Administrative Resolution No. 273 of 2025.

[DRAFT ONLY — Not an official submission or authority approval]`;

  const arLetter = `الموضوع: طلب توضيح ومطابقة قبل التقديم — ${workspace.project.name} (${activeCode})
إلى: ${targetFinding?.discipline === 'utilities' ? 'مسؤول تنسيق شهادات عدم الممانعة — هيئة كهرباء ومياه دبي (DEWA)' : 'مسؤول تنسيق حرم الطريق والمداخل — هيئة الطرق والمواصلات (RTA)'}
المرجع: ${targetFinding?.title || 'مراجعة تعديل موقع المدخل وتطابق المخططات الداعمة'} (صفحة ${targetFinding?.source_page || 1})

السادة المحترمون،
إلحاقاً بالتعديل الهندسي في الإصدار (${activeCode})، أظهر التدقيق المبدئي وجود اختلاف محتمل بين المخطط المحدّث والمراسلات السابقة المعتمدة.
يرجى التكرم بالإفادة خطياً عمّا إذا كانت شهادة عدم الممانعة / المخطط السابق لا يزال سارياً للإصدار (${activeCode})، أو ما إذا كان يلزم تقديم طلب مراجعة محدّث وفق أحكام القرار الإداري رقم (273) لسنة 2025 بشأن تنظيم الأعمال في حرم الطريق.

[مسودة داخلية للتنسيق فقط — ليست تقديماً رسمياً ولا موافقة حكومية]`;

  useEffect(() => {
    if (!targetId) {
      setEligibility(null);
      return;
    }
    let cancelled = false;
    api<EligibilityResult>(`/api/v2/projects/${workspace.project.id}/findings/${targetId}/eligibility`)
      .then(res => { if (!cancelled) setEligibility(res); })
      .catch(() => { if (!cancelled) setEligibility(null); });
    return () => { cancelled = true; };
  }, [workspace.project.id, targetId, targetFinding?.linked_response_id, targetFinding?.verification_status]);

  const canConfirm = useOverride
    ? confirmed && confirmNote.trim().length >= 8 && overrideReason.trim().length >= 12
    : confirmed && confirmNote.trim().length >= 8 && Boolean(eligibility?.eligible_for_evidence_backed_resolution);

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Engineering follow-up</h1>
          <p>External communications remain drafts. Findings are never closed automatically — backend eligibility verification and explicit engineer confirmation are required.</p>
        </div>
      </div>

<div className="pl-card">
  <div className="pl-card-head">
    <h3>Record a response</h3>
    <span className="pl-badge neutral">Eligibility checked</span>
  </div>
  <p className="pl-muted" style={{ fontSize: 14, marginTop: 4 }}>
    Paste an authority response or load a sample below to check whether it satisfies resolution criteria.
  </p>
  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '10px 0 14px' }}>
    {trapPresets.map(p => (
      <button
        key={p.id}
        type="button"
        className="pl-btn sm"
        onClick={() => { setCustomDiscipline(p.discipline); setCustomText(p.text); }}
      >
        {p.label.replace(/^Trap:\s*/i, '')}
      </button>
    ))}
  </div>
  <select className="pl-select" value={selectedFindingId} onChange={e=>setSelectedFindingId(e.target.value)}>{workspace.findings.map(f=><option key={f.id} value={f.id}>{f.title}</option>)}</select>
  <input className="pl-input" style={{ marginTop: 8 }} aria-label="Discipline" value={customDiscipline} onChange={e=>setCustomDiscipline(e.target.value)}/>
  <textarea className="pl-input" style={{ marginTop: 8, width: '100%' }} rows={3} aria-label="Response" placeholder="Paste or load a simulated authority response..." value={customText} onChange={e=>setCustomText(e.target.value)}/>
  <div style={{ marginTop: 10 }}>
    <button className="pl-btn primary" disabled={busy||!selectedFindingId||!customText.trim()} onClick={()=>onSubmitResponse(selectedFindingId,'custom',customDiscipline,customText)}><Send size={14}/> Evaluate &amp; save response</button>
  </div>
</div>

      {/* Bilingual EN / AR Official Clarification Draft (collapsible to keep Issues clean) */}
      {targetFinding && (
        <details className="sheet" style={{ marginBottom: 16 }}>
          <summary style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Languages size={16} color="#475569" /> Authority clarification draft (EN / العربية)
          </summary>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 12 }}>
            {(['en', 'ar', 'both'] as const).map(m => (
              <button key={m} type="button" className={`pl-btn sm ${letterLang === m ? 'primary' : ''}`} onClick={() => setLetterLang(m)}>
                {m === 'en' ? 'English' : m === 'ar' ? 'العربية' : 'Side-by-side'}
              </button>
            ))}
            <button
              type="button"
              className="pl-btn sm"
              onClick={() => {
                const content = letterLang === 'en' ? enLetter : letterLang === 'ar' ? arLetter : `${enLetter}\n\n---\n\n${arLetter}`;
                navigator.clipboard?.writeText(content);
                setCopiedLetter(true);
                setTimeout(() => setCopiedLetter(false), 2000);
              }}
            >
              <Copy size={13} /> {copiedLetter ? 'Copied' : 'Copy draft'}
            </button>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: letterLang === 'both' ? 'repeat(auto-fit, minmax(280px, 1fr))' : '1fr', gap: 14, marginTop: 12 }}>
            {(letterLang === 'en' || letterLang === 'both') && (
              <pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: 14, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8, padding: 14, color: 'var(--ink)' }}>{enLetter}</pre>
            )}
            {(letterLang === 'ar' || letterLang === 'both') && (
              <pre dir="rtl" style={{ margin: 0, whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: 14, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8, padding: 14, color: 'var(--ink)', textAlign: 'right' }}>{arLetter}</pre>
            )}
          </div>
        </details>
      )}
      {/* Engineer Confirmation Panel */}
      {targetFinding && (
        <div className="pl-card" style={{ marginBottom: 16 }}>
          <div className="pl-card-head">
            <h3>Engineer Confirmation — {targetFinding.title}</h3>
            <span className={`pl-badge ${statusTone(targetFinding.verification_status)}`}>{statusLabel(targetFinding.verification_status)}</span>
          </div>
          <p className="pl-muted" style={{ fontSize: 14, marginBottom: 10 }}>{targetFinding.reason_for_reassessment}</p>

          {(targetFinding.prior_resolutions?.length || 0) > 0 && (
            <div className="pl-banner warn" style={{ marginBottom: 10, display: 'block' }}>
              <strong style={{ fontSize: 14 }}>Prior resolution preserved ({targetFinding.prior_resolutions.length})</strong>
              <ul style={{ margin: '4px 0 0 18px', fontSize: 14, padding: 0 }}>
                {targetFinding.prior_resolutions.map((pr, idx) => (
                  <li key={idx}>
                    {pr.previous_status || pr.status || 'resolved_by_engineer'}: {pr.previous_note || pr.note || pr.reason || 'Recorded prior engineer resolution'}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {eligibility && (
            <div
              className={`pl-banner ${eligibility.eligible_for_evidence_backed_resolution ? 'info' : 'err'}`}
              style={{ marginBottom: 10, display: 'block' }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, fontSize: 14 }}>
                {eligibility.eligible_for_evidence_backed_resolution
                  ? <CheckCircle2 size={14} />
                  : <ShieldAlert size={14} />}
                <span>
                  {eligibility.eligible_for_evidence_backed_resolution
                    ? 'Eligible for evidence-backed engineer confirmation'
                    : `Not eligible for evidence-backed resolution (${eligibility.classification})`}
                </span>
              </div>
              {!eligibility.eligible_for_evidence_backed_resolution && eligibility.blocking_reasons.length > 0 && (
                <ul style={{ margin: '6px 0 0 18px', fontSize: 14, padding: 0 }}>
                  {eligibility.blocking_reasons.map((br, i) => <li key={i}>{br}</li>)}
                </ul>
              )}
            </div>
          )}

          <textarea className="pl-textarea" rows={2} value={confirmNote} onChange={e => setConfirmNote(e.target.value)} placeholder="Enter engineer review note (min 8 characters)..." />

          {!eligibility?.eligible_for_evidence_backed_resolution && (
            <div style={{ marginTop: 8 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, cursor: 'pointer', color: 'var(--warn-ink, #92400e)' }}>
                <input type="checkbox" checked={useOverride} onChange={e => setUseOverride(e.target.checked)} />
                Use explicit documented Engineer Override (audited separately from evidence-backed resolution)
              </label>
              {useOverride && (
                <input
                  className="pl-input"
                  style={{ marginTop: 6 }}
                  value={overrideReason}
                  onChange={e => setOverrideReason(e.target.value)}
                  placeholder="Mandatory override reason (min 12 characters)..."
                />
              )}
            </div>
          )}

          <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, fontSize: 14, cursor: 'pointer' }}>
            <input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
            I reviewed the supporting evidence and confirm this decision. This is not an official authority approval.
          </label>
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <button
              className="pl-btn primary"
              disabled={busy || !canConfirm}
              onClick={() => {
                onConfirmFinding(
                  targetFinding.id,
                  'resolved_by_engineer',
                  confirmNote,
                  true,
                  useOverride ? 'engineer_override' : 'evidence_backed',
                  useOverride ? overrideReason : undefined,
                );
                setConfirmNote('');
                setConfirmed(false);
                setUseOverride(false);
                setOverrideReason('');
              }}
            >
              <CheckCircle2 size={14} /> {useOverride ? 'Record Override' : 'Confirm Resolution'}
            </button>
            <button className="pl-btn danger" disabled={busy || confirmNote.trim().length < 8} onClick={() => { onConfirmFinding(targetFinding.id, 'reopened', confirmNote, false); setConfirmNote(''); }}>
              <AlertTriangle size={14} /> Reopen Finding
            </button>
            {targetFinding.source_document_id && (
              <button className="pl-btn" onClick={() => onOpenDoc(targetFinding.source_document_id!, targetFinding.source_document_name, targetFinding.source_page)}>
                <FileText size={13} /> Source p.{targetFinding.source_page}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Open Tasks */}
      <div className="pl-card">
        <div className="pl-card-head">
          <h2>Internal Coordination Tasks ({workspace.tasks.length})</h2>
        </div>
        <div className="pl-table-wrap">
          <table className="pl-table">
            <thead><tr><th>Task</th><th>Discipline</th><th>Status</th><th>Draft Clarification Request (Not Sent)</th></tr></thead>
            <tbody>
              {workspace.tasks.map(t => (
                <tr key={t.id}>
                  <td><strong>{t.title}</strong><div className="pl-muted" style={{ fontSize: 14 }}>{t.assigned_role}</div></td>
                  <td>{t.discipline}</td>
                  <td><span className={`pl-badge ${statusTone(t.status)}`}>{statusLabel(t.status)}</span></td>
                  <td><div className="pl-quote" style={{ fontSize: 14 }}>{t.draft_request || t.required_evidence}</div></td>
                </tr>
              ))}
              {!workspace.tasks.length && <tr><td colSpan={4} className="pl-muted">No coordination tasks yet. Run a review to identify tasks.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
