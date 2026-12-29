import { X, ArrowUpRight } from 'lucide-react';
import { v2DocFileUrl, v2DocPageImg } from '../api';

export function PdfEvidenceModal({
  docId,
  title,
  page = 1,
  onClose,
}: {
  docId: string;
  title?: string;
  page?: number;
  onClose: () => void;
}) {
  return (
    <div className="pl-modal-backdrop" onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="pl-modal" role="dialog" aria-modal="true" aria-label="Source Document Evidence">
        <button className="pl-modal-close" aria-label="Close modal" onClick={onClose}><X size={18} /></button>
        <div className="pl-eyebrow">Source Evidence · Page {page}</div>
        <h2 style={{ fontSize: 18, marginBottom: 10 }}>{title || docId}</h2>
        <div style={{ border: '1px solid var(--border)', borderRadius: 6, overflow: 'hidden', background: '#f1f5f4', marginBottom: 12 }}>
          <img src={v2DocPageImg(docId, page)} alt={`Source evidence ${docId} page ${page}`} style={{ width: '100%', display: 'block' }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>

          <a className="pl-btn sm primary" href={v2DocFileUrl(docId, page)} target="_blank" rel="noreferrer">
            Open PDF <ArrowUpRight size={13} />
          </a>
        </div>
      </div>
    </div>
  );
}
