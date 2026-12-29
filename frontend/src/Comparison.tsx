import {useEffect,useRef,useState} from 'react'
import type {V2Document} from './types'
export function Comparison({left,right,overlay,open}:{left?:V2Document;right?:V2Document;overlay:boolean;open:(id:string,title:string,page?:number)=>void}){
 const [zoom,setZoom]=useState(1),[error,fail]=useState(''),[url,setUrl]=useState(''),[quality,describe]=useState('')
 const [hideText,filterText]=useState(true)
 const panels=useRef<(HTMLDivElement|null)[]>([])
 useEffect(()=>{
   if(!overlay||!left||!right||left.id===right.id)return
   fail('');setUrl('');describe('')
   const abort=new AbortController()
   const params=new URLSearchParams({hide_text:String(hideText),from_rev:left.revision_id,to_rev:right.revision_id,page:String(left.selected_page||1),revised_page:String(right.selected_page||1)})
   let objectUrl=''
   fetch('/api/v2/projects/'+right.project_id+'/changes/overlay?'+params,{signal:abort.signal}).then(async response=>{
     if(!response.ok)throw Error((await response.json()).detail||'Unable to compare these pages.')
     const image=await response.blob()
     if(abort.signal.aborted)return
     objectUrl=URL.createObjectURL(image)
     describe([response.headers.get('X-Plotline-Alignment')?.replaceAll('_',' '),response.headers.get('X-Plotline-Warning')].filter(Boolean).join(' · '))
     setUrl(objectUrl)
   }).catch(e=>{if(!abort.signal.aborted)fail(String(e))})
   return ()=>{abort.abort();if(objectUrl)URL.revokeObjectURL(objectUrl)}
 },[overlay,left?.id,right?.id,hideText])
 if(!left||!right||left.id===right.id)return <section className="pl-card">Import two different PDF revisions for a page comparison. Use Geometry to compare traced revisions.</section>
 return <section className="pl-card"><div className="tools"><label>Linked zoom <input type="range" min={1} max={6} step={.25} value={zoom} onChange={e=>setZoom(+e.target.value)}/></label><button className="pl-btn" onClick={()=>{setZoom(1);panels.current.forEach(p=>p?.scrollTo(0,0))}}>Fit pages</button></div>
 {error&&<p role="alert">{error}</p>}
 {overlay&&<label><input type="checkbox" checked={hideText} onChange={e=>filterText(e.target.checked)}/> Ignore changes inside PDF text boxes</label>}
 {overlay&&hideText&&<p>Includes dimensions and overlapping lines. Turn off to check all edits. Scanned text remains visible.</p>}
 {overlay&&<p>{quality||(!error?'Checking alignment…':'')} Red marks removals and green marks additions. Verify pixel changes against source plans.</p>}
 <div style={{display:'grid',gridTemplateColumns:overlay?'1fr':'repeat(2,minmax(0,1fr))',gap:12}}>
 {(overlay?[right]:[left,right]).map((doc,i)=><div key={doc.id} style={{minWidth:0}}>
 {!overlay&&<button className="rowlink" onClick={()=>open(doc.id,doc.title,doc.selected_page)}>{i?'Current':'Baseline'} · {doc.revision_id} · p. {doc.selected_page||1}</button>}
 <div ref={node=>{panels.current[i]=node}} tabIndex={0} style={{overflow:'auto',height:'55vh'}} onScroll={event=>{
 if(overlay)return
 const from=event.currentTarget,to=panels.current[1-i]
 if(!to)return
 const x=from.scrollLeft/Math.max(1,from.scrollWidth-from.clientWidth)*(to.scrollWidth-to.clientWidth)
 const y=from.scrollTop/Math.max(1,from.scrollHeight-from.clientHeight)*(to.scrollHeight-to.clientHeight)
 if(Math.abs(x-to.scrollLeft)>1||Math.abs(y-to.scrollTop)>1)to.scrollTo(x,y)
 }}>
 {(!overlay||url)&&<img alt={overlay?'PDF change overlay':i?'Active PDF':'Baseline PDF'} style={{display:'block',width:zoom*100+'%',maxWidth:'none'}} onError={()=>fail('Source page unavailable. Check the uploaded PDF.')} src={overlay?url:'/api/v2/documents/'+doc.id+'/pages/'+(doc.selected_page||1)}/>}
 </div></div>)}</div></section>
}
