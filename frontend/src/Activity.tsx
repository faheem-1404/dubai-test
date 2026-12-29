import React,{useState,useEffect} from 'react'
import {api} from './api'
import type {V2Event,V2Workspace} from './types'

function formatDetail(text: string): string {
  return text
    .replace(/Objectives\s*\[([^\]]+)\]/g, (_, list) => 'Checked ' + list.replace(/['"]/g, ''))
    .replace(/Stop:\s*([a-z_]+)/g, (_, s) => 'Status: ' + s.replace(/_/g, ' '));
}

function formatActor(actor: string): string {
  if (actor === 'plotline_agent' || actor === 'plotline_system') return 'Plotline';
  if (actor === 'engineer') return 'Engineer';
  return actor.replace(/_/g, ' ');
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function Activity({workspace,open}:{workspace:V2Workspace;open:(id:string,title:string,page:number)=>void}){
  const [query,search]=useState('')
  const [offset,move]=useState(0)
  const [events,setEvents]=useState<V2Event[]>([])
  const [status,setStatus]=useState('')
  const [retry,refresh]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    setStatus('Loading activity…')
    const timer=setTimeout(async()=>{
      try {
        const rows=await api<V2Event[]>('/api/v2/projects/'+workspace.project.id+'/activity?search='+encodeURIComponent(query)+'&offset='+offset,{signal:controller.signal})
        if(!controller.signal.aborted){setEvents(rows);setStatus('')}
      }catch{if(!controller.signal.aborted)setStatus('Could not load activity.')}
    },150)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[query,offset,workspace.project.id,workspace.events,retry])
  return <section className="pl-card">
    <div className="pl-card-head" style={{marginBottom:12}}>
      <h2 style={{margin:0}}>Project activity</h2>
      <input className="pl-input" style={{maxWidth:280}} type="search" placeholder="Search activity" aria-label="Search activity" value={query} onChange={e=>{search(e.target.value);move(0)}}/>
    </div>
    {status?<p role="status">{status} {status.startsWith('Could')&&<button className="pl-btn sm" onClick={()=>refresh(retry+1)}>Retry</button>}</p>:<>
      {!events.length&&<p className="pl-muted">No matching activity.</p>}
      <div style={{display:'grid',gap:8}}>
      {events.slice(0,50).map(event=>{
        const doc=workspace.documents.find(d=>event.metadata.document_id?d.id===event.metadata.document_id:!!event.metadata.revision_id&&d.revision_id===event.metadata.revision_id&&d.role==='drawing')
        return <article key={event.id} style={{padding:'10px 0',borderBottom:'1px solid var(--border)'}}>
          <div style={{fontWeight:600,color:'var(--ink)',fontSize:15}}>{formatDetail(event.detail)}</div>
          <div className="pl-muted" style={{fontSize:13,marginTop:3,display:'flex',gap:10,alignItems:'center',flexWrap:'wrap'}}>
            <span>{formatActor(event.actor)} · {formatTime(event.created_at)}</span>
            {doc&&<button className="pl-btn sm" onClick={()=>open(doc.id,doc.title,doc.selected_page||1)}>Open {doc.title}</button>}
          </div>
        </article>
      })}
      </div>
      {offset>0&&<button className="pl-btn sm" onClick={()=>move(offset-50)}>Previous</button>}
      {events.length>50&&<button className="pl-btn sm" onClick={()=>move(offset+50)}>Next</button>}
    </>}
  </section>
}
