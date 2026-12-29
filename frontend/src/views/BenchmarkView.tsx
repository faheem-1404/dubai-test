import { Play, CheckCircle2, XCircle, LoaderCircle } from 'lucide-react';

interface Props {
  benchmark: any;
  busy: boolean;
  onRunBenchmark: () => void;
}

export function BenchmarkView({ benchmark, busy, onRunBenchmark }: Props) {
  const agentMetrics = benchmark?.systems?.enhanced_plotline_agent;
  const failedCount = benchmark ? Math.max(0, (benchmark.total_cases || 0) - (benchmark.overall_passed || 0)) : 0;

  return (
    <div>
      <div className="pl-page-header">
        <div>

          <h1>Measured Benchmark Results</h1>
          <p>Ground-truth labels in <code className="pl-mono">backend/plotbench_data.py</code> are strictly isolated from inference modules. External LLM metrics are left null when unconfigured.</p>
        </div>
        <button className="pl-btn primary" disabled={busy} onClick={onRunBenchmark}>
          {busy ? <LoaderCircle size={14} className="pl-spin" /> : <Play size={14} />}
          Run PlotBench Now
        </button>
      </div>

      {agentMetrics ? (
        <>
          {failedCount > 0 && (
            <div className="pl-banner err" role="alert" style={{ marginBottom: 14 }}>
              <span>
                Benchmark reported <strong>{failedCount} failed case(s)</strong> out of {benchmark.total_cases}
                {benchmark.failures?.length ? `: ${benchmark.failures.map((f: any) => f.case_id).join(', ')}` : '.'}
              </span>
            </div>
          )}
          <div className="pl-grid pl-grid-4" style={{ marginBottom: 16 }}>
            <div className="pl-kpi">
              <div className="pl-kpi-label">Overall Passed (v{benchmark.benchmark_version || '8.0'})</div>
              <div className="pl-kpi-val" style={{ color: failedCount === 0 ? 'var(--green)' : 'var(--red)' }}>{benchmark.overall_passed}/{benchmark.total_cases}</div>
              <div className="pl-kpi-sub">{failedCount === 0 ? `${benchmark.held_out_cases} held-out cases` : `${failedCount} failed · ${benchmark.held_out_cases} held-out`}</div>
            </div>
            <div className="pl-kpi">
              <div className="pl-kpi-label">Precision / Recall</div>
              <div className="pl-kpi-val">
                {agentMetrics.detection_precision !== null && agentMetrics.detection_precision !== undefined ? `${(agentMetrics.detection_precision * 100).toFixed(0)}%` : 'N/A'} /{' '}
                {agentMetrics.detection_recall !== null && agentMetrics.detection_recall !== undefined ? `${(agentMetrics.detection_recall * 100).toFixed(0)}%` : 'N/A'}
              </div>
              <div className="pl-kpi-sub">
                {benchmark.detection_confusion_matrix
                  ? `TP=${benchmark.detection_confusion_matrix.tp} FP=${benchmark.detection_confusion_matrix.fp} FN=${benchmark.detection_confusion_matrix.fn} TN=${benchmark.detection_confusion_matrix.tn}`
                  : 'Undeclared change detection'}
              </div>
            </div>
            <div className="pl-kpi">
              <div className="pl-kpi-label">False Closure Rate</div>
              <div className="pl-kpi-val" style={{ color: agentMetrics.false_closure_rate === 0 ? 'var(--green)' : 'var(--red)' }}>
                {(agentMetrics.false_closure_rate * 100).toFixed(1)}%
              </div>
              <div className="pl-kpi-sub">Lower is safer (target: 0%)</div>
            </div>
            <div className="pl-kpi">
              <div className="pl-kpi-label">Avg Latency</div>
              <div className="pl-kpi-val">{agentMetrics.avg_processing_latency_ms} ms</div>
              <div className="pl-kpi-sub">Mode: {agentMetrics.inference_mode}</div>
            </div>
          </div>

          <div className="pl-grid pl-grid-2" style={{ marginBottom: 16 }}>
            <div className="pl-card">
              <div className="pl-card-head"><h3>All Measured Metrics</h3><span className="pl-mono pl-badge neutral">{benchmark.run_id}</span></div>
              <table className="pl-table">
                <tbody>
                  {Object.entries(agentMetrics).map(([k, v]) => (
                    <tr key={k}><td className="pl-mono">{k}</td><td className="pl-mono" style={{ fontWeight: 700 }}>{String(v)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pl-card">
              <div className="pl-card-head"><h3>Category Breakdown</h3></div>
              <table className="pl-table">
                <thead><tr><th>Category</th><th>Passed</th></tr></thead>
                <tbody>
                  {Object.entries(benchmark.category_breakdown || {}).map(([cat, st]: [string, any]) => (
                    <tr key={cat}><td>{cat.replace(/_/g, ' ')}</td><td className="pl-mono" style={{ fontWeight: 700 }}>{st.passed}/{st.total}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="pl-card">
            <div className="pl-card-head"><h3>Per-Case Evaluation Log ({benchmark.per_case_logs?.length || 0})</h3></div>
            <div className="pl-table-wrap" style={{ maxHeight: 360, overflow: 'auto' }}>
              <table className="pl-table">
                <thead><tr><th>Case ID</th><th>Category</th><th>Held-out</th><th>Title</th><th>Result</th><th>Latency</th></tr></thead>
                <tbody>
                  {(benchmark.per_case_logs || []).map((l: any) => (
                    <tr key={l.case_id}>
                      <td className="pl-mono">{l.case_id}</td>
                      <td>{l.category}</td>
                      <td>{l.held_out ? <span className="pl-badge purple">held-out</span> : 'std'}</td>
                      <td>{l.title}</td>
                      <td>{l.passed ? <span className="pl-badge ok"><CheckCircle2 size={11} /> PASS</span> : <span className="pl-badge err"><XCircle size={11} /> FAIL</span>}</td>
                      <td className="pl-mono">{l.latency_ms} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : (
        <div className="pl-card"><p className="pl-muted">No PlotBench run recorded yet. Click “Run PlotBench Now” to execute the PlotBench V5 evaluation suite.</p></div>
      )}
    </div>
  );
}
