import { useEffect, useState } from 'react';
import { BookOpen, Globe, Search, ShieldCheck, ExternalLink, Layers } from 'lucide-react';
import { useLang } from '../i18n';

const FONT_SIZES = [14.5, 16, 17.5] as const;

export function PortalUtilityBar({
  simpleMode,
  onToggleSimple,
}: {
  simpleMode: boolean;
  onToggleSimple: () => void;
}) {
  const { lang, isAr, setLang } = useLang();
  const [sizeIdx, setSizeIdx] = useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem('plotline.fontSizeIdx'));
      return saved >= 0 && saved < FONT_SIZES.length ? saved : 1;
    } catch {
      return 1;
    }
  });

  useEffect(() => {
    document.documentElement.style.fontSize = `${FONT_SIZES[sizeIdx]}px`;
    try {
      localStorage.setItem('plotline.fontSizeIdx', String(sizeIdx));
    } catch {
      // ignore
    }
  }, [sizeIdx]);

  return (
    <div className="gov-topbar no-print no-translate" dir={isAr ? 'rtl' : 'ltr'}>
      <div className="gov-topbar-inner">
        <div className="gov-topbar-left">
          <ShieldCheck size={14} color="#e2a86b" />
          <span>
            {isAr
              ? 'بوابة بلوت لاين للتدقيق الهندسي قبل التقديم · متوافقة مع النافذة الموحدة لبلدية دبي (أداة مستقلة)'
              : 'Plotline Dubai Pre-Submission Engineering Portal · Upstream of Dubai Municipality Single Window'}
          </span>
        </div>
        <div className="gov-topbar-right">
          <div className="gov-a11y-group" aria-label={isAr ? 'حجم الخط' : 'Text size'}>
            <button type="button" onClick={() => setSizeIdx(0)} aria-pressed={sizeIdx === 0} title="Smaller text">A-</button>
            <button type="button" onClick={() => setSizeIdx(1)} aria-pressed={sizeIdx === 1} title="Default text">A</button>
            <button type="button" onClick={() => setSizeIdx(2)} aria-pressed={sizeIdx === 2} title="Larger text">A+</button>
          </div>
          <button
            type="button"
            className={`gov-top-pill ${simpleMode ? 'active' : ''}`}
            onClick={onToggleSimple}
            aria-pressed={simpleMode}
          >
            <BookOpen size={13} />
            <span>{isAr ? (simpleMode ? 'الدليل المبسط: مفعّل' : 'الدليل المبسط') : (simpleMode ? 'Simple Guide: ON' : 'Simple Guide')}</span>
          </button>
          <button
            type="button"
            className="gov-top-pill lang"
            onClick={() => setLang(lang === 'ar' ? 'en' : 'ar')}
          >
            <Globe size={13} />
            <span>{lang === 'ar' ? 'English' : 'العربية (دبي)'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

export function PortalMasthead({
  archived,
  searchQuery,
  onSearchChange,
}: {
  archived: boolean;
  searchQuery: string;
  onSearchChange: (q: string) => void;
}) {
  const { lang, isAr, setLang } = useLang();

  const scrollTo = (id: string) => {
    const el = document.getElementById(id);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <header className="gov-masthead no-print no-translate" dir={isAr ? 'rtl' : 'ltr'}>
      <div className="gov-masthead-main">
        <a href="#projects" className="gov-emblem-link">
          <div className="gov-emblem-mark" aria-hidden="true">
            <Layers size={24} color="#ffffff" />
          </div>
          <div className="gov-emblem-text">
            <div className="gov-emblem-title">
              {isAr ? 'بلوت لاين · دبي' : 'Plotline · Dubai'}
            </div>
            <div className="gov-emblem-sub">
              {isAr
                ? 'منصة التدقيق قبل التقديم لتراخيص البناء وحرم الطريق'
                : 'Pre-Submission Building Permit & Right-of-Way Portal'}
            </div>
          </div>
          <span className="gov-badge-2040">
            {isAr ? 'دبي 2040 · قرار 273/2025' : 'Dubai 2040 · Res. 273/2025'}
          </span>
        </a>

        <div className="gov-masthead-tools">
          <select
            className="gov-lang-select"
            aria-label={isAr ? 'اختر اللغة' : 'Select Language'}
            value={lang}
            onChange={e => setLang(e.target.value as 'en' | 'ar')}
          >
            <option value="en">English (EN)</option>
            <option value="ar">العربية (الإمارات / دبي)</option>
          </select>
          <div className="gov-search-box">
            <input
              type="search"
              value={searchQuery}
              onChange={e => onSearchChange(e.target.value)}
              placeholder={isAr ? 'ابحث في المشاريع أو الموقع…' : 'Search projects or location…'}
              aria-label={isAr ? 'بحث في المشاريع' : 'Search projects'}
            />
            <button type="button" onClick={() => scrollTo('portal-workspace')} aria-label={isAr ? 'بحث' : 'Search'}>
              <Search size={16} />
            </button>
          </div>
        </div>
      </div>

      <nav className="gov-nav-strip" aria-label={isAr ? 'التنقل الرئيسي' : 'Primary portal navigation'}>
        <div className="gov-nav-strip-inner">
          <a href="#projects" className={!archived ? 'active' : ''}>
            {isAr ? 'الرئيسية' : 'Home'}
          </a>
          <button type="button" onClick={() => scrollTo('portal-workspace')}>
            {isAr ? 'مشاريعي' : 'My Projects'}
          </button>
          <button type="button" onClick={() => scrollTo('portal-services')}>
            {isAr ? 'الخدمات الهندسية' : 'Engineering Services'}
          </button>
          <button type="button" onClick={() => scrollTo('portal-showcase')}>
            {isAr ? 'نماذج دبي الحية' : 'Live Dubai Cases'}
          </button>
          <button type="button" onClick={() => scrollTo('portal-updates')}>
            {isAr ? 'قواعد دبي الخمس' : 'Dubai Permitting Rules'}
          </button>
          <button type="button" onClick={() => scrollTo('portal-links')}>
            {isAr ? 'روابط الجهات الرسمية' : 'Useful Links'}
          </button>
          <a href="#archive" className={archived ? 'active' : ''}>
            {isAr ? 'الأرشيف' : 'Archive'}
          </a>
        </div>
      </nav>
    </header>
  );
}

export function PortalFooter() {
  const { isAr } = useLang();
  return (
    <footer className="gov-footer no-print no-translate" dir={isAr ? 'rtl' : 'ltr'}>
      <div className="gov-footer-inner">
        <div className="gov-footer-brand">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
            <div className="gov-emblem-mark sm"><Layers size={18} color="#fff" /></div>
            <div>
              <strong style={{ color: '#fff', fontSize: 16 }}>{isAr ? 'بلوت لاين — دبي' : 'Plotline — Dubai'}</strong>
              <div style={{ fontSize: 12.5, color: '#9ca8b8' }}>
                {isAr ? 'التدقيق الهندسي قبل التقديم لتراخيص البناء' : 'Pre-Submission Building Permit Verification'}
              </div>
            </div>
          </div>
          <p style={{ color: '#a8b2c0', fontSize: 13.5, margin: 0, maxWidth: 360 }}>
            {isAr
              ? 'أداة تدقيق مستقلة تعمل قبل التقديم للنافذة الموحدة لبلدية دبي لمساعدة الاستشاريين والمطورين على كشف تعارض المخططات وشهادات عدم الممانعة القديمة.'
              : 'Independent pre-submission reconciliation platform operating upstream of Dubai Municipality Single Window to catch drawing mismatches and stale NOCs before submission.'}
          </p>
        </div>

        <div className="gov-footer-col">
          <h4>{isAr ? 'الجهات التنظيمية المرجعية' : 'Official Dubai References'}</h4>
          <a href="https://www.dm.gov.ae/dubai-launches-single-window-for-building-permits/" target="_blank" rel="noreferrer">
            {isAr ? 'النافذة الموحدة — بلدية دبي' : 'Dubai Municipality Single Window'} <ExternalLink size={11} />
          </a>
          <a href="https://dlp.dubai.gov.ae/Legislation%20Reference/2025/Administrative%20Resolution%20No.%20%28273%29%20of%202025%20Regulating%20Works%20in%20the%20Right%20of%20Way.html" target="_blank" rel="noreferrer">
            {isAr ? 'القرار الإداري 273 لسنة 2025' : 'Admin. Resolution No. 273 of 2025'} <ExternalLink size={11} />
          </a>
          <a href="https://www.rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=313" target="_blank" rel="noreferrer">
            {isAr ? 'شهادة عدم ممانعة التصميم — RTA' : 'RTA Design NOC Service'} <ExternalLink size={11} />
          </a>
          <a href="https://dewa.gov.ae/en/about-us/service-guide/builder-services/infrastructure-no-objection-certificate?bck=1" target="_blank" rel="noreferrer">
            {isAr ? 'دليل شهادات عدم الممانعة — ديوا' : 'DEWA Infrastructure NOC Guide'} <ExternalLink size={11} />
          </a>
        </div>

        <div className="gov-footer-col">
          <h4>{isAr ? 'الوصول السريع' : 'Portal Access'}</h4>
          <a href="#projects">{isAr ? 'جميع المشاريع' : 'All Projects'}</a>
          <a href="#archive">{isAr ? 'المشاريع المؤرشفة' : 'Archived Projects'}</a>
          <span style={{ color: '#9ca8b8', fontSize: 13 }}>
            {isAr ? 'وضع الخصوصية: فحص محلي افتراضياً بدون مغادرة البيانات للجهاز.' : 'Privacy default: 100% local deterministic verification.'}
          </span>
        </div>
      </div>

      <div className="gov-footer-bottom">
        <span>
          {isAr
            ? 'منصة بلوت لاين للتدقيق الهندسي المسبق · لا تمثل هذه المنصة موافقة رسمية من بلدية دبي أو هيئة الطرق والمواصلات أو ديوا.'
            : 'Plotline Pre-Submission Engineering Platform · Independent pre-submission tool — NOT an official Dubai Municipality, RTA, or DEWA portal or approval.'}
        </span>
      </div>
    </footer>
  );
}
