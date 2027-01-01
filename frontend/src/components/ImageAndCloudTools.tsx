import { useEffect, useState } from 'react';
import { ScanSearch, Download, AlertTriangle, CheckCircle2, Cloud, RefreshCw, ArrowUp } from 'lucide-react';
import { api, jsonPost } from '../api';
import { useLang } from '../i18n';

interface SheetRow {
  id: string;
  updated_at?: string;
  payload: {
    title?: string;
    image?: string;
    reference?: string;
    registration?: string;
  };
}

const BASELINE_TITLE_RE = /\b(original|baseline|orig|base|existing|old|r0?0|r0?1|rev[\s_-]?0?0|rev[\s_-]?0?1)\b/i;
const REVISED_TITLE_RE = /\b(revised|revision|option(?:[\s_-]?[a-z0-9]+)?|proposed|modified|updated|new|r0?[2-9]|r[1-9]\d|rev[\s_-]?0?[2-9])\b/i;
const ALIGNMENT_ERR_RE = /reliable match|register sheets|landmarks|align/i;

function pickDefaultSheetPair(rows: SheetRow[]): [string, string] {
  if (rows.length < 2) return ['', ''];
  // API returns updated_at DESC; build oldest-first list for deterministic fallback.
  const oldestFirst = [...rows].sort((a, b) => {
    if (a.updated_at && b.updated_at && a.updated_at !== b.updated_at) {
      return a.updated_at.localeCompare(b.updated_at);
    }
    return rows.indexOf(b) - rows.indexOf(a);
  });
  const newestFirst = [...oldestFirst].reverse();

  const baselineCandidates = oldestFirst.filter(r => BASELINE_TITLE_RE.test(r.payload.title || ''));
  const revisedCandidates = newestFirst.filter(r => REVISED_TITLE_RE.test(r.payload.title || ''));

  const base =
    baselineCandidates[0] ||
    oldestFirst.find(r => !REVISED_TITLE_RE.test(r.payload.title || '')) ||
    oldestFirst[0];

  const curr =
    revisedCandidates.find(r => r.id !== base.id) ||
    newestFirst.find(r => r.id !== base.id) ||
    oldestFirst.find(r => r.id !== base.id) ||
    base;

  return [base.id, curr.id];
}

interface ImageAnalysis {
  filename: string;
  width: number;
  height: number;
  orientation: string;
  plot_numbers: string[];
  drawing_numbers: string[];
  revision_detected: string | null;
  missing_revision_label: boolean;
  inferred_role: string;
  dubai_clouds: {
    red_cloud_detected: boolean;
    red_pixel_count: number;
    yellow_cloud_detected: boolean;
    yellow_pixel_count: number;
    standard_ref: string;
  };
  vision_extracted: Record<string, any> | null;
  vision_status: string;
  vision_note: string;
  guidance: string[];
}

interface RedCloudResult {
  image: string;
  method: string;
  landmarks: number;
  error: number;
  coverage: number;
  total_changes: number;
  clouded_regions: Array<{ tag: string; kind: string; pixels: number; box: number[] }>;
  standard: string;
}

export function ImageAndCloudTools({ projectId }: { projectId: string }) {
  const { isAr } = useLang();
  const [file, setFile] = useState<File | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysis, setAnalysis] = useState<ImageAnalysis | null>(null);
  const [analysisErr, setAnalysisErr] = useState('');

  const [sheets, setSheets] = useState<SheetRow[]>([]);
  const [baseId, setBaseId] = useState('');
  const [currId, setCurrId] = useState('');
  const [clouding, setClouding] = useState(false);
  const [cloudResult, setCloudResult] = useState<RedCloudResult | null>(null);
  const [cloudErr, setCloudErr] = useState('');

  const loadSheets = (resetSelection = false) => {
    api<SheetRow[]>(`/api/v2/projects/${projectId}/records?kind=drawing`)
      .then(rows => {
        setSheets(rows);
        if (rows.length >= 2) {
          const [defBase, defCurr] = pickDefaultSheetPair(rows);
          const validIds = new Set(rows.map(r => r.id));
          setBaseId(prev => (!resetSelection && prev && validIds.has(prev) ? prev : defBase));
          setCurrId(prev => (!resetSelection && prev && validIds.has(prev) ? prev : defCurr));
        } else {
          setBaseId('');
          setCurrId('');
        }
      })
      .catch(() => setSheets([]));
  };

  useEffect(() => {
    setCloudResult(null);
    setCloudErr('');
    loadSheets(true);
  }, [projectId]);

  const currSheet = sheets.find(s => s.id === currId);
  const hasSavedRegistration = Boolean(
    baseId && currSheet?.payload.reference === baseId && currSheet?.payload.registration,
  );
  const isAlignmentErr = Boolean(cloudErr && ALIGNMENT_ERR_RE.test(cloudErr));

  function scrollToDrawingViewer() {
    const viewer = document.querySelector<HTMLDetailsElement>('details.sheet');
    if (viewer) {
      viewer.open = true;
      viewer.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  async function runImageAnalyze() {
    if (!file) return;
    setAnalyzing(true);
    setAnalysisErr('');
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('provider', 'auto');
      const res = await api<ImageAnalysis>(`/api/v2/projects/${projectId}/analyze-image`, {
        method: 'POST',
        body: form,
      });
      setAnalysis(res);
    } catch (e) {
      setAnalysisErr(e instanceof Error ? e.message : 'Analysis failed.');
    } finally {
      setAnalyzing(false);
    }
  }

  async function runRedCloudExport() {
    if (!baseId || !currId) return;
    setClouding(true);
    setCloudErr('');
    try {
      const res = await api<RedCloudResult>(
        `/api/v2/projects/${projectId}/red-cloud-export`,
        jsonPost({ baseline: baseId, current: currId, max_clouds: 12 }),
      );
      setCloudResult(res);
    } catch (e) {
      setCloudErr(e instanceof Error ? e.message : 'Red-cloud export failed.');
    } finally {
      setClouding(false);
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 16, marginBottom: 18 }}>
      {/* Card 1: PNG / JPEG Title-Block & Dubai Cloud Analyzer */}
      <section className="pl-card no-translate" dir={isAr ? 'rtl' : 'ltr'}>
        <div className="pl-card-head">
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <ScanSearch size={18} color="#0f6e53" />
            {isAr ? 'محلل مخططات PNG / JPEG والجدول التعريفي' : 'PNG / JPEG Drawing & Title-Block Analyzer'}
          </h3>
          <span className="pl-badge neutral">{isAr ? 'محلي + Gemini Vision' : 'Local + Optional Vision'}</span>
        </div>
        <p className="pl-muted" style={{ fontSize: 14, marginBottom: 12 }}>
          {isAr
            ? 'افحص أي صورة PNG أو JPEG (مثل مخطط Setting-out-2814016) لقراءة رقم القسيمة، كشف غياب رمز R01/R02، والتحقق من سحب التعديل الحمراء والصفراء حسب معيار دبي ZA-DC-T-120.'
            : 'Inspect any PNG, JPEG, or PDF drawing (even without R01/R02 labels) to detect Plot No, revision tags, and Dubai ZA-DC-T-120 red/yellow revision clouds. Add a Gemini key in Settings for full title-block Vision extraction.'}
        </p>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <input
            type="file"
            accept=".png,.jpg,.jpeg,.pdf"
            onChange={e => setFile(e.target.files?.[0] || null)}
            style={{ flex: '1 1 200px', fontSize: 14 }}
          />
          <button type="button" className="pl-btn primary" disabled={!file || analyzing} onClick={() => void runImageAnalyze()}>
            {analyzing ? (isAr ? 'جاري الفحص…' : 'Analyzing…') : (isAr ? 'فحص المخطط' : 'Analyze image')}
          </button>
        </div>

        {analysisErr && <p role="alert" style={{ marginTop: 10 }}>{analysisErr}</p>}

        {analysis && (
          <div style={{ marginTop: 14, padding: 12, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 13.5 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
              <span className="pl-badge neutral">{analysis.width}×{analysis.height} px</span>
              {analysis.plot_numbers.length > 0 && <span className="pl-badge ok">Plot {analysis.plot_numbers[0]}</span>}
              {analysis.revision_detected ? (
                <span className="pl-badge ok">Rev: {analysis.revision_detected}</span>
              ) : (
                <span className="pl-badge warn">
                  <AlertTriangle size={12} /> {isAr ? 'لا يوجد رمز R01/R02' : 'No R01/R02 label'}
                </span>
              )}
              <span className={`pl-badge ${analysis.dubai_clouds.red_cloud_detected ? 'ok' : 'warn'}`}>
                {analysis.dubai_clouds.red_cloud_detected
                  ? (isAr ? 'سحابة حمراء مرصودة' : 'Red cloud detected')
                  : (isAr ? 'لا توجد سحابة حمراء' : 'No red cloud')}
              </span>
              <span className={`pl-badge ${analysis.dubai_clouds.yellow_cloud_detected ? 'ok' : 'neutral'}`}>
                {analysis.dubai_clouds.yellow_cloud_detected
                  ? (isAr ? 'سحابة صفراء مرصودة' : 'Yellow cloud detected')
                  : (isAr ? 'لا توجد سحابة صفراء' : 'No yellow cloud')}
              </span>
            </div>

            {analysis.vision_extracted && (
              <div style={{ margin: '8px 0', padding: 10, background: '#ffffff', border: '1px solid var(--border)', borderRadius: 6 }}>
                <strong>{isAr ? 'البيانات المستخرجة عبر Gemini Vision (مسودة تتطلب تأكيد المهندس):' : 'Gemini Vision Extraction (Draft — Engineer Confirmation Required):'}</strong>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 6, marginTop: 6 }}>
                  {Object.entries(analysis.vision_extracted).map(([k, v]) =>
                    v ? (
                      <div key={k}>
                        <span className="pl-muted">{k.replace(/_/g, ' ')}: </span>
                        <strong>{Array.isArray(v) ? v.join(', ') : String(v)}</strong>
                      </div>
                    ) : null,
                  )}
                </div>
              </div>
            )}

            <ul style={{ margin: '6px 0 0', paddingInlineStart: 18, color: 'var(--ink-muted)' }}>
              {analysis.guidance.map((g, i) => (
                <li key={i} style={{ marginBottom: 4 }}>{g}</li>
              ))}
            </ul>
            <div className="pl-muted" style={{ fontSize: 12, marginTop: 6 }}>{analysis.vision_note}</div>
          </div>
        )}
      </section>

      {/* Card 2: Dubai ZA-DC-T-120 Red-Cloud Diff Exporter */}
      <section className="pl-card no-translate" dir={isAr ? 'rtl' : 'ltr'}>
        <div className="pl-card-head">
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <Cloud size={18} color="#c23333" />
            {isAr ? 'مُصدّر السحب الحمراء لمعيار دبي (ZA-DC-T-120)' : 'Dubai Red-Cloud Diff Exporter (ZA-DC-T-120)'}
          </h3>
          <span className="pl-badge neutral">{sheets.length} {isAr ? 'لوحات محفوظة' : 'saved sheets'}</span>
        </div>
        <p className="pl-muted" style={{ fontSize: 14, marginBottom: 12 }}>
          {isAr
            ? 'ينشئ تلقائياً سحب تعديل حمراء مرقّمة (C1, C2…) حول كل تغيير بصري بين أي لوحتين محفوظتين (مثل Ottawa Original و Revised) وفق متطلب دبي ZA-DC-T-120.'
            : 'Automatically draws Dubai ZA-DC-T-120 scalloped RED revision clouds (C1, C2…) around every detected visual change between two saved PNG/JPEG/PDF sheets.'}
        </p>

        {sheets.length < 2 ? (
          <div className="pl-banner info" style={{ marginBottom: 0 }}>
            <span>
              {isAr
                ? 'احفظ لوحتين في عارض المخططات أعلاه أولاً (مثل المخطط الأصلي والمعدّل) ثم انقر على تحديث.'
                : 'Save at least two sheets in the Drawing viewer above (e.g. Original + Revised), then click Refresh.'}
            </span>
            <button type="button" className="pl-btn sm" onClick={() => loadSheets()} style={{ marginInlineStart: 'auto', whiteSpace: 'nowrap', flexShrink: 0 }}>
              {isAr ? 'تحديث' : 'Refresh'}
            </button>
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'end' }}>
              <label style={{ flex: '1 1 150px', margin: 0 }}>
                {isAr ? 'المخطط المرجعي' : 'Baseline sheet'}
                <select
                  className="pl-select"
                  value={baseId}
                  onChange={e => {
                    setBaseId(e.target.value);
                    setCloudErr('');
                    setCloudResult(null);
                  }}
                >
                  {sheets.map(s => <option key={s.id} value={s.id}>{s.payload.title || s.id}</option>)}
                </select>
              </label>
              <label style={{ flex: '1 1 150px', margin: 0 }}>
                {isAr ? 'المخطط المعدّل' : 'Revised sheet'}
                <select
                  className="pl-select"
                  value={currId}
                  onChange={e => {
                    setCurrId(e.target.value);
                    setCloudErr('');
                    setCloudResult(null);
                  }}
                >
                  {sheets.map(s => <option key={s.id} value={s.id}>{s.payload.title || s.id}</option>)}
                </select>
              </label>
              <button type="button" className="pl-btn sm" title={isAr ? 'تحديث اللوحات والمطابقة المحفوظة' : 'Refresh sheets & saved registrations'} onClick={() => loadSheets()}>
                <RefreshCw size={14} />
              </button>
              <button type="button" className="pl-btn primary" disabled={clouding || !baseId || !currId} onClick={() => void runRedCloudExport()}>
                {clouding ? (isAr ? 'جاري التوليد…' : 'Generating…') : (isAr ? 'توليد السحب الحمراء' : 'Generate Red-Cloud Diff')}
              </button>
            </div>

            {hasSavedRegistration && (
              <div style={{ marginTop: 8 }}>
                <span className="pl-badge ok">
                  <CheckCircle2 size={12} />
                  {isAr
                    ? 'تم رصد مطابقة يدوية محفوظة — سيستخدمها مُصدّر السحب الحمراء تلقائياً'
                    : 'Saved manual registration detected — Red-Cloud Diff will use it automatically'}
                </span>
              </div>
            )}

            {cloudErr && (
              <div
                className={`pl-banner ${isAlignmentErr ? 'warn' : 'err'}`}
                role="alert"
                style={{ marginTop: 10, marginBottom: 0, display: 'block' }}
              >
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                  <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600 }}>
                      {isAlignmentErr
                        ? (isAr
                            ? 'تعذّرت المطابقة التلقائية بين اللوحتين المحددتين.'
                            : 'Auto-alignment could not match these two sheets.')
                        : cloudErr}
                    </div>
                    {isAlignmentErr && (
                      <>
                        <div style={{ fontSize: 13, marginTop: 4, opacity: 0.9 }}>{cloudErr}</div>
                        <ol style={{ margin: '8px 0 0', paddingInlineStart: 18, fontSize: 13.5, lineHeight: 1.5 }}>
                          <li>
                            {isAr
                              ? 'تأكد من أن اللوحتين هما نسختان لنفس المخطط (المرجعي = الأصلي/الأقدم، والمعدّل = النسخة الأحدث).'
                              : 'Confirm both sheets are revisions of the same drawing (Baseline = Original/older, Revised = newer revision).'}
                          </li>
                          <li>
                            {isAr
                              ? 'افتح «عارض المخططات» أعلاه ← وسّع «Register sheets» ← حدّد 3 معالم مشتركة (مثل زوايا القسيمة أو المحاور) على اللوحتين ثم احفظ المطابقة.'
                              : 'Open Drawing viewer above → expand Register sheets → pick 3 shared landmarks on both sheets and save the alignment.'}
                          </li>
                          <li>
                            {isAr
                              ? 'عُد إلى هنا واضغط «تحديث» ثم «توليد السحب الحمراء» — يستخدم مُصدّر السحب الحمراء تلقائياً أي مطابقة يدوية محفوظة!'
                              : 'Return here and click Generate Red-Cloud Diff — Red-Cloud Diff automatically uses any saved manual registration!'}
                          </li>
                        </ol>
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
                          <button type="button" className="pl-btn sm" onClick={scrollToDrawingViewer}>
                            <ArrowUp size={13} /> {isAr ? 'الانتقال إلى Register sheets أعلاه' : 'Go to Register sheets above'}
                          </button>
                          <button type="button" className="pl-btn sm" onClick={() => loadSheets()}>
                            <RefreshCw size={13} /> {isAr ? 'تحديث اللوحات' : 'Refresh sheets'}
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                </div>
              </div>
            )}

            {cloudResult && (
              <div style={{ marginTop: 14 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
                  <span className="pl-badge ok">
                    <CheckCircle2 size={13} />
                    {isAr
                      ? `تم تطويق ${cloudResult.clouded_regions.length} من ${cloudResult.total_changes} منطقة تغيير (دقة ${cloudResult.error} px)`
                      : `Clouded ${cloudResult.clouded_regions.length} of ${cloudResult.total_changes} changed regions (${cloudResult.error} px error)`}
                  </span>
                  <a
                    className="pl-btn sm"
                    href={cloudResult.image}
                    download={`dubai-red-cloud-diff-${projectId}.png`}
                  >
                    <Download size={14} /> {isAr ? 'تحميل PNG' : 'Download PNG'}
                  </a>
                </div>
                <img
                  src={cloudResult.image}
                  alt="Dubai ZA-DC-T-120 Red-Cloud Diff"
                  style={{ width: '100%', maxHeight: 360, objectFit: 'contain', border: '1px solid var(--border)', borderRadius: 8, background: '#fafbfd' }}
                />
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
