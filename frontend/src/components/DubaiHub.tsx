import { useState } from 'react';
import {
  CheckCircle2, AlertTriangle, ExternalLink, FileSearch, ArrowRight,
  Upload,
} from 'lucide-react';
import type { V2Workspace, ChangesResponse } from '../types';
import { api, jsonPost, statusLabel, statusTone } from '../api';

interface ScanResult {
  verdict: 'stale_reference_detected' | 'matches_active_revision' | 'uncertain_manual_check_required';
  document_name: string;
  active_revision: string;
  baseline_revision?: string | null;
  stale_count: number;
  current_count: number;
  plain_english: string;
  matches: Array<{
    page: number;
    excerpt: string;
    cited_revision: string;
    active_revision: string;
    drawings: string[];
    status: string;
    authority: string;
  }>;
}

const SAMPLE_STALE_LETTER = `FICTIONAL UTILITY COORDINATION RECORD — NOT AN OFFICIAL NOC
DEWA Infrastructure Review Reference: DEWA-INF-2026-0411
Project: Al Safa Residences
References Drawing A-101 REV-06 (western driveway location at x=9.0m).
No objection for water DN300 & 11kV cable clearance based strictly on REV-06 layout only.`;

export function DubaiHub({
  workspace,
  changes,
  onNavigate,
}: {
  workspace: V2Workspace;
  changes: ChangesResponse | null;
  onNavigate: (tab: string) => void;
}) {
  const [letterText, setLetterText] = useState('');
  const [scanResult, setScanResult] = useState<ScanResult | null>(null);
  const [scanBusy, setScanBusy] = useState(false);
  const [scanErr, setScanErr] = useState('');

  const activeRev = workspace.active_revision;
  const activeFindings = workspace.findings.filter(f => !activeRev || f.revision_id === activeRev.id);
  const openFindings = activeFindings.filter(f => f.verification_status !== 'resolved_by_engineer');
  const resolvedFindings = activeFindings.filter(f => f.verification_status === 'resolved_by_engineer');

  const hasDrivewayChange = Boolean(changes?.changes?.some(c => c.element_id === 'EL-DRIVEWAY' || /driveway/i.test(c.element_name)));
  const hasUtilityIssue = activeFindings.some(f => /utilit|dewa|water|11kv|electric/i.test(`${f.discipline} ${f.title} ${f.reason_for_reassessment}`));
  const hasRoadIssue = activeFindings.some(f => /road|rta|driveway|access|crossing/i.test(`${f.discipline} ${f.title} ${f.reason_for_reassessment}`));

  const dubaiFiveRules = [
    {
      num: 1,
      title: 'Building permit covers the exact submitted plans',
      authority: 'Dubai Municipality Single Window',
      status: activeRev ? (openFindings.length ? 'review' : 'ok') : 'info',
      summary: openFindings.length
        ? `${openFindings.length} open item(s) still need verification before sending the pack to the shared building-permit window.`
        : 'Active revision is tracked against baseline; verify all attachments match before submission.',
      url: 'https://www.dm.gov.ae/dubai-launches-single-window-for-building-permits/',
    },
    {
      num: 2,
      title: 'Right-of-way protects public road, pavement & pipes',
      authority: 'Admin. Resolution No. 273 of 2025 (Exec. Council Res. 54/2021)',
      status: hasDrivewayChange ? 'triggered' : 'info',
      summary: hasDrivewayChange
        ? 'Driveway movement crosses a new stretch of public pavement/right-of-way outside the private plot.'
        : 'Applies whenever driveway, kerb cut, or utility excavation touches public pavement outside the plot.',
      url: 'https://dlp.dubai.gov.ae/Legislation%20Reference/2025/Administrative%20Resolution%20No.%20%28273%29%20of%202025%20Regulating%20Works%20in%20the%20Right%20of%20Way.html',
    },
    {
      num: 3,
      title: 'An NOC is official consent only for the specific work it covers',
      authority: 'RTA Design & Construction NOC Services',
      status: hasRoadIssue ? 'triggered' : 'info',
      summary: hasRoadIssue
        ? 'Road / access finding flagged — confirm whether RTA Design NOC (serviceId 313) or Construction NOC (serviceId 315) requires update.'
        : 'Check whether your revised road interface still matches the drawings listed on the RTA NOC.',
      url: 'https://www.rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=313',
    },
    {
      num: 4,
      title: 'Utility provider must be checked when pipes or cables are nearby',
      authority: 'DEWA Infrastructure NOC Guide',
      status: hasUtilityIssue ? 'triggered' : 'info',
      summary: hasUtilityIssue
        ? 'Utility corridor conflict or stale reference detected — roads reply does NOT clear DEWA water/11kV questions.'
        : 'Verify whether power or water infrastructure sits beneath or next to the revised entrance.',
      url: 'https://dewa.gov.ae/en/about-us/service-guide/builder-services/infrastructure-no-objection-certificate?bck=1',
    },
    {
      num: 5,
      title: 'Ask whether old paperwork still covers the new plan',
      authority: 'Engineer Check → Responsible Authority',
      status: openFindings.length > 0 ? 'triggered' : 'ok',
      summary: openFindings.length > 0
        ? 'Earlier approvals may name an older drawing number or revision. Use the Stale NOC Scanner below or Issues tab to verify.'
        : 'No open stale references on the active revision. Only the authority decides final applicability.',
      url: 'https://cd1.mediaoffice.ae/en/news/2026/august/09-08/dubai-redefines-the-future-of-building-permits-with-an-ai-system-that-issues-licences-automatically',
    },
  ];

  async function runTextScan(textToScan?: string) {
    const content = (textToScan ?? letterText).trim();
    if (!content) return;
    setScanBusy(true);
    setScanErr('');
    try {
      const res = await api<ScanResult>(`/api/v2/projects/${workspace.project.id}/scan-letter`, jsonPost({ text: content }));
      setScanResult(res);
    } catch (e) {
      setScanErr(e instanceof Error ? e.message : 'Scan failed.');
    } finally {
      setScanBusy(false);
    }
  }

  async function runPdfScan(file: File) {
    setScanBusy(true);
    setScanErr('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const resp = await fetch(`/api/v2/projects/${workspace.project.id}/scan-letter-pdf`, { method: 'POST', body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data?.detail || 'PDF scan failed.');
      setScanResult(data);
    } catch (e) {
      setScanErr(e instanceof Error ? e.message : 'PDF scan failed.');
    } finally {
      setScanBusy(false);
    }
  }

  return (
    <div style={{ display: 'grid', gap: 20, marginBottom: 20 }}>
      {/* 1. Permitting Workflow Context */}
      <section className="pl-card" style={{ marginBottom: 0 }}>
        <div className="pl-card-head" style={{ marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>Submission workflow</h2>
          <a
            href="https://cd1.mediaoffice.ae/en/news/2026/august/09-08/dubai-redefines-the-future-of-building-permits-with-an-ai-system-that-issues-licences-automatically"
            target="_blank"
            rel="noreferrer"
            className="pl-btn sm"
          >
            Dubai AI permitting reference <ExternalLink size={13} />
          </a>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12, alignItems: 'stretch' }}>
          <div style={{ padding: 14, borderRadius: 8, border: '1px solid var(--accent)', background: 'var(--surface-alt)' }}>
            <div className="pl-muted" style={{ fontSize: 13, fontWeight: 600 }}>Stage 1 · Current step</div>
            <h3 style={{ margin: '6px 0 4px' }}>Pre-submission review</h3>
            <p style={{ margin: 0, fontSize: 14 }}>Checks drawing revisions, stale NOCs, and missing utility surveys before submission.</p>
          </div>
          <div style={{ padding: 14, borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface-alt)' }}>
            <div className="pl-muted" style={{ fontSize: 13, fontWeight: 600 }}>Stage 2 · {openFindings.length ? `${openFindings.length} open item(s)` : 'Aligned'}</div>
            <h3 style={{ margin: '6px 0 4px' }}>RTA &amp; DEWA coordination</h3>
            <p style={{ margin: 0, fontSize: 14 }}>Road replies clear road items only after confirmation; utility items stay open until answered.</p>
          </div>
          <div style={{ padding: 14, borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface-alt)' }}>
            <div className="pl-muted" style={{ fontSize: 13, fontWeight: 600 }}>Stage 3 · Downstream intake</div>
            <h3 style={{ margin: '6px 0 4px' }}>Dubai Municipality Single Window</h3>
            <p style={{ margin: 0, fontSize: 14 }}>Receives a consistent document pack with a SHA-256 readiness summary.</p>
          </div>
        </div>
      </section>

      {/* 2. Pre-submission checklist */}
      <section className="pl-card" style={{ marginBottom: 0 }}>
        <div className="pl-card-head" style={{ marginBottom: 10 }}>
          <div>
            <h2 style={{ margin: 0 }}>Pre-submission checklist</h2>
            <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
              Items to verify for <strong>{activeRev?.revision_code || 'active revision'}</strong> —{' '}
              <strong>{openFindings.length} open</strong>, <strong>{resolvedFindings.length} confirmed</strong>.
            </p>
          </div>
          <button className="pl-btn sm" onClick={() => onNavigate('coordination')}>
            Issues &amp; replies <ArrowRight size={14} />
          </button>
        </div>

        {activeFindings.length > 0 ? (
          <div className="pl-table-wrap">
            <table className="pl-table">
              <thead>
                <tr>
                  <th>What Changed / Flagged</th>
                  <th>Exact Page Evidence</th>
                  <th>Whom to Ask</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {activeFindings.map(f => {
                  const who = /utilit|dewa|water|11kv|electric/i.test(`${f.discipline} ${f.title}`)
                    ? 'DEWA (Utilities Liaison)'
                    : /road|rta|driveway|access|crossing/i.test(`${f.discipline} ${f.title}`)
                      ? 'RTA (Roads / Right-of-Way)'
                      : 'Dubai Municipality / Project Engineer';
                  return (
                    <tr key={f.id}>
                      <td>
                        <strong>{f.title}</strong>
                        <div className="pl-muted" style={{ fontSize: 13 }}>{f.reason_for_reassessment}</div>
                      </td>
                      <td>
                        {f.source_document_name || 'Active revision'}
                        {f.source_page ? ` · Page ${f.source_page}` : ''}
                      </td>
                      <td><strong>{who}</strong></td>
                      <td>
                        <span className={`pl-badge ${statusTone(f.verification_status)}`}>
                          {statusLabel(f.verification_status)}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="pl-muted" style={{ margin: 0 }}>
            No open checklist items on this revision yet. Switch to a revised plan (e.g. REV-07) or upload a revision in Drawings.
          </p>
        )}
      </section>

      {/* 3. Dubai regulatory references */}
      <section className="pl-card" style={{ marginBottom: 0 }}>
        <div className="pl-card-head" style={{ marginBottom: 12 }}>
          <div>
            <h2 style={{ margin: 0 }}>Dubai regulatory checkpoints</h2>
            <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
              Reference mapping to published Dubai permitting guidance. Final applicability is decided by the relevant authority.
            </p>
          </div>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
          {dubaiFiveRules.map(rule => (
            <div key={rule.num} style={{ padding: 14, borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface-alt)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 6 }}>
                <strong style={{ color: 'var(--ink)' }}>Rule {rule.num}</strong>
                <span className={`pl-badge ${rule.status === 'triggered' ? 'warn' : rule.status === 'ok' ? 'ok' : 'neutral'}`}>
                  {rule.status === 'triggered' ? 'Review needed' : rule.status === 'ok' ? 'Tracked' : 'Reference'}
                </span>
              </div>
              <div style={{ fontWeight: 600, color: 'var(--ink)', fontSize: 15, marginBottom: 4 }}>{rule.title}</div>
              <p style={{ margin: '0 0 8px', fontSize: 13 }}>{rule.summary}</p>
              <a href={rule.url} target="_blank" rel="noreferrer" style={{ fontSize: 13, color: 'var(--accent)', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                {rule.authority} <ExternalLink size={12} />
              </a>
            </div>
          ))}
        </div>
      </section>

      {/* 4. Check an older NOC or letter */}
      <section className="pl-card" style={{ marginBottom: 0 }}>
        <div className="pl-card-head" style={{ marginBottom: 10 }}>
          <div>
            <h2 style={{ margin: 0 }}>Check an older NOC or letter</h2>
            <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
              Verifies whether a supporting letter or email still cites an older revision instead of <strong>{activeRev?.revision_code || 'active plan'}</strong>.
            </p>
          </div>
          <button
            type="button"
            className="pl-btn sm"
            onClick={() => { setLetterText(SAMPLE_STALE_LETTER); void runTextScan(SAMPLE_STALE_LETTER); }}
          >
            Load sample DEWA letter
          </button>
        </div>

        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
          <label className="pl-btn sm" style={{ margin: 0, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Upload size={14} /> Upload NOC / Letter PDF
            <input
              type="file"
              accept=".pdf,application/pdf"
              style={{ display: 'none' }}
              onChange={e => {
                const f = e.target.files?.[0];
                if (f) void runPdfScan(f);
              }}
            />
          </label>
          <span className="pl-muted" style={{ fontSize: 14 }}>or paste letter / email text below:</span>
        </div>

        <textarea
          className="pl-input"
          rows={3}
          style={{ width: '100%' }}
          placeholder="Paste any RTA / DEWA letter or email text referencing a drawing number or revision..."
          value={letterText}
          onChange={e => setLetterText(e.target.value)}
        />
        <div style={{ marginTop: 10 }}>
          <button className="pl-btn primary" disabled={scanBusy || letterText.trim().length < 3} onClick={() => void runTextScan()}>
            <FileSearch size={15} /> {scanBusy ? 'Scanning…' : 'Scan for Stale References'}
          </button>
        </div>

        {scanErr && <div className="pl-banner err" style={{ marginTop: 10 }}>{scanErr}</div>}

        {scanResult && (
          <div
            className={`pl-banner ${scanResult.verdict === 'stale_reference_detected' ? 'err' : scanResult.verdict === 'matches_active_revision' ? 'info' : 'warn'}`}
            style={{ marginTop: 12, display: 'block' }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700, marginBottom: 4 }}>
              {scanResult.verdict === 'stale_reference_detected' ? <AlertTriangle size={16} /> : <CheckCircle2 size={16} />}
              <span>
                {scanResult.verdict === 'stale_reference_detected'
                  ? `STALE REFERENCE DETECTED (${scanResult.stale_count} outdated citation)`
                  : scanResult.verdict === 'matches_active_revision'
                    ? 'Matches Active Revision'
                    : 'Uncertain — Manual Engineer Check Required'}
              </span>
            </div>
            <p style={{ margin: '4px 0 8px', fontSize: 14 }}>{scanResult.plain_english}</p>
            {scanResult.matches.length > 0 && (
              <ul style={{ margin: '4px 0 0 18px', padding: 0, fontSize: 13 }}>
                {scanResult.matches.slice(0, 5).map((m, i) => (
                  <li key={i}>
                    <strong>Page {m.page}</strong> · Cited <code>{m.cited_revision}</code> (active: <code>{m.active_revision}</code>) · Ask <strong>{m.authority}</strong> — “{m.excerpt}”
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
