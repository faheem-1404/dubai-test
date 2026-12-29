import {SheetReview} from './SheetReview'
import {Trace} from './Trace'
import {useEffect,useState} from 'react'
import {api,jsonPost} from './api'
type RecordItem={id:string;kind:string;payload:Record<string,string>;updated_at:string}
function useRecords(id:string,kind:string){
 const [rows,set]=useState<RecordItem[]>([]),[err,error]=useState(''),[pending,busy]=useState(false)
 const path='/api/v2/projects/'+id+'/records'
 async function refresh(){error('');try{set(await api<RecordItem[]>(path+'?kind='+kind))}catch(e){error(String(e))}}
 useEffect(()=>{void refresh()},[id,kind])
 async function save(data:Record<string,string>){busy(true);try{await api(path+'/'+kind,jsonPost(data));await refresh();return true}catch(e){error(String(e));return false}finally{busy(false)}}
 return {rows,refresh,save,pending,error,warning:err&&<p role="alert">{err} <button className="pl-btn" onClick={refresh}>Retry</button></p>}
}
export function Register({id,kind,onSaved}:{id:string;kind:string;onSaved?:()=>void}){
 const {rows,save,warning,pending,error}=useRecords(id,kind)
 const [item,edit]=useState<Record<string,string>|null>(null)
 const [suggestions,suggest]=useState<{page:number;text:string}[]>([])
 useEffect(()=>{
   if(!item)return
   const guard=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue=true}
   const navigate=(e:MouseEvent)=>{if((e.target as Element).closest('a[href^="#"]')&&!confirm('Discard unsaved changes?'))e.preventDefault()}
   window.addEventListener('beforeunload',guard);document.addEventListener('click',navigate,true)
   return ()=>{window.removeEventListener('beforeunload',guard);document.removeEventListener('click',navigate,true)}
 },[item])
 const [uploading,upload]=useState(false)
 async function attach(file?:File){
 if(!file||!item)return
 const form=new FormData();form.append('file',file);upload(true)
 try{const doc=await api<{id:string;name:string;excerpt:string;candidates:{text:string;page:number}[]}>('/api/v2/projects/'+id+'/supporting-file',{method:'POST',body:form})
 suggest(doc.candidates);edit({...item,attachment:doc.id,document:doc.name,page:'1',evidence:item.evidence||doc.excerpt})}
 catch(e){error(String(e))}finally{upload(false)}
 }
 const issue=kind==='issue'
 const [links,setLinks]=useState<RecordItem[]>([])
 useEffect(()=>{if(issue)void api<RecordItem[]>('/api/v2/projects/'+id+'/records?kind=requirement').then(setLinks).catch(e=>error(String(e)))},[id,issue])
 const statuses=issue?['Open','Under review','Awaiting information','Ready for verification','Resolved','Reopened']:['Proposed','Confirmed','Reassessment required']
 return <section className="register"><div className="heading"><h1>{issue?'Issues':'Requirements'}</h1><button className="pl-btn primary" disabled={!!item} onClick={()=>{suggest([]);edit({title:'',status:statuses[0]})}}>Add {kind}</button></div>
 {warning}
 {item&&<form className="pl-card" onSubmit={async e=>{e.preventDefault();if(await save(item)){edit(null);onSaved?.()}}}>
 <label>Supporting PDF<input className="pl-input" type="file" accept=".pdf" disabled={uploading} onChange={e=>void attach(e.target.files?.[0])}/></label>
 {!issue&&suggestions.length>0&&<label>Suggested requirement<select className="pl-select" defaultValue="" onChange={e=>{const selected=suggestions[+e.target.value];if(selected)edit({...item,title:selected.text,page:String(selected.page),evidence:selected.text,status:'Proposed'})}}><option value="" disabled>Choose a source line to review</option>{suggestions.map((option,i)=><option value={i} key={i}>Page {option.page} · {option.text}</option>)}</select></label>}
 {item.attachment&&<a href={'/api/v2/documents/'+item.attachment+'/file'} target="_blank" rel="noreferrer">View {item.document}</a>}
 <div className="fields">{(issue?['Title','Description','Owner','Priority','Drawing','Element','Evidence','Comments']:['Title','Description','Document','Page','Element','Evidence']).map(label=><label key={label}>{label}<input className="pl-input" required={label==='Title'||(label==='Evidence'&&item.status==='Resolved')} value={item[label.toLowerCase()]||''} onChange={e=>edit({...item,[label.toLowerCase()]:e.target.value})}/></label>)}
 {issue&&<label>Linked requirement<select className="pl-select" value={item.requirementId||''} onChange={e=>edit({...item,requirementId:e.target.value})}><option value="">No link</option>{links.map(link=><option key={link.id} value={link.id}>{link.payload.title}</option>)}</select></label>}
 <label>Status<select className="pl-select" value={item.status} onChange={e=>edit({...item,status:e.target.value})}>{statuses.map(s=><option key={s}>{s}</option>)}</select></label></div>
 <div className="tools"><button disabled={pending||uploading} className="pl-btn primary">Save {kind}</button><button type="button" disabled={uploading} className="pl-btn" onClick={()=>edit(null)}>Cancel</button></div></form>}
 {rows.map(r=><button key={r.id} className="rowlink" disabled={!!item} onClick={()=>{suggest([]);edit({...r.payload,comments:"",id:r.id})}}><strong>{r.payload.title}</strong>{r.payload.status} · {r.payload.revision||'Project'}{issue&&r.payload.comments&&<span>{r.payload.comments}</span>}</button>)}
 </section>
}
function download(filename:string,text:string,type:string){
 const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([text],{type}));link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
export function Downloads({id,data}:{id:string;data:object}){
 const {rows,warning}=useRecords(id,'issue')
 const requirements=useRecords(id,'requirement')
 const keys=['title','status','priority','owner','description','drawing','element','requirementId','revision','evidence','comments']
 function csv(){download('issues.csv',[keys.join(','),...rows.map(r=>keys.map(k=>'"'+(r.payload[k]||'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"').join(','))].join('\r\n'),'text/csv')}
 return <>{warning}<div className="tools no-print"><button className="pl-btn" onClick={csv}>Export issues CSV</button><button className="pl-btn" onClick={()=>download('review.json',JSON.stringify({...data,issues:rows,requirements:requirements.rows},null,2),'application/json')}>Export review JSON</button></div>{rows.length>0&&<section><h2>Issue register</h2>{rows.map(r=><p key={r.id}>{r.payload.title} · {r.payload.status} · {r.payload.document||r.payload.evidence}</p>)}</section>}{requirements.warning}{requirements.rows.length>0&&<section><h2>Requirements</h2>{requirements.rows.map(r=><p key={r.id}>{r.payload.title} · {r.payload.status} · {r.payload.document||"Manual entry"} {r.payload.page}</p>)}</section>}</>
}
export function Sheets({id,onRefresh}:{id:string;onRefresh:()=>void}){
 const {rows,refresh,save,pending,error,warning}=useRecords(id,'drawing')
 const [file,choose]=useState<File>(),[page,select]=useState(1),[zoom,scale]=useState(1),[opacity,fade]=useState(.5),[mode,view]=useState('Original'),[dx,x]=useState(0),[dy,y]=useState(0)
 type Point=[number,number]
 const [pairs,mark]=useState<Point[]>([])
 const [alignment,setAlignment]=useState('')
 const [base,b]=useState(''),[current,c]=useState('')
 async function upload(){
 if(!file)return
 try{
 const form=new FormData();form.append('file',file)
 const res=await api<{image:string;analysis:string}>('/api/v2/projects/'+id+'/render-sheet?page='+page,{method:'POST',body:form})
 if(await save({title:file.name+' · '+page,image:res.image,analysis:res.analysis})){c('');view('Original')}
 }catch(e){error(String(e))}
 }
 const a=rows.find(r=>r.id===base)||rows.at(-1),d=rows.find(r=>r.id===current)||rows[0]
 const key=a?.id+'-'+d?.id
 useEffect(()=>{mark([]);x(0);y(0);setAlignment('')},[key])
 const registered=JSON.parse(alignment||((d?.payload.reference===a?.id&&d?.payload.registration)||'null')) as number[]|null
 function align(){
 if(!a||!d)return
 const [p,q,r,s,t,u]=pairs
 const vx=s[0]-q[0],vy=s[1]-q[1],wx=r[0]-p[0],wy=r[1]-p[1],den=vx*vx+vy*vy
 if(den<100||wx*wx+wy*wy<100){error('Use two distinct, widely spaced points.');return}
 const m=(wx*vx+wy*vy)/den,n=(wy*vx-wx*vy)/den
 const tx=p[0]-m*q[0]+n*q[1],ty=p[1]-n*q[0]-m*q[1]
 const residual=Math.hypot(m*u[0]-n*u[1]+tx-t[0],n*u[0]+m*u[1]+ty-t[1])
 if(residual>10){error('Check point differs by more than 1% of the sheet width. Choose landmarks again.');return}
 if(!confirm('Check point error '+(residual/10).toFixed(2)+'% of sheet width. Save this visual alignment?'))return
 const registration=JSON.stringify([m,n,tx,ty,residual])
 void save({...d.payload,id:d.id,registration,reference:a.id}).then(ok=>{if(ok){setAlignment(registration);view('Overlay');mark([])}})
 }
 return <details className="sheet"  open={rows.length>0}><summary>Drawing viewer · PDF, PNG or JPEG</summary>
 <p>Save two pages to analyse visible changes. Use the geometry importer below for engineering checks.</p>
 <div className="tools"><input aria-label="Drawing file" type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={e=>choose(e.target.files?.[0])}/><label>Page <input type="number" min="1" max="200" value={page} onChange={e=>select(+e.target.value)}/></label><button className="pl-btn" disabled={pending||!file} onClick={upload}>Save sheet</button></div>{warning}
 {a&&d&&<><Trace key={d.id} project={id} sheet={d} refresh={()=>{void refresh();onRefresh()}}/><div className="tools">
 {[a,d].map((r,i)=><select className="pl-select" key={i} aria-label={i?'Current':'Baseline'} value={r.id} onChange={e=>(i?c:b)(e.target.value)}>{rows.map(rec=><option key={rec.id} value={rec.id}>{rec.payload.title}</option>)}</select>)}
 {['Original','Overlay','Differences','Side by side'].map(m=><button className="pl-btn" key={m} aria-pressed={m===mode} onClick={()=>view(m)}>{m}</button>)}
 <label>Zoom <input type="range" min=".4" max="4" step=".1" value={zoom} onChange={e=>scale(+e.target.value)}/></label>
 {mode!=='Original'&&<><label>X <input type="number" value={dx} onChange={e=>x(+e.target.value)}/></label><label>Y <input type="number" value={dy} onChange={e=>y(+e.target.value)}/></label></>}
 {mode==='Overlay'&&<label>Opacity <input type="range" min="0" max="1" step=".05" value={opacity} onChange={e=>fade(+e.target.value)}/></label>}</div>
 {a.id!==d.id&&<details><summary>Register sheets {registered?' · saved alignment':''}</summary><p>Pick the same three landmarks on both sheets, alternating between baseline and current. The third pair checks the fit. Next: {pairs.length===6?'confirm alignment':(pairs.length%2?'current':'baseline')+' point '+(1+Math.floor(pairs.length/2))}.</p>
 <div style={{display:'flex',alignItems:'start'}}>{[a,d].map((r,i)=><div key={r.id} style={{width:'50%',position:'relative',cursor:'crosshair'}} onClick={e=>{if(pairs.length>=6||pairs.length%2!==i)return;const rect=e.currentTarget.getBoundingClientRect();mark([...pairs,[(e.clientX-rect.left)*1000/rect.width,(e.clientY-rect.top)*1000/rect.width]])}}><img style={{width:'100%',display:'block'}} src={r.payload.image} alt={i?'Current landmarks':'Baseline landmarks'}/>{pairs.map(([px,py],j)=>j%2===i&&<b key={j} style={{position:'absolute',top:0,left:px/10+'%',transform:'translate(-50%,-50%)',marginTop:py/10+'%',background:'#1745bb',color:'white',padding:'2px 6px'}}>{Math.floor(j/2)+1}</b>)}</div>)}</div>
 <button className="pl-btn" onClick={()=>mark([])}>Reset points</button><button className="pl-btn primary" disabled={pairs.length!==6||pending} onClick={align}>Check alignment</button></details>}
 {a.id!==d.id&&<SheetReview key={key+String(registered)} project={id} a={a} d={d} saved={!!registered} onRefresh={onRefresh}/>}
 <div style={{overflow:'auto',maxHeight:'65vh'}}><div style={{display:'flex',position:'relative',width:zoom*100+'%',isolation:'isolate',containerType:'inline-size'}}>
 {mode!=='Original'&&<img alt="Baseline sheet" width={mode==='Side by side'?'50%':'100%'} src={a.payload.image}/>}
 <img alt="Current sheet" src={d.payload.image} style={{width:mode==='Side by side'?'50%':'100%',position:['Overlay','Differences'].includes(mode)?'absolute':'relative',transformOrigin:'0 0',transform:mode==='Original'?'none':'translate('+dx+'px,'+dy+'px)'+(registered&&mode!=='Side by side'?' translate('+registered[2]/10+'%, '+registered[3]/10+'cqw) matrix('+[registered[0],registered[1],-registered[1],registered[0],0,0].join(',')+')':''),opacity:mode==='Overlay'?opacity:1,mixBlendMode:mode==='Differences'?'difference':'normal'}}/></div></div></>}</details>
}
