import { LoaderCircle } from 'lucide-react';
import type { AgentRun } from '../types';

export interface InvestigationJob {
  id:string; project_id:string; revision_id:string|null; status:string;
  cancel_requested:boolean; message?:string|null; result?:AgentRun|null;
  events:Array<{event_id:number; type:string; tool?:string; execution_status?:string; summary?:string}>;
}

export function InvestigationProgress({job,onCancel}:{job:InvestigationJob;onCancel:()=>void}) {
  const running=['queued','running'].includes(job.status);
  return <section className="pl-card studio-job-progress" aria-label="Investigation progress" aria-live="polite">
    <div className="pl-card-head"><h3>{running ? 'Investigation in progress' : `Investigation ${job.status}`}</h3>{running && <LoaderCircle className="pl-spin" size={16}/>}</div>
    <p className="pl-muted">Review · {job.revision_id || 'No active revision'}</p>
    {job.result && <p>{job.result.provider} / {job.result.provider_status || 'unknown'} / {job.result.inference_provenance || 'no model evidence'}</p>}
    {job.result?.stopping_reason && <p>Stopping reason: {job.result.stopping_reason.replaceAll('_',' ')}</p>}
    {job.events.filter(e=>e.type==='tool_completed'||e.type==='tool_started').slice(-1).map(e=><p key={e.event_id} className="studio-job-event"><strong>{e.type==='tool_completed' ? e.execution_status || 'Completed' : 'Started'}</strong> · {e.tool?.replaceAll('_',' ')}{e.summary && <span>{e.summary}</span>}</p>)}
    {job.message && <p className="pl-muted">{job.message}</p>}
    {running && <button className="pl-btn" disabled={job.cancel_requested} onClick={onCancel}>{job.cancel_requested?'Cancellation requested':'Cancel review'}</button>}
  </section>;
}
