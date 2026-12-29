import { useState } from 'react';
import { Network, BookOpen, ExternalLink } from 'lucide-react';
import { api } from '../api';

interface Props {
  projectId: string;
  memory: { node_count: number; edge_count: number; nodes: any[]; edges: any[]; decisions: any[] } | null;
  regulatory: { references: any[]; note: string } | null;
}

export function ProjectMemoryView({ projectId, memory, regulatory }: Props) {
  const [queryResult, setQueryResult] = useState<any>(null);

  const runQuery = async (queryType: string, targetId = 'EL-DRIVEWAY') => {
    try { const res = await api(`/api/v2/projects/${projectId}/memory/query?query_type=${queryType}&target_id=${targetId}`);
    setQueryResult(res); }catch(e){setQueryResult({error:String(e)})}
  };

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Linked evidence</h1>
          <p>Historical decisions are preserved across all revisions; undocumented rationales are reported honestly.</p>
        </div>
        {memory && (
          <div style={{ display: 'flex', gap: 10 }}>
            <div className="pl-kpi"><div className="pl-kpi-label">Nodes</div><div className="pl-kpi-val">{memory.node_count}</div></div>
            <div className="pl-kpi"><div className="pl-kpi-label">Edges</div><div className="pl-kpi-val">{memory.edge_count}</div></div>
          </div>
        )}
      </div>

      {/* Interactive Graph Queries */}
      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-card-head">
          <h2><Network size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />Graph Provenance Queries</h2>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
          <button className="pl-btn sm" onClick={() => runQuery('documents_referencing', 'EL-DRIVEWAY')}>Documents referencing driveway</button>
          <button className="pl-btn sm" onClick={() => runQuery('decisions_depending_on', 'EL-DRIVEWAY')}>Decisions depending on driveway</button>
          <button className="pl-btn sm" onClick={() => runQuery('superseded_documents')}>Superseded documents</button>


        </div>
        {queryResult && (
          <pre style={{ background: '#0e1c24', color: '#cfe8e1', padding: 12, borderRadius: 6, fontSize: 14, overflow: 'auto', maxHeight: 240, margin: 0 }}>
            {JSON.stringify(queryResult, null, 2)}
          </pre>
        )}
      </div>

      {/* Historical Decisions */}
      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-card-head"><h2>Historical Engineering Decisions ({memory?.decisions?.length || 0})</h2></div>
        <div className="pl-table-wrap">
          <table className="pl-table">
            <thead><tr><th>Decision</th><th>Discipline</th><th>Summary</th><th>Documented Rationale</th></tr></thead>
            <tbody>
              {memory?.decisions?.map(d => (
                <tr key={d.id}>
                  <td><span className="pl-mono" style={{ fontWeight: 700 }}>{d.id}</span></td>
                  <td>{d.discipline}</td>
                  <td>{d.summary}</td>
                  <td>{d.rationale ? d.rationale : <span className="pl-badge warn">Undocumented in available records</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Curated Dubai Regulatory Reference Registry */}
      <div className="pl-card">
        <div className="pl-card-head">
          <h2><BookOpen size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />Dubai Regulatory Reference Registry</h2>
          <span className="pl-badge neutral">Metadata only · Offline</span>
        </div>
        <div className="pl-table-wrap">
          <table className="pl-table">
            <thead><tr><th>Issuing Org</th><th>Title</th><th>Scope</th><th>Link</th></tr></thead>
            <tbody>
              {regulatory?.references?.map(r => (
                <tr key={r.id}>
                  <td><strong>{r.issuing_org}</strong></td>
                  <td>{r.title}<div className="pl-muted" style={{ fontSize: 14 }}>{r.relevant_section}</div></td>
                  <td style={{ fontSize: 14 }}>{r.scope_of_applicability}</td>
                  <td><a href={r.official_url} target="_blank" rel="noreferrer" className="pl-btn sm">Portal <ExternalLink size={11} /></a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {regulatory?.note && <p className="pl-muted" style={{ fontSize: 14, marginTop: 10 }}>{regulatory.note}</p>}
      </div>
    </div>
  );
}
