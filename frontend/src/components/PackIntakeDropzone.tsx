import { useState } from 'react';
import { FolderUp, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { api } from '../api';
import { useLang } from '../i18n';

interface PackItem {
  filename: string;
  category: string;
  status: string;
  whom_to_ask: string;
  evidence: string;
  stale_count: number;
}

interface PackResult {
  active_revision: string;
  total_files: number;
  drawings_count: number;
  stale_documents: number;
  missing_revision_labels: number;
  ready_for_submission: boolean;
  items: PackItem[];
  disclaimer: string;
}

export function PackIntakeDropzone({ projectId }: { projectId: string }) {
  const { isAr } = useLang();
  const [files, setFiles] = useState<File[]>([]);
  const [scanning, setScanning] = useState(false);
  const [result, setResult] = useState<PackResult | null>(null);
  const [err, setErr] = useState('');

  async function runScan() {
    if (!files.length) return;
    setScanning(true);
    setErr('');
    try {
      const form = new FormData();
      files.forEach(f => form.append('files', f));
      const res = await api<PackResult>(`/api/v2/projects/${projectId}/pack-intake`, {
        method: 'POST',
        body: form,
      });
      setResult(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Pack scan failed.');
    } finally {
      setScanning(false);
    }
  }

  return (
    <section className="pl-card no-translate" dir={isAr ? 'rtl' : 'ltr'} style={{ marginBottom: 18 }}>
      <div className="pl-card-head">
        <div>
          <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
            <FolderUp size={18} color="#2156d9" />
            {isAr ? 'فحص مجلد التقديم الكامل دفعة واحدة' : 'Multi-File Submission Pack Intake'}
          </h3>
          <p className="pl-muted" style={{ fontSize: 14, marginTop: 4 }}>
            {isAr
              ? 'ارفع عدة ملفات معاً (مخططات PNG/JPEG + خطابات RTA/DEWA + معايير PDF) لتصنيفها تلقائياً واكتشاف أي مرجع قديم أو نسخة مفقودة.'
              : 'Select multiple files at once (PNG/JPEG plans, RTA/DEWA NOCs, and standards PDFs) to auto-classify every file, flag stale citations, and see whom to ask.'}
          </p>
        </div>
        {result && (
          <span className={`pl-badge ${result.stale_documents > 0 ? 'err' : 'ok'}`}>
            {result.stale_documents > 0
              ? (isAr ? `${result.stale_documents} مستند قديم مرصود` : `${result.stale_documents} stale document(s)`)
              : (isAr ? 'لا توجد مراجع قديمة مرصودة' : 'No stale citations found')}
          </span>
        )}
      </div>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
        <input
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg"
          onChange={e => setFiles(Array.from(e.target.files || []))}
          style={{ flex: '1 1 240px', fontSize: 14 }}
        />
        <button type="button" className="pl-btn primary" disabled={!files.length || scanning} onClick={() => void runScan()}>
          {scanning
            ? (isAr ? 'جاري فحص المجلد…' : 'Scanning folder…')
            : (isAr ? `فحص ${files.length || ''} ملفات` : `Scan ${files.length ? `${files.length} file(s)` : 'pack'}`)}
        </button>
      </div>

      {err && <p role="alert" style={{ marginTop: 10 }}>{err}</p>}

      {result && (
        <div style={{ marginTop: 14 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
            <span className="pl-badge neutral">{isAr ? `إجمالي الملفات: ${result.total_files}` : `Total files: ${result.total_files}`}</span>
            <span className="pl-badge neutral">{isAr ? `المخططات: ${result.drawings_count}` : `Drawings: ${result.drawings_count}`}</span>
            {result.missing_revision_labels > 0 && (
              <span className="pl-badge warn">
                {isAr ? `${result.missing_revision_labels} بدون رمز R01/R02` : `${result.missing_revision_labels} missing R01/R02 label`}
              </span>
            )}
          </div>
          <div className="pl-table-wrap">
            <table className="pl-table">
              <thead>
                <tr>
                  <th>{isAr ? 'الملف' : 'File'}</th>
                  <th>{isAr ? 'التصنيف' : 'Category'}</th>
                  <th>{isAr ? 'الحالة' : 'Status'}</th>
                  <th>{isAr ? 'الأدلة والملاحظة' : 'Evidence / Finding'}</th>
                  <th>{isAr ? 'الجهة المختصة' : 'Whom to Ask'}</th>
                </tr>
              </thead>
              <tbody>
                {result.items.map(it => (
                  <tr key={it.filename}>
                    <td style={{ fontWeight: 600 }}>{it.filename}</td>
                    <td>{it.category}</td>
                    <td>
                      <span className={`pl-badge ${it.status === 'stale_reference' ? 'err' : it.status === 'missing_revision_label' ? 'warn' : it.status === 'reference' ? 'neutral' : 'ok'}`}>
                        {it.status === 'stale_reference' ? <AlertTriangle size={12} /> : it.status === 'reference' ? <Info size={12} /> : <CheckCircle2 size={12} />}
                        {it.status === 'stale_reference'
                          ? (isAr ? 'مرجع قديم' : 'Stale reference')
                          : it.status === 'missing_revision_label'
                          ? (isAr ? 'بدون رمز نسخة' : 'Missing R01/R02')
                          : it.status === 'reference'
                          ? (isAr ? 'مرجع تنظيمي' : 'Reference')
                          : (isAr ? 'تم الفحص' : 'Checked')}
                      </span>
                    </td>
                    <td dir="auto">{it.evidence}</td>
                    <td>{it.whom_to_ask}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pl-muted" style={{ fontSize: 12.5, marginTop: 8 }}>{result.disclaimer}</p>
        </div>
      )}
    </section>
  );
}
