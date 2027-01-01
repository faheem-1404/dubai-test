import { useEffect, useState } from 'react';
import { Radar, AlertTriangle, CheckCircle2, ShieldAlert } from 'lucide-react';
import { api } from '../api';

interface NeighborAlert {
  severity: 'high' | 'medium';
  code: string;
  authority: string;
  title: string;
  detail: string;
}

interface RadarResponse {
  project_id: string;
  revision_id: string | null;
  regulation_ref: string;
  status: 'collision_risk' | 'coordination_advised' | 'clear' | 'pending_baseline' | 'insufficient_evidence';
  plot_a?: { name: string; min_x: number; max_x: number; width_m: number; driveway_center_x_m: number; driveway_width_m: number };
  plot_b?: { name: string; min_x: number; max_x: number; driveway_local_x_m: number; driveway_global_center_x_m: number; driveway_width_m: number };
  edge_to_edge_gap_m?: number;
  center_to_center_m?: number;
  min_kerb_spacing_m?: number;
  alerts: NeighborAlert[];
  disclaimer?: string;
}

export function NeighborRadarView({ projectId, revisionId }: { projectId: string; revisionId?: string }) {
  const [neighborX, setNeighborX] = useState(6);
  const [data, setData] = useState<RadarResponse | null>(null);
  const [err, setErr] = useState('');

  // Fetch Plot A & Plot B baseline bounds ONCE — slider updates happen instantaneously at 60fps in the browser!
  useEffect(() => {
    let cancelled = false;
    setErr('');
    api<RadarResponse>(`/api/v2/projects/${projectId}/neighbor-radar?neighbor_driveway_x_m=6`)
      .then(res => { if (!cancelled) setData(res); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : 'Unable to run neighbor radar.'); });
    return () => { cancelled = true; };
  }, [projectId, revisionId]);

  const plotA = data?.plot_a;
  const plotB = data?.plot_b;
  const minSpacing = data?.min_kerb_spacing_m || 12;

  // Instant 60fps client-side calculation as the slider moves
  const livePlotBCenter = plotA && plotB ? plotB.min_x + neighborX : 66;
  const livePlotBWidth = plotB?.driveway_width_m || 6;
  const livePlotAEdge = plotA ? plotA.driveway_center_x_m + plotA.driveway_width_m / 2 : 0;
  const livePlotBEdge = livePlotBCenter - livePlotBWidth / 2;
  const liveGap = Math.max(0, Number((livePlotBEdge - livePlotAEdge).toFixed(1)));
  const liveStatus: 'collision_risk' | 'coordination_advised' | 'clear' =
    liveGap < minSpacing ? 'collision_risk' : liveGap < minSpacing + 6 ? 'coordination_advised' : 'clear';

  const liveAlerts: NeighborAlert[] =
    liveStatus === 'collision_risk'
      ? [
          {
            severity: 'high',
            code: 'ROW-KERB-SPACING',
            authority: 'RTA Right-of-Way',
            title: 'Insufficient kerb-cut spacing between adjacent plot driveways',
            detail: `Edge-to-edge gap is ${liveGap} m (below ${minSpacing} m advisory threshold). Coordinate driveway offset or shared access under Administrative Resolution No. 273 of 2025.`,
          },
        ]
      : liveStatus === 'coordination_advised'
      ? [
          {
            severity: 'medium',
            code: 'ROW-EXCAVATION-OVERLAP',
            authority: 'RTA / DEWA Joint ROW',
            title: 'Tight shared-boundary pavement buffer — coordinate excavation',
            detail: `Edge-to-edge gap is ${liveGap} m. Confirm utility trenching and pavement restoration sequencing with the East Neighbor before RTA Construction NOC.`,
          },
        ]
      : [];

  const totalW = plotA && plotB ? plotB.max_x - plotA.min_x : 110;
  const sx = (x: number) => 30 + ((x - (plotA?.min_x || 0)) / Math.max(totalW, 1)) * 740;

  return (
    <section className="pl-card" style={{ padding: 18 }}>
      <div className="pl-card-head" style={{ marginBottom: 12 }}>
        <div>
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <Radar size={18} color="#0f6e53" /> Right-of-Way Neighbor Collision Radar
          </h3>
          <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
            Cross-plot coordination check along the shared public pavement (Administrative Resolution No. 273 of 2025).
          </p>
        </div>
        {plotA && plotB && (
          <span className={`pl-badge ${liveStatus === 'collision_risk' ? 'err' : liveStatus === 'coordination_advised' ? 'warn' : 'ok'}`}>
            {liveStatus === 'collision_risk' ? 'ROW Collision Risk' : liveStatus === 'coordination_advised' ? 'Coordination Advised' : 'Clear Kerb Spacing'}
          </span>
        )}
      </div>

      {err && <div className="pl-banner err" role="alert">{err}</div>}

      {plotA && plotB && (
        <>
          <div style={{ background: '#faf8f4', border: '1px solid var(--border)', borderRadius: 10, padding: 12, marginBottom: 14 }}>
            <svg viewBox="0 0 800 220" style={{ width: '100%', height: 'auto', display: 'block' }} role="img" aria-label="Adjacent plots shared right-of-way diagram">
              {/* Public road */}
              <rect x="20" y="160" width="760" height="44" fill="#e5e1d8" stroke="#9e988c" />
              <text x="400" y="187" textAnchor="middle" fill="#4f5b67" fontSize="12" fontWeight="600">SHARED PUBLIC ROAD &amp; RIGHT-OF-WAY</text>

              {/* Public pavement */}
              <rect x="20" y="138" width="760" height="22" fill="#d3e7df" stroke="#6f9c8b" />

              {/* Plot A */}
              <rect x={sx(plotA.min_x)} y="24" width={sx(plotA.max_x) - sx(plotA.min_x)} height="114" fill="#ffffff" stroke="#1a1f24" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={(sx(plotA.min_x) + sx(plotA.max_x)) / 2} y="54" textAnchor="middle" fill="#1a1f24" fontSize="13" fontWeight="700">
                Plot A · {plotA.name}
              </text>

              {/* Plot B */}
              <rect x={sx(plotB.min_x)} y="24" width={sx(plotB.max_x) - sx(plotB.min_x)} height="114" fill="#fdf5eb" stroke="#c67c3b" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={(sx(plotB.min_x) + sx(plotB.max_x)) / 2} y="54" textAnchor="middle" fill="#9a591e" fontSize="13" fontWeight="700">
                Adjacent Plot B (East Neighbor)
              </text>

              {/* Plot A Driveway */}
              <rect
                x={sx(plotA.driveway_center_x_m - plotA.driveway_width_m / 2)}
                y="95"
                width={sx(plotA.driveway_center_x_m + plotA.driveway_width_m / 2) - sx(plotA.driveway_center_x_m - plotA.driveway_width_m / 2)}
                height="68"
                fill="rgba(15, 110, 83, 0.82)"
                stroke="#1a1f24"
              />
              <text x={sx(plotA.driveway_center_x_m)} y="88" textAnchor="middle" fill="#0f6e53" fontSize="11" fontWeight="700">Plot A Access</text>

              {/* Plot B Driveway (moves smoothly at 60fps!) */}
              <rect
                x={sx(livePlotBCenter - livePlotBWidth / 2)}
                y="95"
                width={sx(livePlotBCenter + livePlotBWidth / 2) - sx(livePlotBCenter - livePlotBWidth / 2)}
                height="68"
                fill="rgba(198, 124, 59, 0.86)"
                stroke="#1a1f24"
              />
              <text x={sx(livePlotBCenter)} y="88" textAnchor="middle" fill="#9a591e" fontSize="11" fontWeight="700">Plot B Access</text>

              {/* Gap Dimension Line */}
              <line
                x1={sx(livePlotAEdge)}
                y1="149"
                x2={sx(livePlotBEdge)}
                y2="149"
                stroke={liveStatus === 'collision_risk' ? '#b94738' : liveStatus === 'coordination_advised' ? '#c67c3b' : '#0f6e53'}
                strokeWidth="3"
              />
              <text
                x={(sx(livePlotAEdge) + sx(livePlotBEdge)) / 2}
                y="130"
                textAnchor="middle"
                fill={liveStatus === 'collision_risk' ? '#b94738' : liveStatus === 'coordination_advised' ? '#9a591e' : '#0f6e53'}
                fontSize="12"
                fontWeight="700"
              >
                Gap: {liveGap.toFixed(1)} m
              </text>
            </svg>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', marginBottom: 14 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 10, margin: 0, flex: '1 1 320px' }}>
              <span style={{ whiteSpace: 'nowrap' }}>Simulate Neighbor Plot B Driveway: <strong>+{neighborX} m</strong> from boundary</span>
              <input type="range" min={4} max={44} step={1} value={neighborX} onChange={e => setNeighborX(Number(e.target.value))} style={{ flex: 1, minHeight: 28 }} />
            </label>
            <span className="pl-muted" style={{ fontSize: 14 }}>
              Edge-to-edge gap: <strong>{liveGap} m</strong> (threshold {minSpacing} m)
            </span>
          </div>

          {liveAlerts.length ? (
            <div style={{ display: 'grid', gap: 8 }}>
              {liveAlerts.map(a => (
                <div key={a.code} className={`pl-banner ${a.severity === 'high' ? 'err' : 'warn'}`} style={{ margin: 0, display: 'block' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700 }}>
                    {a.severity === 'high' ? <ShieldAlert size={15} /> : <AlertTriangle size={15} />}
                    <span>{a.title}</span>
                    <span className="pl-badge neutral" style={{ marginInlineStart: 'auto' }}>{a.authority}</span>
                  </div>
                  <p style={{ margin: '6px 0 0', fontSize: 14 }}>{a.detail}</p>
                </div>
              ))}
            </div>
          ) : (
            <div className="pl-banner info" style={{ margin: 0 }}>
              <CheckCircle2 size={16} />
              <span>No kerb-cut or shared-boundary excavation collision detected at this neighbor spacing.</span>
            </div>
          )}
        </>
      )}
    </section>
  );
}
