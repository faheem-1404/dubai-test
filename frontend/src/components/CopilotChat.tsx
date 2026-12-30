import { useEffect, useRef, useState } from 'react';
import { MessageSquare, X, Send, FileText, Image as ImageIcon, LoaderCircle } from 'lucide-react';
import { api, jsonPost } from '../api';
import { useLang } from '../i18n';
import type { V2Workspace } from '../types';

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  provider?: string;
  used_vision?: boolean;
  citations?: Array<{ doc_id: string; title: string; page: number; label: string }>;
  disclaimer?: string;
}

interface DrawingSheet {
  id: string;
  payload: { title?: string; image?: string };
}

interface Props {
  workspace: V2Workspace;
  onOpenDoc: (docId: string, title?: string, page?: number) => void;
}

export function CopilotChat({ workspace, onOpenDoc }: Props) {
  const { lang, isAr } = useLang();
  const [open, setOpen] = useState(false);
  const [provider, setProvider] = useState<'deterministic_fallback' | 'deepseek' | 'groq' | 'gemini'>('deterministic_fallback');
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [sheets, setSheets] = useState<DrawingSheet[]>([]);
  const [attachSheetId, setAttachSheetId] = useState<string>('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const listRef = useRef<HTMLDivElement>(null);

  const creds = workspace.ai_provider.credentials_available || {};

  useEffect(() => {
    setMessages([]);
    setAttachSheetId('');
    api<DrawingSheet[]>(`/api/v2/projects/${workspace.project.id}/records?kind=drawing`)
      .then(setSheets)
      .catch(() => setSheets([]));
  }, [workspace.project.id]);

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages, open]);

  const quickPrompts = isAr
    ? [
        'ما الذي تغيّر في هذه النسخة؟',
        'من الجهة التي يجب مخاطبتها (RTA أم DEWA)؟',
        'هل توجد شهادات عدم ممانعة قديمة؟',
        'لخّص حالة الجاهزية قبل التقديم لبلدية دبي',
      ]
    : [
        'What changed in this revision?',
        'Who needs to be asked — RTA or DEWA?',
        'Which earlier NOCs or drawings are stale?',
        'Summarize what is missing before Dubai Municipality submission',
      ];

  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    const nextHistory = [...messages, { role: 'user' as const, content: trimmed }];
    setMessages(nextHistory);
    setInput('');
    setBusy(true);
    try {
      const res = await api<{
        reply: string;
        provider: string;
        used_vision?: boolean;
        citations?: Array<{ doc_id: string; title: string; page: number; label: string }>;
        disclaimer?: string;
      }>(
        `/api/v2/projects/${workspace.project.id}/chat`,
        jsonPost({
          message: trimmed,
          history: nextHistory.slice(-8).map(m => ({ role: m.role, content: m.content })),
          provider,
          lang,
          attach_sheet_id: provider === 'gemini' && attachSheetId ? attachSheetId : undefined,
        }),
      );
      setMessages(prev => [
        ...prev,
        {
          role: 'assistant',
          content: res.reply,
          provider: res.provider,
          used_vision: res.used_vision,
          citations: res.citations,
          disclaimer: res.disclaimer,
        },
      ]);
    } catch (e) {
      setMessages(prev => [
        ...prev,
        {
          role: 'assistant',
          content: e instanceof Error ? e.message : 'Unable to reach Plotline Copilot.',
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {!open && (
        <button
          type="button"
          className="pl-btn primary no-print no-translate"
          onClick={() => setOpen(true)}
          aria-label={isAr ? 'فتح مساعد بلوت لاين' : 'Open Plotline Copilot'}
          style={{
            position: 'fixed',
            bottom: 16,
            insetInlineEnd: 16,
            zIndex: 45,
            borderRadius: 999,
            padding: '10px 15px',
            fontSize: 14,
            maxWidth: 'calc(100vw - 96px)',
            boxShadow: '0 8px 24px rgba(16, 27, 49, 0.24)',
          }}
        >
          <MessageSquare size={18} />
          <span>{isAr ? 'مساعد بلوت لاين' : 'Plotline Copilot'}</span>
        </button>
      )}

      {open && (
        <aside
          className="no-print no-translate"
          dir={isAr ? 'rtl' : 'ltr'}
          aria-label={isAr ? 'محادثة مساعد بلوت لاين' : 'Plotline Copilot Chat'}
          style={{
            position: 'fixed',
            top: 0,
            bottom: 0,
            insetInlineEnd: 0,
            width: 'min(440px, 96vw)',
            background: '#ffffff',
            borderInlineStart: '1px solid var(--border)',
            boxShadow: '-8px 0 32px rgba(16, 27, 49, 0.16)',
            zIndex: 55,
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          <div
            style={{
              padding: '14px 16px',
              background: '#101b31',
              color: '#ffffff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
            }}
          >
            <div>
              <div style={{ fontWeight: 700, fontSize: 16 }}>
                {isAr ? 'مساعد بلوت لاين الهندسي' : 'Plotline Engineering Copilot'}
              </div>
              <div style={{ fontSize: 12.5, color: '#b7c7e2' }}>
                {workspace.project.name} · {workspace.active_revision?.revision_code || (isAr ? 'المخطط المرجعي' : 'Workspace')}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label={isAr ? 'إغلاق المساعد' : 'Close Copilot'}
              style={{ color: '#ffffff', padding: 6, borderRadius: 6 }}
            >
              <X size={18} />
            </button>
          </div>

          <div
            style={{
              padding: '10px 14px',
              background: 'var(--surface-alt)',
              borderBottom: '1px solid var(--border)',
              display: 'flex',
              gap: 8,
              flexWrap: 'wrap',
              alignItems: 'center',
            }}
          >
            <select
              className="pl-select"
              aria-label={isAr ? 'مزود التحليل' : 'Analysis provider'}
              value={provider}
              onChange={e => setProvider(e.target.value as any)}
              style={{ minHeight: 36, fontSize: 13.5, width: 'auto', flex: '1 1 150px' }}
            >
              <option value="deterministic_fallback">{isAr ? 'فحص محلي (بدون إنترنت)' : 'Local checks (offline)'}</option>
              <option value="deepseek" disabled={!creds.deepseek}>
                DeepSeek{!creds.deepseek ? (isAr ? ' (اضبطه في الإعدادات)' : ' (configure in Settings)') : ''}
              </option>
              <option value="groq" disabled={!creds.groq}>
                Groq{!creds.groq ? (isAr ? ' (اضبطه في الإعدادات)' : ' (configure in Settings)') : ''}
              </option>
              <option value="gemini" disabled={!creds.gemini}>
                Gemini{!creds.gemini ? (isAr ? ' (اضبطه في الإعدادات)' : ' (configure in Settings)') : ' (Vision)'}
              </option>
            </select>

            {provider === 'gemini' && sheets.length > 0 && (
              <select
                className="pl-select"
                aria-label={isAr ? 'إرفاق مخطط للرؤية' : 'Attach drawing sheet for Vision'}
                value={attachSheetId}
                onChange={e => setAttachSheetId(e.target.value)}
                style={{ minHeight: 36, fontSize: 13, width: 'auto', flex: '1 1 150px' }}
              >
                <option value="">{isAr ? 'بدون صورة مرفقة' : 'No drawing attached'}</option>
                {sheets.map(s => (
                  <option key={s.id} value={s.id}>
                    {s.payload.title || s.id}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div ref={listRef} style={{ flex: 1, overflowY: 'auto', padding: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
            {messages.length === 0 && (
              <div style={{ background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 10, padding: 14 }}>
                <p style={{ margin: '0 0 10px', fontSize: 14, color: 'var(--ink)' }}>
                  {isAr
                    ? 'اسألني أي سؤال عن التغييرات، شهادات عدم الممانعة القديمة، أو الجهة المطلوب مخاطبتها (RTA أو DEWA).'
                    : 'Ask anything about what changed, stale NOCs, utility/accessibility risks, or whether RTA or DEWA needs to be contacted.'}
                </p>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {quickPrompts.map(q => (
                    <button
                      key={q}
                      type="button"
                      className="pl-btn sm"
                      onClick={() => void send(q)}
                      style={{ justifyContent: 'flex-start', textAlign: 'start', fontSize: 13.5, minHeight: 36 }}
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((m, idx) => (
              <div
                key={idx}
                style={{
                  alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                  maxWidth: '92%',
                  background: m.role === 'user' ? '#2156d9' : '#f6f8fc',
                  color: m.role === 'user' ? '#ffffff' : 'var(--ink)',
                  border: m.role === 'user' ? 'none' : '1px solid var(--border)',
                  borderRadius: 10,
                  padding: '10px 13px',
                  fontSize: 14,
                  lineHeight: 1.55,
                  whiteSpace: 'pre-wrap',
                }}
              >
                <div>{m.content}</div>
                {m.used_vision && (
                  <div style={{ marginTop: 6, fontSize: 12, color: '#2156d9', display: 'flex', alignItems: 'center', gap: 5 }}>
                    <ImageIcon size={13} /> {isAr ? 'تم استخدام تحليل الصورة (Vision)' : 'Visual sheet attached (Gemini Vision)'}
                  </div>
                )}
                {m.citations && m.citations.length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
                    {m.citations.slice(0, 4).map(c => (
                      <button
                        key={c.doc_id}
                        type="button"
                        className="pl-btn sm"
                        onClick={() => onOpenDoc(c.doc_id, c.title, c.page)}
                        style={{ minHeight: 28, padding: '2px 8px', fontSize: 12 }}
                      >
                        <FileText size={11} /> {c.label}
                      </button>
                    ))}
                  </div>
                )}
                {m.disclaimer && (
                  <div style={{ marginTop: 6, fontSize: 11.5, color: 'var(--ink-muted)' }}>{m.disclaimer}</div>
                )}
              </div>
            ))}

            {busy && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--ink-muted)', fontSize: 13.5 }}>
                <LoaderCircle size={15} className="pl-spin" />
                <span>{isAr ? 'جاري التحقق من سجلات المشروع…' : 'Checking project records…'}</span>
              </div>
            )}
          </div>

          <form
            onSubmit={e => {
              e.preventDefault();
              void send(input);
            }}
            style={{
              padding: 12,
              borderTop: '1px solid var(--border)',
              display: 'flex',
              gap: 8,
              background: '#ffffff',
            }}
          >
            <input
              className="pl-input"
              value={input}
              onChange={e => setInput(e.target.value)}
              placeholder={isAr ? 'اكتب سؤالك عن المخطط أو التعديل…' : 'Ask about changes, NOCs, RTA or DEWA…'}
              style={{ flex: 1, minHeight: 40, fontSize: 14 }}
            />
            <button type="submit" className="pl-btn primary" disabled={busy || !input.trim()} style={{ minHeight: 40, padding: '0 14px' }}>
              <Send size={15} />
            </button>
          </form>
        </aside>
      )}
    </>
  );
}
