import { useEffect, useMemo, useRef, useState } from 'react';
import { Box, Eye, Layers, RotateCcw, AlertTriangle, CheckCircle2, ShieldAlert } from 'lucide-react';
import type { SiteGeometry } from '../types';
import { geometryBounds, drivewayDimensions } from './SiteCanvas';
import { api } from '../api';

interface HeatZone {
  center_x_m: number;
  width_m: number;
  status: 'clear' | 'review_required' | 'conflict';
  conflicts: string[];
  authorities: string[];
  min_clearance_m: number | null;
}

interface HeatmapResponse {
  project_id: string;
  revision_id: string | null;
  plot_bounds?: { min_x: number; min_y: number; max_x: number; max_y: number };
  width_m: number;
  step_m: number;
  zones: HeatZone[];
  clear_count: number;
  review_count: number;
  conflict_count: number;
  recommended_center_x_m: number | null;
  disclaimer?: string;
}

interface Props {
  projectId: string;
  revisionId?: string;
  siteGeometry: SiteGeometry;
  baselineGeometry?: SiteGeometry;
  undeclaredDriveway?: boolean;
}

type Vec3 = [number, number, number];

function extractRing(geom?: any): [number, number][] {
  if (!geom || !geom.coordinates) return [];
  if (geom.type === 'Polygon' && Array.isArray(geom.coordinates[0])) return geom.coordinates[0];
  if (geom.type === 'MultiPolygon' && Array.isArray(geom.coordinates[0]?.[0])) return geom.coordinates[0][0];
  if (geom.type === 'LineString' && Array.isArray(geom.coordinates)) return geom.coordinates;
  return [];
}

export function Site3DView({ projectId, revisionId, siteGeometry, baselineGeometry, undeclaredDriveway }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [yaw, setYaw] = useState(-0.62);
  const [pitch, setPitch] = useState(0.58);
  const [zoom, setZoom] = useState(1.0);
  const [xray, setXray] = useState(true);
  const [showGhost, setShowGhost] = useState(true);
  const [dragState, setDragState] = useState<{ x: number; y: number; yaw: number; pitch: number } | null>(null);
  const [heatmap, setHeatmap] = useState<HeatmapResponse | null>(null);

  const curDv = useMemo(() => drivewayDimensions(siteGeometry.driveway), [siteGeometry]);
  const baseDv = useMemo(() => drivewayDimensions(baselineGeometry?.driveway), [baselineGeometry]);
  const plotB = useMemo(() => geometryBounds(siteGeometry.plot_boundary) || [0, 0, 60, 45], [siteGeometry]);

  const [previewX, setPreviewX] = useState<number | null>(null);
  useEffect(() => {
    setPreviewX(null);
  }, [revisionId, projectId]);

  useEffect(() => {
    let cancelled = false;
    api<HeatmapResponse>(`/api/v2/projects/${projectId}/frontage-heatmap?width_m=${curDv?.width ? Math.min(12, Math.max(3, curDv.width)) : 6}&step_m=2`)
      .then(res => { if (!cancelled) setHeatmap(res); })
      .catch(() => { if (!cancelled) setHeatmap(null); });
    return () => { cancelled = true; };
  }, [projectId, revisionId, curDv?.width]);

  const activeX = previewX ?? curDv?.center ?? (plotB[0] + plotB[2]) / 2;
  const activeZone = useMemo(() => {
    if (!heatmap?.zones?.length) return null;
    return heatmap.zones.reduce((best, z) =>
      Math.abs(z.center_x_m - activeX) < Math.abs(best.center_x_m - activeX) ? z : best
    , heatmap.zones[0]);
  }, [heatmap, activeX]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const W = Math.max(540, rect.width || 760);
    const H = 440;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Subtle architectural sky/grid backdrop matching Plotline palette
    const grad = ctx.createLinearGradient(0, 0, 0, H);
    grad.addColorStop(0, '#eef3fc');
    grad.addColorStop(1, '#f8fafd');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    const cx = (plotB[0] + plotB[2]) / 2;
    const cy = (plotB[1] + plotB[3]) / 2;
    const span = Math.max(plotB[2] - plotB[0], plotB[3] - plotB[1], 40);
    const scale = (Math.min(W, H) * 0.72 / span) * zoom;

    const cosY = Math.cos(yaw);
    const sinY = Math.sin(yaw);
    const cosP = Math.cos(pitch);
    const sinP = Math.sin(pitch);

    const project = ([x, y, z]: Vec3): { sx: number; sy: number; depth: number } => {
      const dx = x - cx;
      const dy = y - cy;
      const rx = dx * cosY - dy * sinY;
      const ry = dx * sinY + dy * cosY;
      const py = ry * sinP - z * cosP;
      const depth = ry * cosP + z * sinP;
      const persp = 1 / (1 - depth / (span * 5.5));
      return {
        sx: W * 0.5 + rx * scale * persp,
        sy: H * 0.56 - py * scale * persp,
        depth,
      };
    };

    const drawPoly = (pts3d: Vec3[], fill: string, stroke: string, lineWidth = 1.2, dash?: number[]) => {
      if (pts3d.length < 3) return;
      const proj = pts3d.map(project);
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(proj[0].sx, proj[0].sy);
      for (let i = 1; i < proj.length; i++) ctx.lineTo(proj[i].sx, proj[i].sy);
      ctx.closePath();
      if (fill) {
        ctx.fillStyle = fill;
        ctx.fill();
      }
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = lineWidth;
        if (dash) ctx.setLineDash(dash);
        ctx.stroke();
      }
      ctx.restore();
    };

    const drawPrism = (
      ring: [number, number][],
      z0: number,
      z1: number,
      topFill: string,
      sideFill: string,
      stroke: string,
      dash?: number[],
    ) => {
      if (ring.length < 3) return;
      const clean = ring[0][0] === ring[ring.length - 1][0] && ring[0][1] === ring[ring.length - 1][1]
        ? ring.slice(0, -1)
        : ring;
      // Draw vertical faces back-to-front by average depth
      const faces: { pts: Vec3[]; depth: number }[] = [];
      for (let i = 0; i < clean.length; i++) {
        const a = clean[i];
        const b = clean[(i + 1) % clean.length];
        const quad: Vec3[] = [
          [a[0], a[1], z0],
          [b[0], b[1], z0],
          [b[0], b[1], z1],
          [a[0], a[1], z1],
        ];
        const d = quad.reduce((acc, p) => acc + project(p).depth, 0) / 4;
        faces.push({ pts: quad, depth: d });
      }
      faces.sort((a, b) => a.depth - b.depth);
      for (const f of faces) drawPoly(f.pts, sideFill, stroke, 0.9, dash);
      drawPoly(clean.map(([x, y]) => [x, y, z1]), topFill, stroke, 1.3, dash);
    };

    const drawLabel = (pt: Vec3, text: string, bg: string, fg: string) => {
      const p = project(pt);
      ctx.save();
      ctx.font = '600 11px Inter, "Segoe UI", sans-serif';
      const tw = ctx.measureText(text).width;
      const padX = 7;
      const boxH = 20;
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.roundRect(p.sx - tw / 2 - padX, p.sy - boxH / 2, tw + padX * 2, boxH, 5);
      ctx.fill();
      ctx.fillStyle = fg;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, p.sx, p.sy + 0.5);
      ctx.restore();
    };

    // 1. Subterranean X-Ray strata & buried utility corridors (z = -4.0 to -0.5)
    if (xray) {
      const subFloor: Vec3[] = [
        [plotB[0] - 4, plotB[1] - 10, -4.2],
        [plotB[2] + 4, plotB[1] - 10, -4.2],
        [plotB[2] + 4, plotB[3] + 2, -4.2],
        [plotB[0] - 4, plotB[3] + 2, -4.2],
      ];
      drawPoly(subFloor, 'rgba(16, 27, 49, 0.06)', 'rgba(16, 27, 49, 0.22)', 1, [4, 4]);

      const waterRing = extractRing(siteGeometry.water_corridor);
      if (waterRing.length >= 3) {
        drawPrism(waterRing, -3.2, -1.5, 'rgba(37, 128, 189, 0.82)', 'rgba(26, 98, 148, 0.72)', '#1b6496');
      }
      const elecRing = extractRing(siteGeometry.electrical_corridor);
      if (elecRing.length >= 3) {
        drawPrism(elecRing, -2.0, -0.7, 'rgba(217, 150, 38, 0.86)', 'rgba(176, 118, 24, 0.74)', '#92600e');
      }
    }

    // 2. Ground plane (translucent in X-Ray mode so buried utilities shine through)
    const roadRing = extractRing(siteGeometry.public_road_frontage);
    if (roadRing.length >= 3) {
      drawPoly(roadRing.map(([x, y]) => [x, y, 0]), xray ? 'rgba(218, 224, 232, 0.55)' : '#e2e6ec', '#8d97a6', 1.1);
    }
    const paveRing = extractRing(siteGeometry.public_pavement);
    if (paveRing.length >= 3) {
      drawPoly(paveRing.map(([x, y]) => [x, y, 0.12]), xray ? 'rgba(205, 228, 217, 0.58)' : '#cde4d9', '#73998c', 1.1);
    }
    const plotRing = extractRing(siteGeometry.plot_boundary);
    if (plotRing.length >= 3) {
      drawPoly(plotRing.map(([x, y]) => [x, y, 0.05]), xray ? 'rgba(255, 255, 255, 0.45)' : '#f9fafc', '#334155', 1.6, [6, 4]);
    }

    // 3. Road-frontage heat strip directly painted onto the 3D pavement edge!
    if (heatmap?.zones?.length) {
      for (const z of heatmap.zones) {
        const half = Math.max(0.85, (heatmap.step_m || 2) * 0.44);
        const col =
          z.status === 'clear'
            ? 'rgba(20, 122, 82, 0.55)'
            : z.status === 'review_required'
              ? 'rgba(217, 119, 6, 0.58)'
              : 'rgba(185, 71, 56, 0.62)';
        const strip: Vec3[] = [
          [z.center_x_m - half, plotB[1] - 1.6, 0.22],
          [z.center_x_m + half, plotB[1] - 1.6, 0.22],
          [z.center_x_m + half, plotB[1] - 0.1, 0.22],
          [z.center_x_m - half, plotB[1] - 0.1, 0.22],
        ];
        drawPoly(strip, col, 'rgba(255,255,255,0.5)', 0.6);
      }
    }

    // 4. Surface engineering corridors (accessible, pedestrian, crossing, emergency)
    const accRing = extractRing(siteGeometry.accessible_route_branch);
    if (accRing.length >= 3) {
      drawPrism(accRing, 0.1, 0.45, 'rgba(19, 119, 94, 0.85)', 'rgba(15, 92, 72, 0.8)', '#0f5c48');
    }
    const crossRing = extractRing(siteGeometry.pedestrian_crossing);
    if (crossRing.length >= 3) {
      drawPoly(crossRing.map(([x, y]) => [x, y, 0.18]), 'rgba(51, 75, 82, 0.5)', '#334b52', 1.2, [3, 3]);
    }
    const emgRing = extractRing(siteGeometry.emergency_corridor);
    if (emgRing.length >= 3) {
      drawPrism(emgRing, 0.1, 0.55, 'rgba(158, 107, 84, 0.62)', 'rgba(130, 84, 64, 0.65)', '#8c533c');
    }

    // 5. Baseline ghost driveway (shows where it USED to be!)
    if (showGhost && baselineGeometry?.driveway) {
      const oldRing = extractRing(baselineGeometry.driveway);
      if (oldRing.length >= 3) {
        drawPrism(oldRing, 0.1, 1.3, 'rgba(100, 116, 139, 0.28)', 'rgba(100, 116, 139, 0.22)', '#475569', [5, 3]);
      }
    }

    // 6. Active (or interactive slider preview) driveway
    const dvWidth = curDv?.width || 6.0;
    const dvRing: [number, number][] = previewX !== null
      ? [
          [previewX - dvWidth / 2, plotB[1] - 3.0],
          [previewX + dvWidth / 2, plotB[1] - 3.0],
          [previewX + dvWidth / 2, plotB[1] + 12.0],
          [previewX - dvWidth / 2, plotB[1] + 12.0],
        ]
      : extractRing(siteGeometry.driveway);

    if (dvRing.length >= 3) {
      const isConflict = activeZone?.status === 'conflict';
      const topC = previewX !== null
        ? (isConflict ? 'rgba(185, 71, 56, 0.85)' : activeZone?.status === 'clear' ? 'rgba(20, 122, 82, 0.85)' : 'rgba(217, 119, 6, 0.85)')
        : 'rgba(96, 82, 170, 0.86)';
      const sideC = previewX !== null
        ? (isConflict ? 'rgba(145, 45, 35, 0.78)' : activeZone?.status === 'clear' ? 'rgba(14, 92, 62, 0.78)' : 'rgba(175, 92, 5, 0.78)')
        : 'rgba(72, 60, 138, 0.78)';
      drawPrism(dvRing, 0.15, 1.75, topC, sideC, '#101b31');
    }

    // 7. Proposed building massing (extruded architectural volume with floor-level lines!)
    const bldRing = extractRing(siteGeometry.building_footprint);
    if (bldRing.length >= 3) {
      drawPrism(bldRing, 0.1, 14.5, 'rgba(224, 233, 245, 0.88)', 'rgba(176, 194, 218, 0.74)', '#475569');
      // Subtle floor bands for architectural clarity
      const cleanBld = bldRing[0][0] === bldRing[bldRing.length - 1][0] && bldRing[0][1] === bldRing[bldRing.length - 1][1]
        ? bldRing.slice(0, -1)
        : bldRing;
      for (const zFloor of [4.5, 9.5]) {
        drawPoly(cleanBld.map(([x, y]) => [x, y, zFloor]), '', 'rgba(16, 27, 49, 0.18)', 0.8);
      }
      const bldB = geometryBounds(siteGeometry.building_footprint);
      if (bldB) {
        drawLabel([(bldB[0] + bldB[2]) / 2, (bldB[1] + bldB[3]) / 2, 15.8], 'PROPOSED BUILDING', '#101b31', '#ffffff');
      }
    }

    // 8. Floating 3D engineering callouts
    const waterB = geometryBounds(siteGeometry.water_corridor);
    if (xray && waterB) {
      drawLabel([(waterB[0] + waterB[2]) / 2, plotB[1] - 4.2, -2.2], 'DN300 Water · Depth Unverified', '#2580bd', '#ffffff');
    }
    const elecB = geometryBounds(siteGeometry.electrical_corridor);
    if (xray && elecB) {
      drawLabel([(elecB[0] + elecB[2]) / 2, plotB[1] - 1.0, -1.2], '11kV DEWA · Survey Req.', '#b45309', '#ffffff');
    }
    if (showGhost && baseDv && curDv && Math.abs(baseDv.center - curDv.center) > 0.1) {
      drawLabel([baseDv.center, plotB[1] + 7, 2.3], `Baseline (${baseDv.center.toFixed(1)}m)`, '#475569', '#ffffff');
    }
    drawLabel(
      [activeX, plotB[1] + 4, 2.9],
      previewX !== null ? `Explorer Driveway (${activeX.toFixed(1)}m)` : `Driveway (${activeX.toFixed(1)}m)`,
      previewX !== null ? '#2156d9' : '#6052aa',
      '#ffffff',
    );
  }, [siteGeometry, baselineGeometry, yaw, pitch, zoom, xray, showGhost, plotB, curDv, baseDv, previewX, activeX, heatmap, activeZone]);

  return (
    <section className="pl-card" style={{ padding: 18 }}>
      <div className="pl-card-head" style={{ marginBottom: 12 }}>
        <div>
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <Box size={17} color="#475569" /> 3D site &amp; utilities
            {undeclaredDriveway && <span className="pl-badge warn">Undeclared change</span>}
          </h3>
          <p className="pl-muted" style={{ margin: '4px 0 0', fontSize: 14 }}>
            Drag to orbit · Underground lines represent 2D-projected corridors (invert depth requires DEWA/RTA survey).
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className={`pl-btn sm ${xray ? 'primary' : ''}`} onClick={() => setXray(v => !v)}>
            <Eye size={14} /> {xray ? 'Subsurface On' : 'Subsurface Off'}
          </button>
          {baselineGeometry?.driveway && (
            <button className={`pl-btn sm ${showGhost ? 'primary' : ''}`} onClick={() => setShowGhost(v => !v)}>
              <Layers size={14} /> Baseline Ghost
            </button>
          )}
          <button className="pl-btn sm" onClick={() => { setYaw(-0.62); setPitch(0.58); setZoom(1); setPreviewX(null); }}>
            <RotateCcw size={14} /> Reset View
          </button>
        </div>
      </div>

      <canvas
        ref={canvasRef}
        style={{
          width: '100%',
          height: 440,
          borderRadius: 10,
          border: '1px solid var(--border)',
          cursor: dragState ? 'grabbing' : 'grab',
          display: 'block',
        }}
        onPointerDown={e => {
          e.currentTarget.setPointerCapture(e.pointerId);
          setDragState({ x: e.clientX, y: e.clientY, yaw, pitch });
        }}
        onPointerMove={e => {
          if (!dragState) return;
          setYaw(dragState.yaw + (e.clientX - dragState.x) * 0.008);
          setPitch(Math.max(0.18, Math.min(1.35, dragState.pitch + (e.clientY - dragState.y) * 0.006)));
        }}
        onPointerUp={() => setDragState(null)}
        onPointerCancel={() => setDragState(null)}
        onWheel={e => {
          e.preventDefault();
          setZoom(z => Math.max(0.65, Math.min(2.2, z * (e.deltaY > 0 ? 0.94 : 1.06))));
        }}
      />

      {/* Interactive Road-Frontage Heat Strip & Live Driveway Explorer */}
      <div style={{ marginTop: 14, padding: 14, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 10 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 8 }}>
          <div>
            <strong style={{ color: 'var(--ink)' }}>Road-Frontage Conflict Heat Strip</strong>
            <span className="pl-muted" style={{ marginLeft: 8, fontSize: 13 }}>
              Slide or click any zone to test driveway placement live
            </span>
          </div>
          {heatmap?.recommended_center_x_m != null && (
            <button
              className="pl-btn sm primary"
              onClick={() => setPreviewX(heatmap.recommended_center_x_m)}
            >
              Move to clear zone ({heatmap.recommended_center_x_m} m)
            </button>
          )}
        </div>

        {heatmap?.zones?.length ? (
          <>
            <div style={{ display: 'flex', gap: 3, height: 22, marginBottom: 8 }} role="group" aria-label="Frontage conflict heat strip">
              {heatmap.zones.map(z => {
                const bg = z.status === 'clear' ? '#147a52' : z.status === 'review_required' ? '#d97706' : '#b94738';
                const selected = activeZone?.center_x_m === z.center_x_m;
                return (
                  <button
                    key={z.center_x_m}
                    title={`X=${z.center_x_m}m · ${z.status.replace('_', ' ')}${z.conflicts.length ? ' · ' + z.conflicts.join(', ') : ''}`}
                    onClick={() => setPreviewX(z.center_x_m)}
                    style={{
                      flex: 1,
                      minHeight: 22,
                      padding: 0,
                      border: selected ? '2px solid #101b31' : '1px solid rgba(255,255,255,0.6)',
                      borderRadius: 4,
                      background: bg,
                      cursor: 'pointer',
                      transform: selected ? 'scaleY(1.15)' : 'none',
                    }}
                  />
                );
              })}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 10, margin: 0, flex: '1 1 260px' }}>
                <span style={{ whiteSpace: 'nowrap' }}>Driveway X: <strong>{activeX.toFixed(1)} m</strong></span>
                <input
                  type="range"
                  min={heatmap.zones[0].center_x_m}
                  max={heatmap.zones[heatmap.zones.length - 1].center_x_m}
                  step={0.5}
                  value={activeX}
                  onChange={e => setPreviewX(Number(e.target.value))}
                  style={{ flex: 1, minHeight: 28 }}
                />
              </label>
              {previewX !== null && (
                <button className="pl-btn sm" onClick={() => setPreviewX(null)}>Reset to Actual ({curDv?.center.toFixed(1)} m)</button>
              )}
            </div>

            {activeZone && (
              <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginTop: 10, fontSize: 14 }}>
                {activeZone.status === 'clear' ? (
                  <span className="pl-badge ok"><CheckCircle2 size={13} /> Clear 2D Corridor</span>
                ) : activeZone.status === 'review_required' ? (
                  <span className="pl-badge warn"><AlertTriangle size={13} /> Buffer Proximity — Review</span>
                ) : (
                  <span className="pl-badge err"><ShieldAlert size={13} /> Geometric Conflict</span>
                )}
                <span>
                  {activeZone.conflicts.length > 0
                    ? `Overlaps: ${activeZone.conflicts.join(', ')}`
                    : activeZone.authorities.length > 0
                      ? `Within 1.5 m buffer of: ${activeZone.authorities.join(', ')}`
                      : `No 2D overlaps (min clearance ${activeZone.min_clearance_m ?? '—'} m).`}
                </span>
                {activeZone.authorities.length > 0 && (
                  <span className="pl-muted">Authorities: <strong>{activeZone.authorities.join(' · ')}</strong></span>
                )}
              </div>
            )}
          </>
        ) : (
          <p className="pl-muted" style={{ margin: 0, fontSize: 14 }}>Loading frontage sweep…</p>
        )}
      </div>
    </section>
  );
}
