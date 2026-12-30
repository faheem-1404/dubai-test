import type {V2Workspace,ChangesResponse} from '../types';
import {SiteCanvas} from '../components/SiteCanvas';
import {DubaiHub} from '../components/DubaiHub';
import {JudgeWalkthroughBar} from '../components/JudgeWalkthroughBar';
import {PackIntakeDropzone} from '../components/PackIntakeDropzone';
export function OverviewView({workspace:w,onNavigate:go,changes}:{workspace:V2Workspace;onNavigate:(s:string)=>void;changes:ChangesResponse|null}){
const r=w.active_revision;
return <><div className="heading"><div><h1>{w.project.name}</h1><p>{w.project.location}</p></div><button className="pl-btn primary" onClick={()=>go('workspace')}>{r?'Review drawings':'Upload baseline'}</button></div>
<JudgeWalkthroughBar onNavigate={go}/>
<DubaiHub workspace={w} changes={changes} onNavigate={go}/>
<PackIntakeDropzone projectId={w.project.id}/>
<div className="overview"><section className="pl-card"><h2>{r?.revision_code||'Add your first drawing'}</h2>{r?<SiteCanvas siteGeometry={r.site_geometry}/>:<p>Start with a PDF, an image or structured geometry. Add a revision after saving the baseline.</p>}</section>
<section className="pl-card"><h2>Review queue</h2>{[['workspace','Revisions',w.revisions.length],['workspace','Detected changes',changes?.changes.length??'—'],['coordination','Engineering tasks',w.tasks.length],['dna','Findings',w.findings.length]].map(([key,label,count])=><button className="rowlink" key={label} onClick={()=>go(String(key))}>{label}<b>{count}</b></button>)}</section></div>
<h2>Recent activity</h2>{w.events.slice(0,8).map(e=><p key={e.id}>{e.detail}</p>)}</>
}