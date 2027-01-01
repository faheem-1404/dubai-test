import {Activity} from './Activity'
import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  LayoutDashboard, Layers, Dna, Users, Compass, ClipboardCheck,
  Network, BarChart3, LoaderCircle, X, ShieldCheck, Plus, FolderOpen, PanelLeftClose, PanelLeftOpen, FileText,
} from 'lucide-react';
import './style.css';
import { api, jsonPost } from './api';
import type {
  V2Workspace, ChangesResponse, ApprovalCondition, CommunityImpactResponse,
  ScenarioResult, AgentRun,
} from './types';
import { OverviewView } from './views/OverviewView';
import { DesignWorkspaceView } from './views/DesignWorkspaceView';
import { ApprovalDnaView } from './views/ApprovalDnaView';
import { CommunityImpactView } from './views/CommunityImpactView';
import { DesignAlternativesView } from './views/DesignAlternativesView';
import { CoordinationCentreView } from './views/CoordinationCentreView';
import { ProjectMemoryView } from './views/ProjectMemoryView';
import { BenchmarkView } from './views/BenchmarkView';
import { PdfEvidenceModal } from './components/PdfEvidenceModal';
import { SiteCanvas } from './components/SiteCanvas';
import { ProjectLibrary, type ProjectListItem } from './features/ProjectLibrary';
import { ReviewReport } from './features/ReviewReport';
import type { InvestigationJob } from './features/InvestigationProgress';
import './workspace.css';
import {Register, Sheets, Downloads} from './Records';
import {useLang} from './i18n';
import {CopilotChat} from './components/CopilotChat';
import {ImageAndCloudTools} from './components/ImageAndCloudTools';

const projectCache = new Map<string, {
  workspace: V2Workspace;
  changes: ChangesResponse | null;
  conditions: ApprovalCondition[];
  dependencyPaths: any[];
  hasHistoricalCorrespondence: boolean;
  staleDocs: any[];
  impact: CommunityImpactResponse | null;
  agentRuns: AgentRun[];
  memory: any;
  regulatory: any;
  scenario: ScenarioResult | null;
}>();

export function Project({id,tab,setTab}:{id:string;tab:string;setTab:(s:string)=>void}) {
const {lang,setLang}=useLang();
const activeProjectId=id;
const cached = projectCache.get(id);

const alive=useRef(true);
useEffect(()=>{alive.current=true;return ()=>{alive.current=false;refreshSeqRef.current++}},[]);
  const [job, setJob] = useState<InvestigationJob | null>(null);
  const pollingJob = useRef<string | null>(null);
  const [workspace, setWorkspace] = useState<V2Workspace | null>(cached?.workspace ?? null);
  const [changes, setChanges] = useState<ChangesResponse | null>(cached?.changes ?? null);
  const [conditions, setConditions] = useState<ApprovalCondition[]>(cached?.conditions ?? []);
  const [dependencyPaths, setDependencyPaths] = useState<any[]>(cached?.dependencyPaths ?? []);
  const [hasHistoricalCorrespondence, setHasHistoricalCorrespondence] = useState<boolean>(cached?.hasHistoricalCorrespondence ?? false);
  const [staleDocs, setStaleDocs] = useState<any[]>(cached?.staleDocs ?? []);
  const [impact, setImpact] = useState<CommunityImpactResponse | null>(cached?.impact ?? null);
  const [scenario, setScenario] = useState<ScenarioResult | null>(cached?.scenario ?? null);
  const [agentRuns, setAgentRuns] = useState<AgentRun[]>(cached?.agentRuns ?? []);
  const [memory, setMemory] = useState<any>(cached?.memory ?? null);
  const [regulatory, setRegulatory] = useState<any>(cached?.regulatory ?? null);
  const [benchmark, setBenchmark] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pdfModal, setPdfModal] = useState<{ id: string; title?: string; page: number } | null>(null);
  const refreshSeqRef = useRef(0);

  async function refreshAll(targetId?: string) {
    const seq = ++refreshSeqRef.current;
    const pid = targetId || id;
    const failures: string[] = [];
    const failed = <T,>(name: string, value: T) => (e: Error) => {
      failures.push(name + ' unavailable (' + e.message + ')');
      return value;
    };

    // Phase 1: Render page IMMEDIATELY as soon as primary workspace loads (no waiting on all 8 endpoints!)
    const wsPromise = api<V2Workspace>(`/api/v2/projects/${pid}`);
    const chgPromise = api<ChangesResponse>(`/api/v2/projects/${pid}/changes`).catch(failed('Changes', null));
    const dnaPromise = api<{ conditions: ApprovalCondition[]; dependency_paths?: any[]; has_historical_correspondence?: boolean; stale_supporting_documents: any[] }>(`/api/v2/projects/${pid}/approval-dna`).catch(failed('Requirements', { conditions: [], dependency_paths: [], has_historical_correspondence: false, stale_supporting_documents: [] }));
    const impPromise = api<CommunityImpactResponse>(`/api/v2/projects/${pid}/community-impact`).catch(failed('Impact', null));
    const runsPromise = api<AgentRun[]>(`/api/v2/projects/${pid}/agent/runs`).catch(failed('Investigations', []));
    const memPromise = api<any>(`/api/v2/projects/${pid}/memory`).catch(failed('History', null));
    const regPromise = api<any>('/api/v2/regulatory').catch(failed('Regulations', null));
    const scnsPromise = api<ScenarioResult[]>(`/api/v2/projects/${pid}/scenarios`).catch(failed('Alternatives', []));

    const ws = await wsPromise;
    if (seq !== refreshSeqRef.current) return;
    setWorkspace(ws);

    // Phase 2: Hydrate remaining tabs in parallel without blocking initial paint
    const [chg, dna, imp, runs, mem, reg, scns] = await Promise.all([
      chgPromise, dnaPromise, impPromise, runsPromise, memPromise, regPromise, scnsPromise,
    ]);
    if (seq !== refreshSeqRef.current) return;
    const matchedScenario = scns.find(s => s.base_revision_id === ws.active_revision?.id) ?? null;
    setChanges(chg);
    setConditions(dna.conditions || []);
    setDependencyPaths(dna.dependency_paths || []);
    setHasHistoricalCorrespondence(Boolean(dna.has_historical_correspondence));
    setStaleDocs(dna.stale_supporting_documents || []);
    setImpact(imp);
    setAgentRuns(runs);
    setMemory(mem);
    setRegulatory(reg);
    setScenario(matchedScenario);
    projectCache.set(pid, {
      workspace: ws,
      changes: chg,
      conditions: dna.conditions || [],
      dependencyPaths: dna.dependency_paths || [],
      hasHistoricalCorrespondence: Boolean(dna.has_historical_correspondence),
      staleDocs: dna.stale_supporting_documents || [],
      impact: imp,
      agentRuns: runs,
      memory: mem,
      regulatory: reg,
      scenario: matchedScenario,
    });
    const missingProject = failures.some(f => f.includes('not found'));
    setError(
      missingProject
        ? `Project '${pid}' was not found on this serverless instance. Connect Vercel Blob (BLOB_READ_WRITE_TOKEN) in Vercel Dashboard → Storage → Blob and redeploy for persistent cloud storage.`
        : failures.join(' · '),
    );
  }

  useEffect(() => {
    refreshAll().catch(e => setError(e instanceof Error ? e.message : 'Unable to connect to Plotline API.'));
  }, []);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(''), 5500);
    return () => clearTimeout(t);
  }, [notice]);

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operation failed.');
    } finally {
      setBusy(false);
    }
  }

  async function pollJob(pid: string, jid: string) {
    if (pollingJob.current === jid) return;
    pollingJob.current = jid;
    const storageKey = `plotline.job.${pid}`;
    sessionStorage.setItem(storageKey, jid);
    try {
      for (let i=0;i<800;i++) {if(!alive.current)return;
        const result = await api<InvestigationJob>(`/api/v2/projects/${pid}/agent/jobs/${jid}`);
        setJob(result);
        if (['completed','failed','cancelled','interrupted'].includes(result.status)) {
          sessionStorage.removeItem(storageKey);
          await refreshAll(pid);
          if (result.status === 'completed') setNotice('');
          else setNotice(result.message || result.status);
          return;
        }
        await new Promise(resolve=>setTimeout(resolve,250));
      }
      throw new Error('Investigation is still running. Reload this project to reconnect.');
    } finally { pollingJob.current = null; }
  }

  useEffect(()=>{
    if (!activeProjectId) return;
    const saved = sessionStorage.getItem(`plotline.job.${activeProjectId}`);
    if (saved && !pollingJob.current) void act(()=>pollJob(activeProjectId,saved));
  },[activeProjectId]);
const [question,ask]=useState('')
const [localModel,enableModel]=useState(false)
const [cloud,setCloud]=useState('')
const [keyProvider,setKeyProvider]=useState<'deepseek'|'groq'|'gemini'>('deepseek')
const [sessionKey,setSessionKey]=useState('')
const [sessionModel,setSessionModel]=useState('deepseek-chat')
const providerModels:Record<'deepseek'|'groq'|'gemini',string[]>={
  deepseek:['deepseek-chat','deepseek-reasoner'],
  groq:['openai/gpt-oss-120b','llama-3.3-70b-versatile'],
  gemini:['gemini-2.5-flash','gemini-2.5-pro'],
}
const allCloudOptions=['deepseek','groq','gemini','nvidia']
const providers=allCloudOptions.filter(name=>['deepseek','groq','gemini'].includes(name)||workspace?.ai_provider.authorized_providers?.includes(name))
const runReview=(goal?:string)=>void act(async()=>{
 if(cloud)setCloud('')
 const created=await api<InvestigationJob>('/api/v2/projects/'+id+'/agent/jobs',jsonPost({
   ...(goal?{goal}:{}),execution_mode:(localModel||cloud)?'model_assisted_multiturn':'offline_deterministic',
   share_with:cloud||undefined,provider:cloud||(localModel?'ollama':'deterministic_fallback')
 }))
 setJob(created)
 await pollJob(id,created.id)
})
const saveSessionKey=()=>void act(async()=>{
 await api('/api/v2/ai/runtime-key',jsonPost({provider:keyProvider,api_key:sessionKey.trim(),model:sessionModel}))
 setSessionKey('')
 await refreshAll(activeProjectId)
 setNotice(`${keyProvider.toUpperCase()} (${sessionModel}) session key configured in memory only.`)
})
const clearSessionKey=(prov?:string)=>void act(async()=>{
 await api('/api/v2/ai/runtime-key'+(prov?'?provider='+prov:''),{method:'DELETE'})
 await refreshAll(activeProjectId)
 setNotice(prov?`${prov.toUpperCase()} session key cleared.`:'All cloud session keys cleared. Back to air-gapped local mode.')
})
    const modelOptions=<>
<div className="review-choice">
<label>Run this review with <select value={cloud} onChange={e=>{enableModel(false);setCloud(e.target.value)}}>
<option value="">Local checks</option>
{providers.map(name=><option key={name} value={name} disabled={!workspace?.ai_provider.credentials_available?.[name]}>{name==='deepseek'?'DeepSeek':name==='groq'?'Groq':name==='gemini'?'Gemini':'NVIDIA'}{!workspace?.ai_provider.credentials_available?.[name]?' (configure in Settings)':''}</option>)}
</select></label>
{cloud?<p>Shares your question and extracted project text with {cloud} for this review only (up to six requests).</p>:<p>Local checks only. No project data leaves this device.</p>}
</div>
{workspace?.ai_provider.authorized_providers?.includes('ollama')&&<label><input type="checkbox" disabled={!!cloud} checked={localModel} onChange={e=>enableModel(e.target.checked)}/> Use local Ollama</label>}
</>
return <div className={'view-'+tab}>
          {error && (
            <div className="pl-banner err" role="alert">
              <span style={{ flex: 1 }}>{error}</span>
              <button className="pl-btn" onClick={()=>void act(()=>refreshAll())}>Retry</button><button aria-label="Dismiss error" onClick={() => setError('')}><X size={15} /></button>
            </div>
          )}
          {notice && (
            <div className="pl-banner info pl-toast" role="status">
              <span style={{ flex: 1 }}>{notice}</span>
              <button aria-label="Dismiss notice" onClick={() => setNotice('')}><X size={15} /></button>
            </div>
          )}

{!workspace ? (error?null:<div className="pl-card" style={{display:'flex',alignItems:'center',gap:12,padding:24}}><LoaderCircle size={20} className="pl-spin" color="#0f6e53"/><span>Loading project workspace…</span></div>) : <div>
{tab==='overview' && <OverviewView workspace={workspace} onNavigate={setTab} changes={changes}/>}
{tab==='workspace' && <Sheets id={id} onRefresh={()=>void act(()=>refreshAll())}/>}
{workspace && <CopilotChat workspace={workspace} onOpenDoc={(docId, title, page = 1) => setPdfModal({ id: docId, title, page })} />}
{tab==='coordination' && <Register id={id} kind="issue"/>}
{tab==='dna' && <Register key={conditions.map(c=>c.id+':'+c.verification_state).join(',')} id={id} kind="requirement"  onSaved={()=>void act(()=>refreshAll())}/>}

{tab==='settings' && <>
<section className="pl-card">
  <div className="pl-card-head">
    <h1>Interface language</h1>
    <span className="pl-badge ok no-translate">{lang==='ar'?'العربية (دبي · RTL)':'English (EN · LTR)'}</span>
  </div>
  <p>Choose English or Arabic (UAE / Dubai) for the entire workspace. Switching to Arabic enables right-to-left (RTL) layout.</p>
  <div style={{display:'flex',gap:10,flexWrap:'wrap',marginTop:14}}>
    <button type="button" className={`pl-btn no-translate ${lang==='en'?'primary':''}`} aria-pressed={lang==='en'} onClick={()=>setLang('en')}>
      English (EN)
    </button>
    <button type="button" className={`pl-btn no-translate ${lang==='ar'?'primary':''}`} aria-pressed={lang==='ar'} onClick={()=>setLang('ar')}>
      العربية (الإمارات / دبي)
    </button>
  </div>
</section>
<section className="pl-card">
  <div className="pl-card-head">
    <h2>Analysis settings</h2>
    <span className={`pl-badge ${['deepseek','groq','gemini'].some(p=>workspace.ai_provider.credentials_available?.[p]) ? 'ok' : 'neutral'}`}>
      {['deepseek','groq','gemini'].some(p=>workspace.ai_provider.credentials_available?.[p])
        ? 'Configured: ' + ['deepseek','groq','gemini'].filter(p=>workspace.ai_provider.credentials_available?.[p]).map(p=>p==='deepseek'?'DeepSeek':p==='groq'?'Groq':'Gemini').join(', ')
        : 'Local checks only'}
    </span>
  </div>
  <p>Geometry comparisons, utility overlap checks, and resolution rules run locally by default. Optional cloud models (DeepSeek, Groq, Gemini) are selected per review in Ask Plotline.</p>
  <div style={{marginTop:18,padding:16,background:'var(--surface-alt)',border:'1px solid var(--border)',borderRadius:8}}>
    <h3 style={{marginTop:0}}>Model provider keys (session only)</h3>
    <p className="pl-muted" style={{fontSize:14}}>Held in memory only — never written to disk. Cleared when the server stops or when you click Clear.</p>
    <div style={{display:'flex',gap:10,flexWrap:'wrap',alignItems:'end'}}>
      <label style={{flex:'0 1 170px',margin:0}}>Provider
        <select className="pl-select" value={keyProvider} onChange={e=>{const p=e.target.value as 'deepseek'|'groq'|'gemini';setKeyProvider(p);setSessionModel(providerModels[p][0])}}>
          <option value="deepseek">DeepSeek</option>
          <option value="groq">Groq</option>
          <option value="gemini">Gemini</option>
        </select>
      </label>
      <label style={{flex:'1 1 240px',margin:0}}>API key
        <input type="password" className="pl-input" placeholder={keyProvider==='gemini'?'AIza...':keyProvider==='groq'?'gsk_...':'sk-...'} value={sessionKey} onChange={e=>setSessionKey(e.target.value)}/>
      </label>
      <label style={{flex:'0 1 220px',margin:0}}>Model
        <select className="pl-select" value={sessionModel} onChange={e=>setSessionModel(e.target.value)}>
          {providerModels[keyProvider].map(m=><option key={m} value={m}>{m}</option>)}
        </select>
      </label>
      <button className="pl-btn primary" disabled={busy||!sessionKey.trim()} onClick={saveSessionKey}>Save key</button>
      {workspace.ai_provider.credentials_available?.[keyProvider] && <button className="pl-btn" disabled={busy} onClick={()=>clearSessionKey(keyProvider)}>Clear {keyProvider==='deepseek'?'DeepSeek':keyProvider==='groq'?'Groq':'Gemini'}</button>}
    </div>
    <div style={{display:'flex',gap:8,flexWrap:'wrap',marginTop:12}}>
      {(['deepseek','groq','gemini'] as const).map(p=>(
        <span key={p} className={`pl-badge ${workspace.ai_provider.credentials_available?.[p]?'ok':'neutral'}`}>
          {p==='deepseek'?'DeepSeek':p==='groq'?'Groq':'Gemini'}: {workspace.ai_provider.credentials_available?.[p]?'Ready':'Not set'}
        </span>
      ))}
    </div>
  </div>
</section>
</>}
              {tab === 'workspace' && (
                <DesignWorkspaceView
                  key={workspace.project.id}
                  workspace={workspace}
                  changes={changes}
                  agentRuns={agentRuns}
                  job={job?.project_id === activeProjectId ? job : null}
                  onCancelJob={() => { if (job) void api(`/api/v2/projects/${job.project_id}/agent/jobs/${job.id}/cancel`,{method:'POST'}).catch(e=>setError(String(e))); }}
                  busy={busy}
                  onRefresh={()=>void act(()=>refreshAll())}
                  onActivateRevision={revId => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/activate`, jsonPost({ revision_id: revId, run_agent: true }));
                    await refreshAll(activeProjectId);
                    setNotice(`Activated ${revId} and reassessed requirements.`);
                  })}
                  modelOptions={modelOptions} onRunAgent={runReview}
                  onResumeAgent={runId => void act(async () => {
                    const run = await api<AgentRun>(`/api/v2/projects/${activeProjectId}/agent/runs/${runId}/resume`, jsonPost({}));
                    await refreshAll(activeProjectId);
                    setNotice(`Resumed investigation ${run.id} from ${runId} (stop: ${(run as any).stopping_reason}).`);
                  })}
                  onOpenDoc={(id, title,page=1) => setPdfModal({ id, title, page })}
                  onUploadRevision={payload => void act(async () => {
                    const out = await api<any>(`/api/v2/projects/${activeProjectId}/upload-revision`, jsonPost(payload));
                    await refreshAll(activeProjectId);
                    setNotice(
                      out.is_draft
                        ? `Saved isolated draft ${out.revision_id} (${out.lifecycle_state}); active revision unchanged.`
                        : `Uploaded revision ${out.revision_id}${out.is_baseline ? ' (established as baseline)' : ''}.`,
                    );
                  })}
                  onPromoteDraft={(revId, forceReconcile = false, extra = {}) => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/${revId}/promote`, jsonPost({ confirmed: true, force_reconcile: forceReconcile, ...extra }));
                    await refreshAll(activeProjectId);
                    setNotice(forceReconcile ? `Reconciled and promoted draft ${revId} to active revision.` : `Promoted draft ${revId} to active revision.`);
                  })}
                  onDiscardDraft={revId => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/${revId}`, { method: 'DELETE' });
                    await refreshAll(activeProjectId);
                    setNotice(`Archived draft ${revId}.`);
                  })}
                />
              )}
              {tab === 'workspace' && <ImageAndCloudTools projectId={id} />}

              {tab === 'dna' && (
                <ApprovalDnaView
                  conditions={conditions}
                  dependencyPaths={dependencyPaths}
                  hasHistoricalCorrespondence={hasHistoricalCorrespondence}
                  findings={workspace.findings}
                  staleDocs={staleDocs}
                  busy={busy}
                  onOpenDoc={(id, title, page = 1) => setPdfModal({ id, title, page })}
                  onUpdateCondition={(cid, patch) => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/conditions/${cid}`, jsonPost(patch, 'PATCH'));
                    await refreshAll(activeProjectId);
                    setNotice(`Updated condition ${cid}.`);
                  })}
                />
              )}

              {tab === 'impact' && <CommunityImpactView impact={impact} workspace={workspace} />}

              {tab === 'alternatives' && (
                <DesignAlternativesView
                  key={workspace.project.id}
                  workspace={workspace}
                  impact={impact}
                  scenario={scenario}
                  busy={busy}
                  onSimulate={(centerX, width) => void act(async () => {
                    const res = await api<ScenarioResult>(
                      `/api/v2/projects/${activeProjectId}/scenarios/simulate`,
                      jsonPost({ requested_center_x_m: centerX, requested_width_m: width, max_candidates: 3 }),
                    );
                    setScenario(res);
                    setNotice(`Generated ${res.alternatives.length} feasible candidate(s) (baseline unchanged).`);
                  })}
                  onNlSimulate={text => void act(async () => {
                    const res = await api<ScenarioResult>(
                      `/api/v2/projects/${activeProjectId}/scenarios/nl`,
                      jsonPost({ request_text: text }),
                    );
                    setScenario(res);
                    setNotice(`Evaluated NL request: ${res.feasible_count} feasible position(s) found.`);
                  })}
                  onApplyScenario={(sid, aid) => void act(async () => {
                    const out = await api<any>(`/api/v2/projects/${activeProjectId}/scenarios/${sid}/apply`, jsonPost({ alternative_id: aid, save_as_draft:true }));
                    await refreshAll(activeProjectId);
                    setTab("workspace");
                  })}
                />
              )}

              {tab === 'coordination' && (workspace.tasks.length>0 || workspace.findings.length>0) && (
                <CoordinationCentreView
                  workspace={workspace}
                  busy={busy}
                  onSubmitResponse={(fid, preset, disc, text) => void act(async () => {
                    const res = await api<any>(
                      `/api/v2/projects/${activeProjectId}/responses`,
                      jsonPost({
                        title: "Review response",
                        issuing_discipline: disc,
                        response_text: text,
                        target_finding_id: fid,

                      }),
                    );
                    await refreshAll(activeProjectId);
                    setNotice(`Response classified as ${res.classification} → ${res.recommended_state}.`);
                  })}
                  onConfirmFinding={(fid, status, note, confirmed, resolutionType = 'evidence_backed', overrideReason) => void act(async () => {
                    await api(
                      `/api/v2/projects/${activeProjectId}/findings/${fid}/confirm`,
                      jsonPost({ status, resolution_type: resolutionType, engineer_note: note, confirmed, override_reason: overrideReason }, 'PATCH'),
                    );
                    await refreshAll(activeProjectId);
                    setNotice(`Finding updated to ${status} (${resolutionType}).`);
                  })}
                  onOpenDoc={(id, title, page = 1) => setPdfModal({ id, title, page })}
                />
              )}

              {tab==='memory'&&<Activity workspace={workspace} open={(docId,title,page)=>setPdfModal({id:docId,title,page})}/>}
              {tab === 'memory' && <ProjectMemoryView projectId={activeProjectId} memory={memory} regulatory={regulatory} />}
              {tab === 'report' && <ReviewReport workspace={workspace} changes={changes} impact={impact} agentRuns={agentRuns} scenario={scenario} registers={<Downloads id={id} data={{workspace,changes,impact,scenario}}/>}/>}
            </div>
}
      {pdfModal && (
        <PdfEvidenceModal
          docId={pdfModal.id}
          title={pdfModal.title}
          page={pdfModal.page}
          onClose={() => setPdfModal(null)}
        />
      )}
</div>}