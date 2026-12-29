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

  useEffect(() => {
    let cancelled = false;
    setErr('');
    api<RadarResponse>(`/api/v2/projects/${projectId}/neighbor-radar?neighbor_driveway_x_m=${neighborX}`)
      .then(res => { if (!cancelled) setData(res); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : 'Unable to run neighbor radar.'); });
    return () => { cancelled = true; };
  }, [projectId, revisionId, neighborX]);

  const plotA = data?.plot_a;
  const plotB = data?.plot_b;
  const totalW = plotA && plotB ? (plotB.max_x - plotA.min_x) : 110;
  const sx = (x: number) => 30 + ((x - (plotA?.min_x || 0)) / Math.max(totalW, 1)) * 740;

  return (
    <section className="pl-card" style={{ padding: 18 }}>
      <div className="pl-card-head" style={{ marginBottom: 12 }}>
        <div>
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <Radar size={18} color="#2156d9" /> Right-of-Way Neighbor Collision Radar
          </h3>
          <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
            Cross-plot coordination check along the shared public pavement (Administrative Resolution No. 273 of 2025).
          </p>
        </div>
        {data && (
          <span className={`pl-badge ${data.status === 'collision_risk' ? 'err' : data.status === 'coordination_advised' ? 'warn' : 'ok'}`}>
            {data.status === 'collision_risk' ? 'ROW Collision Risk' : data.status === 'coordination_advised' ? 'Coordination Advised' : 'Clear Kerb Spacing'}
          </span>
        )}
      </div>

      {err && <div className="pl-banner err" role="alert">{err}</div>}

      {plotA && plotB && (
        <>
          <div style={{ background: '#f5f7fb', border: '1px solid var(--border)', borderRadius: 10, padding: 12, marginBottom: 14 }}>
            <svg viewBox="0 0 800 220" style={{ width: '100%', height: 'auto', display: 'block' }} role="img" aria-label="Adjacent plots shared right-of-way diagram">
              {/* Public road */}
              <rect x="20" y="160" width="760" height="44" fill="#e2e6ec" stroke="#969c9b" />
              <text x="400" y="187" textAnchor="middle" fill="#475569" fontSize="12" fontWeight="600">SHARED PUBLIC ROAD &amp; RIGHT-OF-WAY</text>

              {/* Public pavement */}
              <rect x="20" y="138" width="760" height="22" fill="#cde4d9" stroke="#73998c" />

              {/* Plot A */}
              <rect x={sx(plotA.min_x)} y="24" width={sx(plotA.max_x) - sx(plotA.min_x)} height="114" fill="#ffffff" stroke="#101b31" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={(sx(plotA.min_x) + sx(plotA.max_x)) / 2} y="54" textAnchor="middle" fill="#101b31" fontSize="13" fontWeight="700">
                Plot A · {plotA.name}
              </text>

              {/* Plot B */}
              <rect x={sx(plotB.min_x)} y="24" width={sx(plotB.max_x) - sx(plotB.min_x)} height="114" fill="#edf3ff" stroke="#2156d9" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={(sx(plotB.min_x) + sx(plotB.max_x)) / 2} y="54" textAnchor="middle" fill="#1745bb" fontSize="13" fontWeight="700">
                Adjacent Plot B (East Neighbor)
              </text>

              {/* Plot A Driveway */}
              <rect
                x={sx(plotA.driveway_center_x_m - plotA.driveway_width_m / 2)}
                y="95"
                width={sx(plotA.driveway_center_x_m + plotA.driveway_width_m / 2) - sx(plotA.driveway_center_x_m - plotA.driveway_width_m / 2)}
                height="68"
                fill="rgba(96, 82, 170, 0.8)"
                stroke="#101b31"
              />
              <text x={sx(plotA.driveway_center_x_m)} y="88" textAnchor="middle" fill="#6052aa" fontSize="11" fontWeight="700">Plot A Access</text>

              {/* Plot B Driveway */}
              <rect
                x={sx(plotB.driveway_global_center_x_m - plotB.driveway_width_m / 2)}
                y="95"
                width={sx(plotB.driveway_global_center_x_m + plotB.driveway_width_m / 2) - sx(plotB.driveway_global_center_x_m - plotB.driveway_width_m / 2)}
                height="68"
                fill="rgba(33, 86, 217, 0.8)"
                stroke="#101b31"
              />
              <text x={sx(plotB.driveway_global_center_x_m)} y="88" textAnchor="middle" fill="#2156d9" fontSize="11" fontWeight="700">Plot B Access</text>

              {/* Gap Dimension Line */}
              <line
                x1={sx(plotA.driveway_center_x_m + plotA.driveway_width_m / 2)}
                y1="149"
                x2={sx(plotB.driveway_global_center_x_m - plotB.driveway_width_m / 2)}
                y2="149"
                stroke={(data?.edge_to_edge_gap_m || 0) < (data?.min_kerb_spacing_m || 12) ? '#b94738' : '#147a52'}
                strokeWidth="3"
              />
              <text
                x={(sx(plotA.driveway_center_x_m + plotA.driveway_width_m / 2) + sx(plotB.driveway_global_center_x_m - plotB.driveway_width_m / 2)) / 2}
                y="130"
                textAnchor="middle"
                fill={(data?.edge_to_edge_gap_m || 0) < (data?.min_kerb_spacing_m || 12) ? '#b94738' : '#147a52'}
                fontSize="12"
                fontWeight="700"
              >
                Gap: {data?.edge_to_edge_gap_m?.toFixed(1)} m
              </text>
            </svg>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', marginBottom: 14 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 10, margin: 0, flex: '1 1 320px' }}>
              <span style={{ whiteSpace: 'nowrap' }}>Simulate Neighbor Plot B Driveway: <strong>+{neighborX} m</strong> from boundary</span>
              <input type="range" min={4} max={44} step={1} value={neighborX} onChange={e => setNeighborX(Number(e.target.value))} style={{ flex: 1, minHeight: 28 }} />
            </label>
            <span className="pl-muted" style={{ fontSize: 14 }}>
              Edge-to-edge gap: <strong>{data?.edge_to_edge_gap_m} m</strong> (threshold {data?.min_kerb_spacing_m} m)
            </span>
          </div>

          {data?.alerts.length ? (
            <div style={{ display: 'grid', gap: 8 }}>
              {data.alerts.map(a => (
                <div key={a.code} className={`pl-banner ${a.severity === 'high' ? 'err' : 'warn'}`} style={{ margin: 0, display: 'block' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700 }}>
                    {a.severity === 'high' ? <ShieldAlert size={15} /> : <AlertTriangle size={15} />}
                    <span>{a.title}</span>
                    <span className="pl-badge neutral" style={{ marginLeft: 'auto' }}>{a.authority}</span>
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
