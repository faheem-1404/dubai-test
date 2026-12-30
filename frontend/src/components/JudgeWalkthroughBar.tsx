import { useState } from 'react';
import { ArrowRight, CheckCircle2, FileSearch, ShieldCheck } from 'lucide-react';
import { useLang } from '../i18n';

export function JudgeWalkthroughBar({ onNavigate }: { onNavigate: (tab: string) => void }) {
  const { isAr } = useLang();
  const [open, setOpen] = useState(false);

  const steps = isAr
    ? [
        {
          num: '1',
          title: 'مقارنة المخطط القديم والجديد جنباً إلى جنب',
          desc: 'شاهد انتقال المدخل من اليسار إلى اليمين، واستعرض المرافق تحت الأرض (المياه والكهرباء) أو ولّد السحب الحمراء لمعيار دبي ZA-DC-T-120.',
          cta: 'افتح المخططات',
          tab: 'workspace',
        },
        {
          num: '2',
          title: 'مراجعة المخططات والخطابات القديمة المرصودة',
          desc: 'يعرض النظام مخطط الطرق وخطاب ديوا اللذين لا يزالان يشيران إلى النسخة السابقة مع رقم الصفحة الدقيق والجهة المختصة.',
          cta: 'افتح المتطلبات',
          tab: 'dna',
        },
        {
          num: '3',
          title: 'اختبار رد هيئة الطرق (إغلاق الطريق وإبقاء المرافق مفتوحة)',
          desc: 'سجّل رد هيئة الطرق وأكد المعالجة كمهندس — سيُغلق بند الطرق فقط بينما يبقى بند المرافق مفتوحاً حتى ورود رد ديوا.',
          cta: 'افتح القضايا والردود',
          tab: 'coordination',
        },
      ]
    : [
        {
          num: '1',
          title: 'Compare old vs. new plan side by side',
          desc: 'Inspect the relocated driveway in 2D / 3D Site & Utilities, or generate a Dubai ZA-DC-T-120 Red-Cloud diff sheet from PNG/PDF drawings.',
          cta: 'Open Drawings',
          tab: 'workspace',
        },
        {
          num: '2',
          title: 'Inspect flagged road drawing & utility letter',
          desc: 'Each flagged item points to the exact source page and names whether RTA or DEWA needs to confirm applicability.',
          cta: 'Open Requirements',
          tab: 'dna',
        },
        {
          num: '3',
          title: 'Test RTA reply — road clears, DEWA stays open',
          desc: 'Submit a simulated roads reply and confirm as engineer: the road item clears while the unanswered utility item stays safely open.',
          cta: 'Open Issues',
          tab: 'coordination',
        },
      ];

  return (
    <details
      className="pl-card no-print no-translate"
      dir={isAr ? 'rtl' : 'ltr'}
      open={open}
      onToggle={e => setOpen((e.target as HTMLDetailsElement).open)}
      style={{ marginBottom: 16, padding: '14px 18px' }}
    >
      <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 15, color: 'var(--ink)', display: 'flex', alignItems: 'center', gap: 8 }}>
        <ShieldCheck size={17} color="#2156d9" />
        <span>{isAr ? 'مسار العرض التوضيحي السريع (3 خطوات — دليل دبي)' : '3-Step Pre-Submission Walkthrough'}</span>
      </summary>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12, marginTop: 14 }}>
        {steps.map(s => (
          <div key={s.num} style={{ background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8, padding: 14, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="pl-badge ok" style={{ minWidth: 24, justifyContent: 'center' }}>{s.num}</span>
              <strong style={{ fontSize: 14.5, color: 'var(--ink)' }}>{s.title}</strong>
            </div>
            <p className="pl-muted" style={{ fontSize: 13.5, margin: 0, flex: 1 }}>{s.desc}</p>
            <button type="button" className="pl-btn sm" onClick={() => onNavigate(s.tab)} style={{ alignSelf: 'flex-start' }}>
              {s.num === '1' ? <FileSearch size={13} /> : s.num === '3' ? <CheckCircle2 size={13} /> : <ArrowRight size={13} />}
              {s.cta}
            </button>
          </div>
        ))}
      </div>
    </details>
  );
}
