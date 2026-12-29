import {useState} from 'react'
import {api,jsonPost} from './api'

type Sheet={id:string,payload:Record<string,string>}
type Change={paths:Record<string,number>,box:number[],pixels:number,kind:string,labels:string[]}
type Result={weak_overlap:boolean,method:string,landmarks?:number,error:number,coverage:number,tolerance:number,width:number,height:number,
 image:string,changes:Change[],total:number,ink:number,text:Record<string,string[][]>,
 sources:{words:number,limited:boolean,primitives:Record<string,number>}[]}
type Source={title:string,document:string,attachment:string,page:number,quote:string}

const dubaiURL='https://khda.gov.ae/CMS/WebParts/TextEditor/Documents/DubaiUniversalDesignCode.pdf#page=106'
const dubai:Source={title:'Garage access and pedestrian paths',document:'Dubai Universal Design Code, section 6.4',attachment:'',page:106,quote:'Parking or garage doors shall not obstruct an accessible pedestrian path.'}

function Evidence({root,area,drawing,index,requirements,onRefresh}:{root:string,area:Change,drawing:string,index:number,requirements:Sheet[],onRefresh:()=>void}){
 const [source,set]=useState<Source>(),[rid,select]=useState(''),[message,note]=useState(''),[busy,lock]=useState(false)
 const region='Region '+(index+1)+' (baseline x, y, width, height in pixels: '+area.box.join(', ')+')'
 async function check(id:string){
  set(undefined);select(id);note('')
  if(!id)return
  if(id==='dubai'){set(dubai);return}
  lock(true)
  try{set(await api<Source>(root+'/requirements/'+id+'/citation'))}catch(e){note(String(e))}finally{lock(false)}
 }
 const action=source===dubai?'Use only if this provision applies to the project. Request a dimensioned overlay of the door travel and the accessible route at this location. Check the full opening cycle for obstruction. A plan outline alone cannot establish clearance.':source&&('Check '+(area.labels.length?'the area near '+area.labels.join(' '):'the highlighted area')+' against “'+source.title+'”. '+(area.kind==='Removed'?'Request a marked replacement or justification for the apparent removal.':area.kind==='Added'?'Request dimensions and clearances for the apparent addition.':'Request a dimensioned before-and-after detail.')+' Confirm applicability before deciding compliance.')
 async function save(){
  if(!source)return
  lock(true)
  try{
   const fresh=source===dubai?dubai:await api<Source>(root+'/requirements/'+rid+'/citation')
   if(JSON.stringify(source)!==JSON.stringify(fresh))throw Error('Requirement changed. Select it again.')
   await api(root+'/records/issue',jsonPost({title:'Review region '+(index+1)+' — '+source.title,status:'Open',drawing,element:region,
    requirementId:source===dubai?'':rid,description:action,attachment:source.attachment,evidence:region+' · '+source.document+(source===dubai?' ('+dubaiURL+')':' p. '+source.page)+' — '+source.quote}))
   note('Saved to Issues');onRefresh()
  }catch(e){note(String(e))}finally{lock(false)}
 }
 return <div><p>{region}</p>
 <label>Review against a source
 <select className="pl-select" style={{width:'100%'}} value={rid} disabled={busy} onChange={e=>void check(e.target.value)}>
 <option value="">Select a source to check</option><option value="dubai">Dubai code 6.4 - Garage doors</option>{requirements.map(r=><option key={r.id} value={r.id}>{r.payload.title}</option>)}</select></label>
 {!requirements.length&&
 <p>To use a project requirement, attach a project brief or code PDF under Requirements, enter an exact excerpt in Evidence and confirm the requirement.</p>}
 {source&&<><p><a target="_blank" rel="noreferrer" href={source===dubai?dubaiURL:'/api/v2/documents/'+source.attachment+'/file#page='+source.page}>{source.document}{source!==dubai&&' - page '+source.page}</a></p>
 <blockquote>{source.quote}</blockquote><p>{action}</p><button className="pl-btn" disabled={busy||message==='Saved to Issues'} onClick={save}>Create review issue</button></>}
 {message&&<p role="status">{message}</p>}</div>
}

export function SheetReview({project,a,d,saved,onRefresh}:{project:string,a:Sheet,d:Sheet,saved:boolean,onRefresh:()=>void}){
 const root='/api/v2/projects/'+project
 const [result,set]=useState<Result>(),[error,warn]=useState(''),[busy,lock]=useState(false)
 const [hide,toggle]=useState(true),[side,edge]=useState('right'),[margin,omit]=useState(0),[manual,useManual]=useState(saved)
 const [index,pick]=useState(0),[requirements,links]=useState<Sheet[]>([])
 async function run(){
  lock(true);warn('');set(undefined);pick(0);links([])
  try{
   set(await api<Result>(root+'/sheet-review',jsonPost({baseline:a.id,current:d.id,hide_text:hide,side,margin,use_saved:manual})))
   links((await api<Sheet[]>(root+'/records?kind=requirement')).filter(r=>r.payload.status==='Confirmed'&&r.payload.attachment))
  }catch(e){warn(String(e))}finally{lock(false)}
 }
 const [all,showAll]=useState(false)
 const area=result?.changes[index]
 const regions=result?.changes.filter((r,i)=>all||i===0||r.pixels>=Math.max(40,result.changes[0].pixels*.04))||[]
 return <section className="sheet-analysis">
 <div className="tools">
 <button className="pl-btn primary" onClick={run} disabled={busy}>{busy?'Matching sheets…':'Analyse changes'}</button>
 {saved&&<label><input type="checkbox" checked={manual} disabled={busy} onChange={e=>{useManual(e.target.checked);set(undefined)}}/> Use saved landmarks</label>}
 <label><input type="checkbox" checked={hide} disabled={busy} onChange={e=>{toggle(e.target.checked);set(undefined)}}/> Mask PDF text and annotations</label>
 <label>Exclude title strip <select disabled={busy} className="pl-select" value={side} onChange={e=>{edge(e.target.value);set(undefined)}}><option value="right">Right</option><option value="bottom">Bottom</option></select>
 <input type="number" style={{width:65}} min={0} max={40} disabled={busy} value={margin} onChange={e=>{omit(Math.min(40,Math.max(0,Math.round(+e.target.value))));set(undefined)}}/> %</label></div>
 {error&&<p role="alert">{error}</p>}
 {result&&<>
 {result.weak_overlap&&<p role="alert">Little shared linework. Check the landmarks before interpreting these changes.</p>}
 <p role="status">{result.method} alignment · {result.landmarks?result.landmarks+' matches · ':''}{result.error} px error · {result.coverage}% baseline coverage · {result.tolerance} px tolerance</p>
 <p>Green additions · Red removals · Shaded areas excluded. {result.sources.some(s=>!s.words||s.limited)?'Text coverage incomplete. Notes, dimensions and markup may appear as changes. ':''}Check against originals before drawing conclusions.</p>
 <details><summary>PDF linework and text changes</summary>
 {result.sources.map((s,i)=><p key={i}>{i?'Current':'Baseline'} · {s.primitives.l||0} lines · {s.primitives.c||0} curves · {s.primitives.re||0} rectangles · {s.words} words</p>)}
 {Object.entries(result.text).map(([key,[old,next]])=><p key={key}>{key==='numeric'?'Numbers and possible dimensions':key==='title'?'Title block keywords':'Labels'} (first 30) · Removed {old.join(', ')||'—'} · Added {next.join(', ')||'—'}</p>)}</details>
 <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,360px),1fr))',gap:18,marginTop:12}}>
 <svg aria-label="Aligned changes" viewBox={'0 0 '+result.width+' '+result.height} style={{width:'100%',maxHeight:'65vh'}}>
 <image href={result.image} width={result.width} height={result.height}/>
 {area&&<rect x={area.box[0]} y={area.box[1]} width={area.box[2]} height={area.box[3]} stroke="#2456ef" fill="none" strokeWidth="3" vectorEffect="non-scaling-stroke"/>}</svg>
 <div style={{overflowWrap:'anywhere'}}><strong>{!result.ink?'No comparable linework':result.total+' candidate regions'+(result.total>500?' · largest 500 shown':'')}</strong>
 {area&&<>
 <label style={{display:'block'}}><input type="checkbox" checked={all} onChange={e=>{showAll(e.target.checked);pick(0)}}/> Include smaller changes ({regions.length} shown)</label>
 <select className="pl-select" aria-label="Change region" style={{display:'block',width:'100%',marginTop:12}} value={index} onChange={e=>pick(+e.target.value)}>
 {regions.map((r,i)=><option key={i} value={i}>{i+1}. {r.kind} · {r.pixels} px · {r.labels.join(' ')}</option>)}</select>
 {Object.keys(area.paths).length>0&&<p>Baseline paths centred here · {area.paths.l||0} lines · {area.paths.c||0} curves · {area.paths.re||0} rectangles</p>}
 <Evidence key={index} root={root} area={area} drawing={a.payload.title+' → '+d.payload.title} index={index} requirements={requirements} onRefresh={onRefresh}/></>}</div></div></>}
 </section>
}
