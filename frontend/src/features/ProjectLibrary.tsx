import {useState,useEffect} from 'react'
import {api,jsonPost} from '../api'
import {Plus,FolderOpen,LayoutGrid,List,MapPin,ArrowUpRight,Files} from 'lucide-react'
export interface ProjectListItem {id:string;name:string;location:string;active_revision_id:string;updated_at:string;preview_id?:string}
export function ProjectLibrary({archived}:{archived:boolean}){
 const [list,set]=useState<ProjectListItem[]>([]),[err,error]=useState(''),[loading,load]=useState(true),[query,search]=useState(''),[grid,layout]=useState(true),[sort,order]=useState('recent'),[editing,edit]=useState<ProjectListItem|null>(null),[saving,save]=useState(false),[launchingDemo,setLaunchingDemo]=useState(false)
 const refresh=()=>{load(true);error('');api<ProjectListItem[]>('/api/v2/projects?archived='+archived).then(set).catch(e=>error(e.message)).finally(()=>load(false))}
 useEffect(refresh,[archived])
 const items=list.filter(p=>(p.name+' '+p.location).toLowerCase().includes(query.toLowerCase())).sort((a,b)=>sort==='name'?a.name.localeCompare(b.name):b.updated_at.localeCompare(a.updated_at))
 async function launchDubaiDemo(){
  setLaunchingDemo(true);error('')
  try{
   const res=await api<{id:string}>('/api/v2/projects/sample-dubai-pack',jsonPost({}))
   location.hash='/'+res.id+'/workspace'
  }catch(e){error(e instanceof Error?e.message:String(e))}finally{setLaunchingDemo(false)}
 }
 async function update(state:string,destination="overview"){
 if(!editing)return
 const confirmation=state==='deleted'?prompt('Type the project name to move it to trash. Files will be retained.',''):null
 if(state==='deleted'&&confirmation===null)return
 save(true);error('')
 try{
 const p=await api<{id:string}>(editing.id?'/api/v2/projects/'+editing.id+'/details':'/api/v2/projects/custom',jsonPost({name:editing.name.trim(),location:editing.location,state,confirmation:confirmation||''},editing.id?'PATCH':'POST'))
 edit(null);if(!editing.id)location.hash='/'+p.id+'/'+destination;else refresh()
 }catch(e){error(String(e))}finally{save(false)}
 }
 const create=<div style={{display:'flex',gap:10,flexWrap:'wrap'}}><button className="pl-btn primary" onClick={()=>edit({id:'',location:'',name:'',active_revision_id:'',updated_at:''})}><Plus/> New project</button><button className="pl-btn" disabled={launchingDemo} onClick={()=>void launchDubaiDemo()}>{launchingDemo?'Loading sample…':'Open sample project'}</button></div>
 return <div className="library"><div className="heading"><h1>{archived?'Archived projects':'Projects'}</h1>{!archived&&list.length>0&&create}</div>
 {err&&!editing&&<p role="alert">{err} <button className="pl-btn" onClick={refresh}>Retry</button></p>}
 {loading?<p>Loading projects…</p>:!list.length&&!err?<section className="welcome"><div><FolderOpen size={42}/><h2>{archived?'No archived projects':'Create your first project'}</h2>{!archived&&<><p>Bring your drawings, revisions and review decisions together in one place — or explore the fictional Dubai Al Safa Residences demo pack in one click.</p>{create}</>}</div>{!archived&&<div className="blueprint" aria-hidden="true"><Files size={100} strokeWidth={1}/></div>}</section>:<>
 <div className="tools"><input className="pl-input" placeholder="Search by name or location" aria-label="Search projects" value={query} onChange={e=>search(e.target.value)}/><select className="pl-select" aria-label="Sort projects" value={sort} onChange={e=>order(e.target.value)}><option value="recent">Recently updated</option><option value="name">Name</option></select><button className="pl-btn" onClick={()=>layout(!grid)}>{grid?<List/>:<LayoutGrid/>}{grid?'List':'Grid'}</button></div>
 <div className={grid?'tiles':'rows'}>{items.map(p=><article key={p.id} className="pl-card">
 {grid&&p.preview_id&&<img loading="lazy" className="tile-photo" alt="" src={'/api/v2/documents/'+p.preview_id+'/pages/1'}/>}<div><h2>{p.name}</h2>{p.location&&<p><MapPin size={16}/> {p.location}</p>}<p>{p.active_revision_id||'Awaiting baseline'} · {new Date(p.updated_at).toLocaleDateString()}</p></div>
 <div className="tools">{!archived&&<a className="pl-btn primary" href={'#/'+p.id+'/overview'}>Open <ArrowUpRight/></a>}<button className="pl-btn" onClick={()=>edit(p)}>Manage</button></div></article>)}</div>{!items.length&&!err&&<p>No matching projects.</p>}</>}
 {editing&&<div className="pl-modal-backdrop"><form className="pl-modal" role="dialog" aria-label="Project details" onSubmit={e=>{e.preventDefault();void update(archived?'archived':'active')}}>
 <h2>{editing.id?'Project details':'New project'}</h2>
 <label>Project name<input autoFocus required minLength={2} maxLength={120} className="pl-input" value={editing.name} onChange={e=>edit({...editing,name:e.target.value})}/></label>
 <label>Location (optional)<input maxLength={120} className="pl-input" value={editing.location} onChange={e=>edit({...editing,location:e.target.value})}/></label>
 {err&&<p role="alert">{err}</p>}
 {!editing.id&&<p>Start with a drawing or create an empty project and add files later.</p>}
 <div className="tools">{!editing.id&&<button className="pl-btn" type="button" disabled={saving||editing.name.trim().length<2} onClick={()=>void update('active','workspace')}>Create and add drawing</button>}<button type="submit" disabled={saving||editing.name.trim().length<2} className="pl-btn primary">{editing.id?'Save changes':'Create project'}</button><button className="pl-btn" type="button" onClick={()=>{edit(null);error('')}}>Cancel</button>
 {editing.id&&<><button disabled={saving} type="button" className="pl-btn" onClick={()=>update(archived?'active':'archived')}>{archived?'Restore':'Archive'}</button>{archived&&<button disabled={saving} className="pl-btn" type="button" onClick={()=>update('deleted')}>Delete</button>}</>}</div></form></div>}</div>
}
