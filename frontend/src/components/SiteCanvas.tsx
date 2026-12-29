import { useEffect, useId, useRef, useState } from 'react';
import { ZoomIn, ZoomOut, Maximize2, Layers } from 'lucide-react';
import type { Geometry, SiteGeometry } from '../types';

interface Props {
  siteGeometry: SiteGeometry;
  baselineGeometry?: SiteGeometry;
  candidateDriveway?: { center_x_m: number; width_m: number; label: string; feasible: boolean; geometry?: Geometry };
  requestedPosition?: { center: number; width: number };
  undeclaredDriveway?: boolean;
  draggable?: boolean;
  onDrivewayCenterChange?: (x: number) => void;
  onSelectElement?: (id: string) => void;
  selectedElementId?: string;
}
type XY = [number, number];
type Bounds = [number, number, number, number];
const validPoint = (v: unknown): v is XY => Array.isArray(v) && v.length >= 2 && typeof v[0] === 'number' && Number.isFinite(v[0]) && typeof v[1] === 'number' && Number.isFinite(v[1]);
function points(v: unknown): XY[] {
  return validPoint(v) ? [v] : Array.isArray(v) ? v.flatMap(points) : [];
}
export function geometryBounds(g?: Geometry): Bounds | undefined {
  if (!g) return;
  const line = (v: unknown) => Array.isArray(v) && v.length >= 2 && v.every(validPoint);
  const ring = (v: unknown) => Array.isArray(v) && v.length >= 4 && v.every(validPoint) && v[0][0] === v[v.length-1][0] && v[0][1] === v[v.length-1][1];
  const polygon = (v: unknown) => Array.isArray(v) && v.length > 0 && v.every(ring);
  const coordinates = g.coordinates;
  const valid = g.type === 'Point' ? validPoint(coordinates)
    : g.type === 'LineString' ? line(coordinates)
    : g.type === 'MultiLineString' ? Array.isArray(coordinates) && coordinates.length > 0 && coordinates.every(line)
    : g.type === 'Polygon' ? polygon(coordinates)
    : g.type === 'MultiPolygon' ? Array.isArray(coordinates) && coordinates.length > 0 && coordinates.every(polygon)
    : false;
  if (!valid) return;
  const ps = points(coordinates);
  if (ps.length) return [Math.min(...ps.map(p=>p[0])), Math.min(...ps.map(p=>p[1])), Math.max(...ps.map(p=>p[0])), Math.max(...ps.map(p=>p[1]))];
  return;
}
export function drivewayDimensions(g?: Geometry) {
  const b = geometryBounds(g);
  if (!b || b[2] <= b[0]) return null;
  return { center: Number.isFinite(g?.center_x_m) ? g!.center_x_m! : (b[0]+b[2])/2, width: Number.isFinite(g?.width_m) && g!.width_m! > 0 ? g!.width_m! : b[2]-b[0] };
}
const layers: {key: keyof SiteGeometry; label: string; color: string; fill: string; id: string}[] = [
  {key:'public_road_frontage', label:'Road frontage', color:'#969c9b', fill:'#e6e8e5', id:'ROAD'},
  {key:'plot_boundary', label:'Plot boundary', color:'#454d53', fill:'#f9faf7', id:'PLOT'},
  {key:'building_footprint', label:'Building footprint', color:'#71828a', fill:'#dce3e7', id:'BUILDING'},
  {key:'public_pavement', label:'Public pavement', color:'#73998c', fill:'#cde4d9', id:'PAVEMENT'},
  {key:'water_corridor', label:'Water corridor', color:'#2580bd', fill:'#b8def4', id:'WATER'},
  {key:'electrical_corridor', label:'Electrical corridor', color:'#b88832', fill:'#f5e4bc', id:'ELECTRICAL'},
  {key:'emergency_corridor', label:'Emergency corridor', color:'#9e6b54', fill:'#edddd3', id:'EMERGENCY'},
  {key:'parking_ramp', label:'Parking ramp', color:'#6b7781', fill:'#cdd5db', id:'RAMP'},
  {key:'pedestrian_route_main', label:'Pedestrian route', color:'#157960', fill:'#8ec9b9', id:'PEDESTRIAN'},
  {key:'accessible_route_branch', label:'Accessible route', color:'#13775e', fill:'#8ec9b9', id:'ACCESSIBLE'},
  {key:'pedestrian_crossing', label:'Crossing', color:'#334b52', fill:'#a1b5b7', id:'CROSSING'},
  {key:'pedestrian_entrance', label:'Pedestrian entrance', color:'#126a56', fill:'#126a56', id:'ENTRANCE'},
  {key:'driveway', label:'Vehicle driveway', color:'#6052aa', fill:'#c9c1ed', id:'DRIVEWAY'},
];
export function SiteCanvas({ siteGeometry, baselineGeometry, candidateDriveway, requestedPosition, undeclaredDriveway, draggable, onDrivewayCenterChange, onSelectElement, selectedElementId }: Props) {
  const [zoom,setZoom]=useState(1);
  const [pan,setPan]=useState({x:0,y:0});
  const [drag,setDrag]=useState<{x:number;y:number;px:number;py:number;driveway:boolean}|null>(null);
  const [hidden,setHidden]=useState<string[]>([]);
  const [mode,setMode]=useState<'overlay'|'current'|'baseline'>('overlay');
  const [selected,setSelected]=useState('driveway');
  const svgRef=useRef<SVGSVGElement>(null);
  useEffect(()=>{
    const el=svgRef.current;
    if(!el)return;
    const fitLabels=()=>{const m=el.getScreenCTM(); if(m?.a)el.style.setProperty('--label-size',Math.min(30,Math.max(8,14/m.a))+'px')};
    const observer=new ResizeObserver(fitLabels);observer.observe(el);fitLabels();
    return ()=>observer.disconnect()
  },[zoom,siteGeometry]);
  const clipId=useId();
  const active=mode==='baseline' && baselineGeometry ? baselineGeometry : siteGeometry;
  const unitLabel = active.units || 'unverified units';
  const isMetres = /^(m|metres?|meters?)$/i.test(unitLabel);
  const old=baselineGeometry?.driveway;
  const all=[...layers.flatMap(l=>[siteGeometry[l.key],baselineGeometry?.[l.key]]),candidateDriveway?.geometry].filter((g):g is Geometry=>!!g && typeof g==='object' && 'coordinates' in g);
  const bounds=all.map(geometryBounds).filter((b):b is Bounds=>!!b);
  const extent:Bounds=bounds.length?[Math.min(...bounds.map(b=>b[0])),Math.min(...bounds.map(b=>b[1])),Math.max(...bounds.map(b=>b[2])),Math.max(...bounds.map(b=>b[3]))]:[0,0,1,1];
  const scale=Math.min(760/Math.max(extent[2]-extent[0],1),510/Math.max(extent[3]-extent[1],1));
  const X=(x:number)=>50+(x-extent[0])*scale;
  const Y=(y:number)=>42+(extent[3]-y)*scale;
  const w=(extent[2]-extent[0])*scale+100, h=(extent[3]-extent[1])*scale+84;
  useEffect(()=>{const layer=layers.find(l=>'EL-'+l.id===selectedElementId);if(layer)setSelected(layer.key);},[selectedElementId]);
  useEffect(()=>{
    const svg=svgRef.current;if(!svg)return;
    const wheel=(e:WheelEvent)=>{
      const matrix=svg.getScreenCTM();if(!matrix)return;
      e.preventDefault();
      const next=Math.max(.65,Math.min(4,zoom*Math.exp(-e.deltaY*.0015)));
      if(next===zoom)return;
      const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
      const oldX=(w-w/zoom)/2-pan.x,oldY=(h-h/zoom)/2-pan.y;
      const fracX=(point.x-oldX)/(w/zoom),fracY=(point.y-oldY)/(h/zoom);
      setPan({x:(w-w/next)/2-point.x+fracX*w/next,y:(h-h/next)/2-point.y+fracY*h/next});setZoom(next);
    };
    svg.addEventListener('wheel',wheel,{passive:false});return()=>svg.removeEventListener('wheel',wheel);
  },[zoom,pan.x,pan.y,w,h]);
  function path(g?:Geometry):string {
    if (!g) return '';
    const line=(ring:unknown,close:boolean)=>Array.isArray(ring)&&ring.every(validPoint)&&ring.length>=(close?3:2)?ring.map((p,i)=>(i?'L':'M')+X(p[0])+','+Y(p[1])).join(' ')+(close?' Z':''):'';
    const c=g.coordinates;
    if (g.type==='Polygon' && Array.isArray(c)) return c.map(r=>line(r,true)).join(' ');
    if (g.type==='MultiPolygon' && Array.isArray(c)) return c.flatMap(p=>Array.isArray(p)?p.map(r=>line(r,true)):[]).join(' ');
    if (g.type==='LineString') return line(c,false);
    if (g.type==='MultiLineString' && Array.isArray(c)) return c.map(r=>line(r,false)).join(' ');
    return '';
  }
  const getG=(key:keyof SiteGeometry)=>{const g=active[key];return typeof g==='object'?g:undefined;};
  const dv=siteGeometry.driveway, cur=drivewayDimensions(dv), prev=drivewayDimensions(old);
  const delta=cur&&prev?cur.center-prev.center:null;
  const plot=geometryBounds(active.plot_boundary);
  const absent=layers.filter(l=>{const g=getG(l.key);return !geometryBounds(g)||!(g?.type==='Point'||path(g));});
  const visible=(key:string)=>!hidden.includes(key);
  const select=(key:string,id:string)=>{setSelected(key);onSelectElement?.('EL-'+id);};
  return <section className="pl-canvas-box drawing-board">
    <div className="drawing-heading"><div><strong>Site plan</strong><span> · {isMetres ? "Geometry in metres" : "Coordinates in " + unitLabel}</span></div><div className="drawing-mode">
      {baselineGeometry&&(['overlay','current','baseline'] as const).map(m=><button key={m} className={mode===m?'active':''} onClick={()=>setMode(m)}>{m==='overlay'?'Compare':m==='current'?'Current':'Baseline'}</button>)}
    </div></div>
    <div className="drawing-stage">
      {!bounds.length?<div className="drawing-empty">No renderable geometry supplied. Import calibrated site geometry to continue.</div>:
      <svg ref={svgRef} tabIndex={0} onKeyDown={e=>{if(e.key==='+'||e.key==='='){e.preventDefault();setZoom(z=>Math.min(4,z+.25));}else if(e.key==='-'){e.preventDefault();setZoom(z=>Math.max(.65,z-.25));}else if(e.key==='0'){setZoom(1);setPan({x:0,y:0});}}} viewBox={`${(w-w/zoom)/2-pan.x} ${(h-h/zoom)/2-pan.y} ${w/zoom} ${h/zoom}`} aria-label="Interactive site geometry drawing" role="img"
        onPointerDown={e=>{if(e.target===e.currentTarget){e.currentTarget.setPointerCapture(e.pointerId);setDrag({x:e.clientX,y:e.clientY,px:pan.x,py:pan.y,driveway:false});}}}
        onPointerMove={e=>{if(!drag)return;const matrix=e.currentTarget.getScreenCTM();if(!matrix)return; if(drag.driveway){const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse()); const x=extent[0]+(p.x-50)/scale;onDrivewayCenterChange?.(Math.round(x*10)/10);}else setPan({x:drag.px+(e.clientX-drag.x)/matrix.a,y:drag.py+(e.clientY-drag.y)/matrix.d});}}
        onPointerUp={()=>setDrag(null)} onPointerCancel={()=>setDrag(null)}>
        <defs><pattern id={clipId+'grid'} width={scale*5} height={scale*5} patternUnits="userSpaceOnUse"><path d={`M ${scale*5} 0 L 0 0 0 ${scale*5}`} stroke="#d8ddd9" strokeWidth=".55" fill="none"/></pattern>
        <pattern id={clipId+'hatch'} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" fill="#f5c9c2"/><path d="M0 0V7" stroke="#b94738" strokeWidth="2"/></pattern>
        <clipPath id={clipId+'dv'}><path d={path(dv)} fillRule="evenodd"/></clipPath></defs>
        <rect x="0" y="0" width={w} height={h} fill={`url(#${clipId}grid)`} pointerEvents="none"/>
        {layers.map(l=>{const g=getG(l.key); const b=geometryBounds(g); if(!g||!b||!visible(l.key))return null;const d=path(g);return <g key={l.key} onClick={()=>select(l.key,l.id)} style={{cursor:'pointer'}} onPointerDown={e=>{if(draggable&&l.key==='driveway'&&mode!=='baseline'){const svg=e.currentTarget.ownerSVGElement;svg?.setPointerCapture(e.pointerId);setDrag({x:e.clientX,y:e.clientY,px:0,py:0,driveway:true});}}}>
          {g.type==='Point'&&validPoint(g.coordinates)?<circle cx={X(g.coordinates[0])} cy={Y(g.coordinates[1])} r="5" fill={l.color}/>:d&&<path d={d} fill={g.type.includes('Line')?'none':l.fill} fillOpacity={l.key==='driveway'?.72:.76} fillRule="evenodd" stroke={l.color} strokeWidth={selected===l.key?2.5:1.4} strokeDasharray={l.key==='plot_boundary'?'7 4':undefined} strokeLinejoin="round"/>}
          {['building_footprint','emergency_corridor','accessible_route_branch'].includes(l.key)&&<text x={X((b[0]+b[2])/2)} y={Y((b[1]+b[3])/2)} className="drawing-label" textAnchor="middle" pointerEvents="none">{l.label}</text>}
        </g>})}
        {mode==="overlay"&&baselineGeometry&&layers.filter(l=>l.key!=="driveway"&&visible(l.key)).map(l=>{const before=baselineGeometry[l.key];const now=siteGeometry[l.key];return typeof before==="object"&&geometryBounds(before)&&JSON.stringify(before.coordinates)!==JSON.stringify(typeof now==="object"?now.coordinates:null)?<path key={"old-"+l.key} d={path(before)} stroke="#65737e" strokeWidth="1.8" strokeDasharray="6 4" fill="none" pointerEvents="none"/>:null;})}
        {mode==='overlay'&&old&&visible('driveway')&&delta!==null&&Math.abs(delta)>0.0001&&<><path d={path(old)} stroke="#65737e" strokeWidth="2" strokeDasharray="7 4" fill="#aab5c1" fillOpacity=".3"/><text x={X(prev!.center)} y={Y(geometryBounds(old)![3])-9} textAnchor="middle" className="drawing-label drawing-baseline">Baseline</text></>}
        {mode!=='baseline'&&visible('driveway')&&['water_corridor','pedestrian_crossing','electrical_corridor'].filter(visible).map(k=><path key={k} d={path(getG(k as keyof SiteGeometry))} clipPath={`url(#${clipId}dv)`} fill={`url(#${clipId}hatch)`} pointerEvents="none"/>)}
        {mode==='overlay'&&cur&&prev&&delta!==null&&Math.abs(delta)>.0001&&visible('driveway')&&<g pointerEvents="none"><path d={`M${X(prev.center)},${Y(extent[1])-10} H${X(cur.center)}`} stroke="#6650a1" strokeDasharray="4 3" strokeWidth="2"/><text x={X((prev.center+cur.center)/2)} y={Y(extent[1])-17} textAnchor="middle" className="drawing-label">Δ {Math.abs(delta).toFixed(1)} {isMetres ? "m" : unitLabel} (X)</text></g>}
        {candidateDriveway?.geometry&&mode!=='baseline'&&<g><path d={path(candidateDriveway.geometry)} stroke={candidateDriveway.feasible?'#147a52':'#b4640b'} strokeWidth="3" strokeDasharray="7 3" fill={candidateDriveway.feasible?'#82c8a3':'#f3d39c'} fillOpacity=".75"/>{geometryBounds(candidateDriveway.geometry)&&<text x={X(candidateDriveway.center_x_m)} y={Y(geometryBounds(candidateDriveway.geometry)![3])-10} textAnchor="middle" className="drawing-label drawing-candidate">Candidate</text>}</g>}
        {requestedPosition&&mode!=='baseline'&&plot&&<g pointerEvents="none"><path d={`M${X(requestedPosition.center)},${Y(plot[1])-30} V${Y(plot[1])+30}`} stroke="#b4640b" strokeWidth="2" strokeDasharray="3 3"/><path d={`M${X(requestedPosition.center-requestedPosition.width/2)},${Y(plot[1])+31} H${X(requestedPosition.center+requestedPosition.width/2)}`} stroke="#b4640b" strokeWidth="3"/><text x={X(requestedPosition.center)} y={Y(plot[1])+45} textAnchor="middle" className="drawing-label">Requested X · not evaluated</text></g>}
        {plot&&<text x={X(plot[0])} y={Y(plot[3])-15} className="drawing-label" textAnchor="start">PLOT BOUNDARY · {+(plot[2]-plot[0]).toFixed(2)} {isMetres ? "m" : unitLabel} × {+(plot[3]-plot[1]).toFixed(2)} {isMetres ? "m" : unitLabel}</text>}
        <g transform={`translate(${w-35} 22)`}><text textAnchor="middle" className="drawing-label">+Y</text><path d="M0 8V27 M-4 13L0 8L4 13" stroke="#45525a" fill="none"/></g>
      </svg>}
      <div className="drawing-zoom"><button aria-label="Zoom out" onClick={()=>setZoom(z=>Math.max(.65,z-.25))}><ZoomOut size={16}/></button><span>{Math.round(zoom*100)}%</span><button aria-label="Zoom in" onClick={()=>setZoom(z=>Math.min(4,z+.25))}><ZoomIn size={16}/></button><button aria-label="Fit to drawing" onClick={()=>{setZoom(1);setPan({x:0,y:0})}}><Maximize2 size={15}/></button></div>
    </div>
    <div className="drawing-footer">{undeclaredDriveway&&<span className="pl-badge purple">UNDECLARED</span>}<span>{mode==='baseline'?'Historical geometry':candidateDriveway?'Scenario preview · professional review required':'2D supplied geometry · subsurface clearance unverified'}</span><details><summary><Layers size={13}/> Layers ({layers.length-hidden.length})</summary><div className="drawing-layers">{layers.map(l=><label key={l.key}><input type="checkbox" checked={visible(l.key)} onChange={()=>setHidden(h=>h.includes(l.key)?h.filter(x=>x!==l.key):[...h,l.key])}/><i style={{background:l.color}}/>{l.label}{absent.includes(l)&&' (missing)'}</label>)}</div></details></div>
    <div className="drawing-key">{[...(baselineGeometry&&mode==="overlay"?[["#65737e","Baseline"]]:[]),["#6052aa",mode==="baseline"?"Historical driveway":"Current driveway"],["#2580bd","Water"],["#13775e","Pedestrian / accessible"],["#b88832","Electrical"],["#b94738","2D overlap"],...(candidateDriveway?[["#147a52","Candidate"]]:[])].map(([color,label])=><span key={label}><i style={{background:color}}/>{label}</span>)}</div>
    {absent.length>0&&<div className="drawing-missing">Missing or invalid: {absent.map(l=>l.label).join(', ')}. No substitute geometry shown.</div>}
  </section>;
}
