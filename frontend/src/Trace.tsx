import {useState} from 'react'
import {api,jsonPost} from './api'
type Point=[number,number]
type Shape=Record<string,Point[]>
type Sheet={id:string;payload:Record<string,string>}
const layers=['plot_boundary','driveway','building_footprint','parking_ramp','water_corridor','electrical_corridor','emergency_corridor','accessible_route_branch','public_pavement','pedestrian_route_main']
const distance=(a:Point,b:Point)=>Math.hypot(a[0]-b[0],a[1]-b[1])
export function Trace({sheet,project,refresh}:{sheet:Sheet;project:string;refresh:()=>void}){
 const [layer,setLayer]=useState('scale'),[points,setPoints]=useState<Shape>(()=>JSON.parse(sheet.payload.trace||'{}'))
 const [length,setLength]=useState(sheet.payload.lengthMetres||''),[revision,code]=useState(''),[msg,notice]=useState(''),[busy,working]=useState(false)
 const line=points.scale||[], factor=line.length===2?Number(length)/distance(line[0],line[1]):0
 const calibrated=Number.isFinite(factor)&&factor>0
 const path=points[layer]||[]
 function update(value:Point[]){setPoints({...points,[layer]:value});notice('Unsaved points')}
 async function save(draft:boolean){
 working(true)
 try{
 await api('/api/v2/projects/'+project+'/records/drawing',jsonPost({...sheet.payload,id:sheet.id,trace:JSON.stringify(points),lengthMetres:length}))
 if(draft){
 const origin=points.plot_boundary[0]
 const geom:Record<string,unknown>={units:'metres',coordinate_reference:'LOCAL_PLOT_METRES'}
 for(const key of layers){
 const ring=points[key];if(!ring?.length)continue
 const isLine=key==='pedestrian_route_main'
 if(ring.length<(isLine?2:3))throw Error('Finish or clear '+key)
 const xy=ring.map(([x,y])=>[(x-origin[0])*factor,(origin[1]-y)*factor])
 geom[key]={type:isLine?'LineString':'Polygon',coordinates:isLine?xy:[[...xy,xy[0]]]}
 }
 const body={site_geometry:geom,save_as_draft:true,revision_code:revision.trim(),stated_description:'Manually traced from '+sheet.payload.title}
 const result=await api<{lifecycle_state:string}>('/api/v2/projects/'+project+'/upload-revision',jsonPost(body))
 notice('Saved '+revision+' · '+result.lifecycle_state.replaceAll('_',' '));refresh()
 }else notice('Trace saved')
 }catch(e){notice(String(e))}finally{working(false)}
 }
 return <details><summary>Calibrate and trace current sheet</summary>
 <p>Mark two ends of a known distance and enter its length in metres. Trace each feature in order. Start the plot at the same lower-left reference point on each revision. Use flat, undistorted plans only.</p>
 <div className="tools"><select aria-label="Trace feature" className="pl-select" value={layer} onChange={e=>setLayer(e.target.value)}>{['scale','measure',...layers].map(k=><option value={k} key={k}>{k.replaceAll('_',' ')}</option>)}</select>
 <label>Known distance (m) <input type="number" value={length} min="0" onChange={e=>setLength(e.target.value)}/></label>
 <button className="pl-btn" onClick={()=>update(path.slice(0,-1))}>Undo point</button><button className="pl-btn" onClick={()=>update([])}>Clear feature</button></div>
 <div style={{position:'relative',cursor:'crosshair'}} onClick={e=>{
 const rect=e.currentTarget.getBoundingClientRect()
 const pt:Point=[1000*(e.clientX-rect.left)/rect.width,1000*(e.clientY-rect.top)/rect.width]
 update(['measure','scale'].includes(layer)&&path.length===2?[pt]:[...path,pt])
 }}>
 <img src={sheet.payload.image} style={{display:'block',width:'100%'}} alt="Sheet for tracing" draggable={false}/>
 <svg style={{position:'absolute',inset:0,width:'100%',height:'100%',pointerEvents:'none'}}>{Object.entries(points).map(([name,pts])=><g key={name} stroke={layer===name?'#e14320':'#1255be'} strokeWidth={2}>{pts.map(([x,y],i)=><g key={i}><circle cx={x/10+'%'} cy={y/10+'%'} r="3" fill="white"/>{(i>0||(!['scale','measure','pedestrian_route_main'].includes(name)&&pts.length>2))&&<line x1={x/10+'%'} y1={y/10+'%'} x2={pts[(i+pts.length-1)%pts.length][0]/10+'%'} y2={pts[(i+pts.length-1)%pts.length][1]/10+'%'}/>}</g>)}</g>)}</svg></div>
 <p>{calibrated?'Scale set from supplied distance':'Scale required'} · {path.length} points {calibrated&&points.measure?.length===2&&' · '+(distance(points.measure[0],points.measure[1])*factor).toFixed(2)+' m'}</p>
 <div className="tools"><button disabled={busy} className="pl-btn" onClick={()=>save(false)}>Save trace</button>
 <input className="pl-input" placeholder="Draft revision code" value={revision} onChange={e=>code(e.target.value)}/>
 <button className="pl-btn primary" disabled={busy||!calibrated||!(points.plot_boundary?.length>=3)||!revision.trim()} onClick={()=>save(true)}>Save traced draft</button></div><p role="status">{msg}</p></details>
}
