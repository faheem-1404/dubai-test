import { Footprints, Accessibility, Droplets, Flame, Leaf, AlertTriangle } from 'lucide-react';
import type { CommunityImpactResponse, V2Workspace } from '../types';
import { SiteCanvas } from '../components/SiteCanvas';
import { statusLabel, statusTone } from '../api';

const DOMAIN_ICONS: Record<string, any> = {
  pedestrian_connectivity: Footprints,
  accessibility: Accessibility,
  public_utilities: Droplets,
  emergency_access: Flame,
  sustainability_rework: Leaf,
};

export function CommunityImpactView({ impact, workspace }: { impact: CommunityImpactResponse | null; workspace: V2Workspace }) {
  if (!impact) return <div className="pl-card"><p className="pl-muted">Loading community impact analysis…</p></div>;
  if (!workspace.active_revision || !impact.revision_id) return <section className="pl-card"><h1>Impact analysis</h1><p>Save a baseline drawing with verified geometry to assess access and infrastructure.</p><a className="pl-btn primary" href={'#/'+workspace.project.id+'/workspace'}>Add baseline drawing</a></section>;
  const idx = impact.transparent_comparison_index;
  if (!idx) return <p>Insufficient evidence for an impact assessment.</p>;
  const active = workspace.active_revision;
  const baseline = workspace.revisions.find(r => r.is_baseline === 1);
  const formatMetric = (key: string, value: unknown) => {
    if(value === null || value === undefined) return 'Unknown';
    if(typeof value === 'boolean') return value ? 'Yes' : 'No';
    if(typeof value === 'number') return new Intl.NumberFormat('en', {maximumFractionDigits:2}).format(value) + (key.endsWith('_sqm') ? ' m²' : key.endsWith('_m') ? ' m' : '');
    return String(value).replace(/_/g, ' ');
  };

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Impact analysis</h1>
          <p>Deterministic 2D geometric and route-continuity assessment for revision <strong>{impact.revision_id}</strong>. All proxies are derived strictly from supplied geometry.</p>
        </div>
        <div className="pl-kpi" style={{ minWidth: 210 }}>
          <div className="pl-kpi-label">Disruption Index (Proxy)</div>
          <div className="pl-kpi-val">{idx.value !== null && idx.value !== undefined ? idx.value.toFixed(3) : 'N/A'}</div>
          <div className="pl-kpi-sub">{idx.value !== null && idx.value !== undefined ? 'Exposed deterministic weights' : 'Insufficient evidence'}</div>
        </div>
      </div>

      {active && <div className="workspace-grid impact-workspace">
        <SiteCanvas siteGeometry={active.site_geometry} baselineGeometry={baseline?.site_geometry}/>
        <section className="impact-summary">
          <h2>Who is affected?</h2>
          {impact.domains.map(d => {const Icon=DOMAIN_ICONS[d.domain] || Leaf;return <a href={'#impact-'+d.domain} onClick={e=>{e.preventDefault();document.getElementById('impact-'+d.domain)?.scrollIntoView()}} className="impact-domain-link" key={d.domain}><Icon size={21}/><div><strong>{d.title}</strong><span className={`pl-badge ${statusTone(d.status)}`}>{statusLabel(d.status)}</span><p>{d.summary}</p></div></a>})}
        </section>
      </div>}
      <h2 className="section-heading">Engineering evidence</h2>
      <div className="pl-grid pl-grid-2" style={{ marginBottom: 16 }}>
        {impact.domains.map(d => {
          const Icon = DOMAIN_ICONS[d.domain] || Leaf;
          return (
            <div className="pl-card" key={d.domain} id={`impact-${d.domain}`}>
              <div className="pl-card-head">
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Icon size={18} color="var(--accent)" />
                  <h3>{d.title}</h3>
                </div>
                <span className={`pl-badge ${statusTone(d.status)}`}>{statusLabel(d.status)}</span>
              </div>
              <p style={{ fontSize: 14, marginBottom: 10 }}>{d.summary}</p>
              <details className="metric-disclosure"><summary>Computed measurements ({Object.keys(d.metrics).length})</summary>
                {Object.entries(d.metrics).map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 14, padding: '2px 0' }}>
                    <span className="pl-muted">{k.replace(/_/g, ' ')}</span>
                    <span className="pl-mono" style={{ fontWeight: 700 }}>{formatMetric(k,v)}</span>
                  </div>
                ))}
              </details>
              {d.evidence_limitations.map((lim, i) => (
                <div key={i} className="pl-muted" style={{ fontSize: 14 }}>• {lim}</div>
              ))}
              <div className="pl-muted" style={{ fontSize: 14, marginTop: 6, fontStyle: 'italic' }}>{d.disclaimer}</div>
            </div>
          );
        })}

        {/* Missing Evidence & Transparent Weights */}
        <div className="pl-card">
          <div className="pl-card-head">
            <h3><AlertTriangle size={15} style={{ verticalAlign: 'middle', marginRight: 6, color: 'var(--amber)' }} />Missing Evidence & Weights</h3>
          </div>
          <p className="pl-muted" style={{ fontSize: 14, marginBottom: 8 }}>Items requiring subsurface or field investigation before final engineering sign-off:</p>
          <ul style={{ margin: '0 0 14px 18px', padding: 0, fontSize: 14 }}>
            {impact.missing_evidence.map((m, i) => <li key={i} style={{ marginBottom: 4 }}>{m}</li>)}
          </ul>
          <h4 style={{ fontSize: 14, fontWeight: 700, marginBottom: 6 }}>Transparent Index Weights (NOT an AI Score)</h4>
          {Object.entries(idx.weights ?? {}).map(([k, w]) => (
            <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 14, padding: '3px 0', borderBottom: '1px solid var(--border)' }}>
              <span>{k.replace(/_/g, ' ')}</span>
              <span className="pl-mono">w={w} · penalty={idx.component_penalties?.[k] ?? "Unknown"}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
