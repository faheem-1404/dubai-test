import { useState, useEffect } from 'react';
import { api, jsonPost } from '../api';
import { useLang } from '../i18n';
import { PortalMasthead, PortalFooter } from '../components/PortalChrome';
import {
  Plus, FolderOpen, LayoutGrid, List, MapPin, ArrowUpRight, Files,
  ShieldCheck, ScanSearch, FileCheck2, Compass, ExternalLink, CheckCircle2,
  Building2, Layers, Sparkles,
} from 'lucide-react';

export interface ProjectListItem {
  id: string;
  name: string;
  location: string;
  active_revision_id: string;
  updated_at: string;
  preview_id?: string;
}

const DUBAI_RULES = [
  {
    code: 'DM',
    titleEn: 'Dubai Municipality Single Window',
    titleAr: 'النافذة الموحدة لتراخيص البناء — بلدية دبي',
    descEn: 'Building permit covers the exact submitted plans across licensing authorities.',
    descAr: 'يغطي تصريح البناء المخططات المقدمة تحديداً عبر الجهات المرخصة في دبي.',
    url: 'https://www.dm.gov.ae/dubai-launches-single-window-for-building-permits/',
  },
  {
    code: '273/25',
    titleEn: 'Admin. Resolution No. 273 of 2025',
    titleAr: 'القرار الإداري رقم 273 لسنة 2025',
    descEn: 'Regulates digging, permanent works, and utility lines in the public right-of-way (Exec. Council Res. 54/2021).',
    descAr: 'ينظم أعمال الحفر والإنشاءات الدائمة وتمديدات المرافق في حرم الطريق العام.',
    url: 'https://dlp.dubai.gov.ae/Legislation%20Reference/2025/Administrative%20Resolution%20No.%20%28273%29%20of%202025%20Regulating%20Works%20in%20the%20Right%20of%20Way.html',
  },
  {
    code: 'RTA',
    titleEn: 'RTA Design & Construction NOC',
    titleAr: 'شهادات عدم الممانعة — هيئة الطرق والمواصلات',
    descEn: 'Official consent for vehicle driveways, kerb cuts, pavements, and crossings in the right-of-way.',
    descAr: 'موافقة رسمية لمداخل المركبات وقطع الأرصفة وممرات عبور المشاة ضمن حرم الطريق.',
    url: 'https://www.rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=313',
  },
  {
    code: 'DEWA',
    titleEn: 'DEWA Infrastructure NOC Guide',
    titleAr: 'دليل شهادات عدم الممانعة — هيئة كهرباء ومياه دبي',
    descEn: 'Clearance and crossing protection for potable water mains (DN300) and 11kV electrical corridors.',
    descAr: 'حماية وتأمين خطوط المياه الرئيسية وكابلات الكهرباء 11 كيلوفولت المجاورة للمشروع.',
    url: 'https://dewa.gov.ae/en/about-us/service-guide/builder-services/infrastructure-no-objection-certificate?bck=1',
  },
  {
    code: 'AI-BP',
    titleEn: 'Dubai AI Building Permits System',
    titleAr: 'نظام دبي لإصدار تراخيص البناء بالذكاء الاصطناعي',
    descEn: 'Plotline reconciles drawings & stale NOCs upstream before official AI permit intake.',
    descAr: 'يتحقق بلوت لاين من تطابق المخططات والموافقات مسبقاً قبل التقديم للنظام الحكومي.',
    url: 'https://cd1.mediaoffice.ae/en/news/2026/august/09-08/dubai-redefines-the-future-of-building-permits-with-an-ai-system-that-issues-licences-automatically',
  },
];

const libraryCache: Record<string, ProjectListItem[]> = {};

export function ProjectLibrary({ archived }: { archived: boolean }) {
  const { isAr } = useLang();
  const cacheKey = String(archived);
  const [list, set] = useState<ProjectListItem[]>(() => libraryCache[cacheKey] || []);
  const [err, error] = useState('');
  const [loading, load] = useState(() => !libraryCache[cacheKey]);
  const [query, search] = useState('');
  const [grid, layout] = useState(true);
  const [sort, order] = useState('recent');
  const [editing, edit] = useState<ProjectListItem | null>(null);
  const [saving, save] = useState(false);
  const [launchingDemo, setLaunchingDemo] = useState(false);
  const [infoTab, setInfoTab] = useState<'projects' | 'about' | 'demo' | 'guide'>('projects');

  const refresh = () => {
    if (!libraryCache[cacheKey]) load(true);
    error('');
    api<ProjectListItem[]>('/api/v2/projects?archived=' + archived)
      .then(rows => {
        libraryCache[cacheKey] = rows;
        set(rows);
      })
      .catch(e => error(e.message))
      .finally(() => load(false));
  };
  useEffect(refresh, [archived]);

  const items = list
    .filter(p => (p.name + ' ' + p.location).toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => (sort === 'name' ? a.name.localeCompare(b.name) : b.updated_at.localeCompare(a.updated_at)));

  async function launchDubaiDemo() {
    setLaunchingDemo(true);
    error('');
    try {
      const res = await api<{ id: string }>('/api/v2/projects/sample-dubai-pack', jsonPost({}));
      location.hash = '/' + res.id + '/overview';
    } catch (e) {
      error(e instanceof Error ? e.message : String(e));
    } finally {
      setLaunchingDemo(false);
    }
  }

  async function update(state: string, destination = 'overview') {
    if (!editing) return;
    const confirmation =
      state === 'deleted' ? prompt('Type the project name to move it to trash. Files will be retained.', '') : null;
    if (state === 'deleted' && confirmation === null) return;
    save(true);
    error('');
    try {
      const p = await api<{ id: string }>(
        editing.id ? '/api/v2/projects/' + editing.id + '/details' : '/api/v2/projects/custom',
        jsonPost(
          { name: editing.name.trim(), location: editing.location, state, confirmation: confirmation || '' },
          editing.id ? 'PATCH' : 'POST',
        ),
      );
      edit(null);
      if (!editing.id) location.hash = '/' + p.id + '/' + destination;
      else refresh();
    } catch (e) {
      error(String(e));
    } finally {
      save(false);
    }
  }

  const services = isAr
    ? [
        {
          icon: Compass,
          title: 'مقارنة المخططات 2D / 3D والسحب الحمراء',
          desc: 'قارن المخطط المرجعي والمعدّل مع عرض ثلاثي الأبعاد للمرافق تحت الأرض وتوليد السحب الحمراء لمعيار دبي ZA-DC-T-120.',
          cta: 'افتح نموذج دبي',
        },
        {
          icon: ScanSearch,
          title: 'فحص شهادات عدم الممانعة القديمة والمجلدات',
          desc: 'ارفع ملفات PDF وPNG معاً لاكتشاف أي خطاب من هيئة الطرق أو ديوا لا يزال يشير إلى نسخة سابقة.',
          cta: 'افحص مجلداً الآن',
        },
        {
          icon: FileCheck2,
          title: 'بوابة التحقق من ردود RTA وDEWA',
          desc: 'رد الطرق يغلق بند الطرق فقط بعد تأكيد المهندس؛ وتبقى بنود المياه والكهرباء مفتوحة حتى ورود الرد.',
          cta: 'جرّب البوابة',
        },
        {
          icon: ShieldCheck,
          title: 'جواز الجاهزية SHA-256 وحزمة التقديم (.zip)',
          desc: 'تصدير جواز جاهزية ثنائي اللغة مع بصمة رقمية SHA-256 ومسودات استيضاح RTA وDEWA الجاهزة للمراجعة.',
          cta: 'استعرض التقرير',
        },
      ]
    : [
        {
          icon: Compass,
          title: '2D / 3D Site & Dubai Red-Cloud Diff',
          desc: 'Compare old vs. revised plans with 3D subsurface water/power view, PNG hybrid alignment, and ZA-DC-T-120 red clouds.',
          cta: 'Launch Dubai Demo',
        },
        {
          icon: ScanSearch,
          title: 'Stale NOC & Multi-File Pack Scanner',
          desc: 'Drop mixed PDFs and PNGs to catch outdated RTA or DEWA letters still citing an earlier drawing revision.',
          cta: 'Try Pack Scanner',
        },
        {
          icon: FileCheck2,
          title: 'RTA & DEWA Authority Reply Gate',
          desc: 'Roads replies clear road items only after engineer confirmation — utility items stay safely open until answered.',
          cta: 'Explore Reply Gate',
        },
        {
          icon: ShieldCheck,
          title: 'SHA-256 Readiness Passport & .zip Bundle',
          desc: 'Download a tamper-evident EN/AR readiness manifest, checklist CSV, red-cloud diff, and bilingual authority drafts.',
          cta: 'View Passport',
        },
      ];

  return (
    <div className="gov-portal no-translate" dir={isAr ? 'rtl' : 'ltr'}>
      <PortalMasthead archived={archived} searchQuery={query} onSearchChange={q => { search(q); setInfoTab('projects'); }} />

      {/* 1. Split Heritage-Gold Hero Banner (matching reference template) */}
      {!archived && (
        <section className="gov-hero">
          <div className="gov-hero-inner">
            <div className="gov-hero-copy">
              <div className="gov-hero-eyebrow">
                {isAr ? 'التدقيق المسبق قبل التقديم · دبي' : 'PRE-SUBMISSION RECONCILIATION · DUBAI'}
              </div>
              <h1>
                {isAr
                  ? 'التحقق من تعديلات مخططات البناء وحرم الطريق قبل التقديم الرسمي'
                  : 'Pre-Submission Building Plan & Right-of-Way Verification for Dubai'}
              </h1>
              <p>
                {isAr
                  ? 'اكتشف تحريك مداخل المركبات، وتداخل أنابيب المياه وكابلات الكهرباء، وشهادات عدم الممانعة القديمة قبل إرسال ملفك إلى النافذة الموحدة لبلدية دبي.'
                  : 'Compare old and updated plans, flag stale RTA road drawings and DEWA utility letters with exact page evidence, and confirm every item before Dubai Municipality intake.'}
              </p>
              <div className="gov-hero-actions">
                <button
                  type="button"
                  className="gov-pill-btn light"
                  onClick={() => edit({ id: '', location: '', name: '', active_revision_id: '', updated_at: '' })}
                >
                  <Plus size={16} />
                  {isAr ? 'إنشاء مشروع جديد' : 'Create New Project'}
                </button>
                <button
                  type="button"
                  className="gov-pill-btn emerald"
                  disabled={launchingDemo}
                  onClick={() => void launchDubaiDemo()}
                >
                  <Sparkles size={15} />
                  {launchingDemo
                    ? (isAr ? 'جاري تحميل نموذج دبي…' : 'Loading Dubai Demo…')
                    : (isAr ? 'فتح نموذج الصفا السكني (دبي)' : 'Open Al Safa Dubai Demo')}
                </button>
              </div>
            </div>

            <div className="gov-hero-media">
              <div className="gov-hero-photo-frame">
                <img
                  src="/portal/hero-dubai-review.jpg"
                  alt={isAr ? 'مهندسون في دبي يراجعون مخططات البناء' : 'Dubai civil engineers reviewing architectural site plans'}
                />
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 2. Dubai 2040 & Admin Res 273/2025 Initiative Ribbon */}
      {!archived && (
        <section className="gov-ribbon">
          <div className="gov-ribbon-inner">
            <div className="gov-ribbon-emblem">
              <Building2 size={28} color="#0f6e53" />
              <div>
                <strong>{isAr ? 'خطة دبي الحضرية 2040' : 'Dubai Urban Master Plan 2040'}</strong>
                <span>{isAr ? 'التكامل المسبق مع القرار الإداري رقم 273 لسنة 2025' : 'Aligned with Administrative Resolution No. 273 of 2025 — Right-of-Way Works'}</span>
              </div>
            </div>
            <div className="gov-ribbon-stats">
              <div>
                <strong>{list.length}</strong>
                <span>{isAr ? 'مشاريع نشطة' : 'Active Projects'}</span>
              </div>
              <div>
                <strong>5</strong>
                <span>{isAr ? 'قواعد دبي التنظيمية' : 'Dubai Permitting Rules'}</span>
              </div>
              <div>
                <strong>EN / عربي</strong>
                <span>{isAr ? 'واجهة ثنائية اللغة' : 'Bilingual RTL Ready'}</span>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 3. Split Section: Left Official Index + Right Live Project Workspace (Matching "ABOUT EMBASSY") */}
      <section id="portal-workspace" className="gov-section">
        <div className="gov-section-head">
          <h2>{archived ? (isAr ? 'المشاريع المؤرشفة' : 'ARCHIVED PROJECTS') : (isAr ? 'مساحة العمل والمشاريع الهندسية' : 'WORKSPACE & ACTIVE PROJECTS')}</h2>
          <p>
            {isAr
              ? 'إدارة جميع ملفات المشاريع والمخططات الهندسية ومراجعات ما قبل التقديم في مكان واحد آمن.'
              : 'Manage your building permit packages, compare revisions, and inspect pre-submission findings in one unified workspace.'}
          </p>
        </div>

        <div className="gov-split-workspace">
          <aside className="gov-side-index">
            <h3>{isAr ? 'دليل مساحة العمل' : 'Portal Directory'}</h3>
            <button type="button" className={infoTab === 'projects' ? 'active' : ''} onClick={() => setInfoTab('projects')}>
              {archived ? (isAr ? 'المشاريع المؤرشفة' : 'Archived Projects') : (isAr ? `مشاريعي النشطة (${list.length})` : `My Active Projects (${list.length})`)}
            </button>
            <button type="button" className={infoTab === 'about' ? 'active' : ''} onClick={() => setInfoTab('about')}>
              {isAr ? 'عن منصة بلوت لاين ودورها' : 'About Plotline & Scope'}
            </button>
            <button type="button" className={infoTab === 'demo' ? 'active' : ''} onClick={() => setInfoTab('demo')}>
              {isAr ? 'مسار العرض السريع (3 خطوات)' : '3-Step Live Demo Flow'}
            </button>
            <button type="button" className={infoTab === 'guide' ? 'active' : ''} onClick={() => setInfoTab('guide')}>
              {isAr ? 'لماذا تهتم الجهات الحكومية؟' : 'Why Pre-Submission Matters'}
            </button>
          </aside>

          <div className="gov-workspace-card">
            {infoTab === 'projects' && (
              <>
                <div className="gov-workspace-toolbar">
                  <div className="gov-workspace-filters">
                    <input
                      className="pl-input"
                      placeholder={isAr ? 'ابحث باسم المشروع أو المنطقة…' : 'Filter by project name or location…'}
                      value={query}
                      onChange={e => search(e.target.value)}
                      style={{ minWidth: 200, flex: '1 1 200px' }}
                    />
                    <select className="pl-select" value={sort} onChange={e => order(e.target.value)} style={{ width: 'auto' }}>
                      <option value="recent">{isAr ? 'المحدّثة مؤخراً' : 'Recently updated'}</option>
                      <option value="name">{isAr ? 'الاسم' : 'Name'}</option>
                    </select>
                    <button type="button" className="pl-btn" onClick={() => layout(!grid)}>
                      {grid ? <List size={16} /> : <LayoutGrid size={16} />}
                      {grid ? (isAr ? 'قائمة' : 'List') : (isAr ? 'شبكة' : 'Grid')}
                    </button>
                  </div>
                  {!archived && (
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className="pl-btn primary"
                        onClick={() => edit({ id: '', location: '', name: '', active_revision_id: '', updated_at: '' })}
                      >
                        <Plus size={16} /> {isAr ? 'مشروع جديد' : 'New project'}
                      </button>
                      <button type="button" className="pl-btn" disabled={launchingDemo} onClick={() => void launchDubaiDemo()}>
                        {launchingDemo ? (isAr ? 'جاري التحميل…' : 'Loading…') : (isAr ? 'نموذج دبي' : 'Open sample project')}
                      </button>
                    </div>
                  )}
                </div>

                {err && !editing && (
                  <p role="alert" style={{ marginTop: 12 }}>
                    {err}{' '}
                    <button type="button" className="pl-btn sm" onClick={refresh}>
                      {isAr ? 'إعادة المحاولة' : 'Retry'}
                    </button>
                  </p>
                )}

                {loading ? (
                  <p className="pl-muted" style={{ padding: '24px 0' }}>{isAr ? 'جاري تحميل المشاريع…' : 'Loading projects…'}</p>
                ) : !list.length && !err ? (
                  <div className="gov-empty-box">
                    <FolderOpen size={40} color="#c67c3b" />
                    <h3>{archived ? (isAr ? 'لا توجد مشاريع مؤرشفة' : 'No archived projects') : (isAr ? 'أنشئ مشروعك الأول أو افتح نموذج دبي' : 'Create your first project or open the Dubai demo')}</h3>
                    <p className="pl-muted">
                      {isAr
                        ? 'ارفع مخططات PDF أو PNG لمقارنة النسخ وفحص شهادات عدم الممانعة، أو افتح مشروع الصفا السكني الجاهز بنقرة واحدة.'
                        : 'Upload vector PDF or PNG/JPEG site plans to detect design changes and stale NOCs, or explore the fictional Al Safa Residences Dubai pack in one click.'}
                    </p>
                    {!archived && (
                      <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap', marginTop: 12 }}>
                        <button type="button" className="pl-btn primary" onClick={() => edit({ id: '', location: '', name: '', active_revision_id: '', updated_at: '' })}>
                          <Plus size={16} /> {isAr ? 'مشروع جديد' : 'New project'}
                        </button>
                        <button type="button" className="pl-btn" disabled={launchingDemo} onClick={() => void launchDubaiDemo()}>
                          {isAr ? 'فتح مشروع نموذجي (دبي)' : 'Open sample project'}
                        </button>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className={grid ? 'gov-project-grid' : 'gov-project-rows'}>
                    {items.map(p => (
                      <article key={p.id} className="gov-project-item">
                        {grid && p.preview_id && (
                          <img loading="lazy" className="tile-photo" alt="" src={'/api/v2/documents/' + p.preview_id + '/pages/1'} />
                        )}
                        <div className="gov-project-meta">
                          <h4>{p.name}</h4>
                          {p.location && (
                            <p className="gov-project-loc">
                              <MapPin size={14} /> {p.location}
                            </p>
                          )}
                          <p className="gov-project-rev">
                            <span className="pl-badge neutral">{p.active_revision_id || (isAr ? 'بانتظار المخطط المرجعي' : 'Awaiting baseline')}</span>
                            <span>{new Date(p.updated_at).toLocaleDateString()}</span>
                          </p>
                        </div>
                        <div className="gov-project-actions">
                          {!archived && (
                            <a className="pl-btn primary sm" href={'#/' + p.id + '/overview'}>
                              {isAr ? 'فتح المشروع' : 'Open'} <ArrowUpRight size={15} />
                            </a>
                          )}
                          <button type="button" className="pl-btn sm" onClick={() => edit(p)}>
                            {isAr ? 'إدارة' : 'Manage'}
                          </button>
                        </div>
                      </article>
                    ))}
                    {!items.length && !err && <p className="pl-muted">{isAr ? 'لا توجد مشاريع مطابقة للبحث.' : 'No matching projects.'}</p>}
                  </div>
                )}
              </>
            )}

            {infoTab === 'about' && (
              <div className="gov-about-split">
                <div>
                  <h3>{isAr ? 'عن منصة بلوت لاين للتدقيق الهندسي المسبق' : 'About Plotline Pre-Submission Engineering'}</h3>
                  <p>
                    {isAr
                      ? 'عندما يتحرك مدخل مبنى في دبي من جهة إلى أخرى، قد تبقى مخططات الطرق القديمة أو خطابات هيئة كهرباء ومياه دبي (DEWA) داخل ملف التقديم دون تحديث. يقارن بلوت لاين المخطط القديم والجديد، ويرصد المستندات غير المتطابقة مع رقم الصفحة الدقيق، ويزوّد المهندس بقائمة واضحة قبل الإرسال إلى بلدية دبي.'
                      : 'When a developer relocates a building driveway, earlier road drawings and utility letters can silently go out of date inside the permit pack. Plotline compares baseline and revised plans, flags stale references with exact page evidence, and gives the engineer one concise pre-submission checklist.'}
                  </p>
                  <button type="button" className="pl-btn primary sm" onClick={() => setInfoTab('projects')} style={{ marginTop: 10 }}>
                    {isAr ? 'العودة إلى المشاريع' : 'Back to Projects'}
                  </button>
                </div>
                <img src="/portal/portal-permits-illustration.jpg" alt="Site plan verification illustration" className="gov-about-img" />
              </div>
            )}

            {infoTab === 'demo' && (
              <div className="gov-demo-steps">
                <h3>{isAr ? 'مسار العرض المباشر (3 خطوات)' : 'The 3-Step Live Demo'}</h3>
                <ol>
                  <li>
                    <strong>{isAr ? 'قارن المخططين جنباً إلى جنب:' : 'Compare plans side by side:'}</strong>{' '}
                    {isAr ? 'المخطط المرجعي يعرض المدخل يساراً، والمعدّل يحركه يميناً عبر الرصيف العام ومسار المياه.' : 'Baseline shows the driveway on the left; revised plan moves it right across the public pavement and utility corridor.'}
                  </li>
                  <li>
                    <strong>{isAr ? 'مراجعة البنود المرصودة:' : 'Review flagged items:'}</strong>{' '}
                    {isAr ? 'يرصد النظام مخطط الطرق القديم وخطاب ديوا مع رقم الصفحة الدقيق والجهة المختصة.' : 'Plotline flags the outdated road drawing and utility letter, pointing to the exact source page and naming RTA or DEWA.'}
                  </li>
                  <li>
                    <strong>{isAr ? 'اختبار رد الجهة الحكومية:' : 'Test an authority reply:'}</strong>{' '}
                    {isAr ? 'عند رفع رد هيئة الطرق وتأكيد المهندس يُغلق بند الطرق فقط، بينما يبقى بند ديوا مفتوحاً حتى ورود الرد.' : 'Upload a simulated RTA reply — the road item clears after engineer confirmation, while the DEWA utility question stays safely open.'}
                  </li>
                </ol>
                <button type="button" className="pl-btn primary" disabled={launchingDemo} onClick={() => void launchDubaiDemo()}>
                  {isAr ? 'تشغيل نموذج الصفا السكني الآن' : 'Launch Al Safa Dubai Demo Now'}
                </button>
              </div>
            )}

            {infoTab === 'guide' && (
              <div className="gov-about-split">
                <div>
                  <h3>{isAr ? 'لماذا يمنع التدقيق المسبق تأخير التصاريح؟' : 'Why Pre-Submission Verification Matters'}</h3>
                  <p>
                    {isAr
                      ? 'يتقاطع كل مدخل مبنى مع الفضاء العام — الأرصفة وممرات أصحاب الهمم وأنابيب المياه وكابلات الكهرباء 11 كيلوفولت. تدقيق تطابق المخططات قبل التقديم للنافذة الموحدة لبلدية دبي يقلل دورات الاستيضاح ويحمي البنية التحتية المشتركة.'
                      : 'Private plot entrances interface directly with public right-of-way pavements, step-free wheelchair routes, DN300 water mains, and 11kV electrical cables. Catching stale paperwork before Dubai Municipality intake reduces rework and protects shared city infrastructure.'}
                  </p>
                </div>
                <img src="/portal/portal-permits-illustration.jpg" alt="Infrastructure protection diagram" className="gov-about-img" />
              </div>
            )}
          </div>
        </div>
      </section>

      {/* 4. 4-Card Core Engineering Services Grid (Matching ITEC Programme 4-card row) */}
      {!archived && (
        <section id="portal-services" className="gov-section gov-section-alt">
          <div className="gov-section-head">
            <h2>{isAr ? 'الخدمات والأدوات الهندسية الأساسية' : 'CORE ENGINEERING SERVICES'}</h2>
            <p>
              {isAr
                ? 'أربع قدرات متكاملة تغطي دورة التحقق الهندسي قبل تقديم ملفات تراخيص البناء في دبي.'
                : 'Four integrated verification modules covering every pre-submission check required before Dubai building permit intake.'}
            </p>
          </div>
          <div className="gov-services-grid">
            {services.map((srv, idx) => {
              const Icon = srv.icon;
              return (
                <article key={idx} className="gov-service-card">
                  <div className="gov-service-icon">
                    <Icon size={26} />
                  </div>
                  <h3>{srv.title}</h3>
                  <p>{srv.desc}</p>
                  <button
                    type="button"
                    className="gov-service-link"
                    onClick={() => (list.length ? (location.hash = '/' + list[0].id + (idx === 0 ? '/workspace' : idx === 2 ? '/coordination' : idx === 3 ? '/report' : '/overview')) : void launchDubaiDemo())}
                  >
                    {srv.cta} →
                  </button>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {/* 5. Warm Dubai Skyline Showcase Banner (Matching Red Fort Heritage Showcase) */}
      {!archived && (
        <section id="portal-showcase" className="gov-section">
          <div className="gov-skyline-banner">
            <img src="/portal/dubai-skyline-heritage.jpg" alt="Dubai architectural skyline" className="gov-skyline-bg" />
            <div className="gov-skyline-overlay">
              <div className="gov-skyline-copy">
                <span className="gov-skyline-tag">{isAr ? 'حالات اختبار هندسية حقيقية' : 'VERIFIED DUBAI & MUNICIPAL TEST PACKS'}</span>
                <h3>{isAr ? 'مشاريع جاهزة للاستعراض الفوري' : 'Ready-to-Inspect Engineering Case Studies'}</h3>
                <p>
                  {isAr
                    ? 'افتح أي مشروع مسجل لمعاينة المقارنة ثلاثية الأبعاد، السحب الحمراء ZA-DC-T-120، أو جواز الجاهزية SHA-256.'
                    : 'Jump directly into any saved project to explore 3D subsurface corridors, Dubai ZA-DC-T-120 red-cloud diffs, or SHA-256 passports.'}
                </p>
              </div>
              <div className="gov-skyline-cards">
                {list.slice(0, 3).map(p => (
                  <a key={p.id} href={'#/' + p.id + '/overview'} className="gov-mini-case">
                    <strong>{p.name}</strong>
                    <span>{p.location || p.active_revision_id || (isAr ? 'مشروع هندسي' : 'Engineering pack')}</span>
                  </a>
                ))}
                {!list.length && (
                  <button type="button" className="gov-mini-case" onClick={() => void launchDubaiDemo()}>
                    <strong>{isAr ? 'مساكن الصفا — نموذج دبي' : 'Al Safa Residences — Dubai Demo'}</strong>
                    <span>{isAr ? 'انقر لتحميل المشروع النموذجي الكامل' : 'Click to load the full REV-06 → REV-07 case study'}</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 6. 3-Column Portal Updates & Dubai Rules (Matching What's New / Social Updates) */}
      {!archived && (
        <section id="portal-updates" className="gov-section gov-section-alt">
          <div className="gov-three-col">
            <div className="gov-feed-card">
              <h3>{isAr ? 'أحدث المشاريع والنشاط' : "What's New · Recent Projects"}</h3>
              <div className="gov-feed-body">
                {list.length ? (
                  list.slice(0, 5).map(p => (
                    <a key={p.id} href={'#/' + p.id + '/overview'} className="gov-feed-item">
                      <strong>{p.name}</strong>
                      <span>{p.active_revision_id || (isAr ? 'بانتظار المخطط المرجعي' : 'Awaiting baseline')} · {new Date(p.updated_at).toLocaleDateString()}</span>
                    </a>
                  ))
                ) : (
                  <p className="pl-muted">{isAr ? 'لا توجد مشاريع بعد — أنشئ مشروعاً أو افتح نموذج دبي.' : 'No projects yet — create one or launch the Dubai demo.'}</p>
                )}
              </div>
            </div>

            <div className="gov-feed-card">
              <h3>{isAr ? 'قواعد تراخيص البناء الخمس في دبي' : '5 Dubai Permitting Rules'}</h3>
              <div className="gov-feed-body">
                {DUBAI_RULES.map(r => (
                  <a key={r.code} href={r.url} target="_blank" rel="noreferrer" className="gov-feed-item">
                    <strong>{isAr ? r.titleAr : r.titleEn} <ExternalLink size={11} /></strong>
                    <span>{isAr ? r.descAr : r.descEn}</span>
                  </a>
                ))}
              </div>
            </div>

            <div className="gov-feed-card">
              <h3>{isAr ? 'أدوات جاهزة للاستخدام' : 'Built-In Verification Tools'}</h3>
              <div className="gov-feed-body">
                <div className="gov-feed-item static">
                  <strong><CheckCircle2 size={14} color="#0f6e53" /> {isAr ? 'مساعد بلوت لاين الهندسي (EN / عربي)' : 'Plotline Engineering Copilot (EN / AR)'}</strong>
                  <span>{isAr ? 'محادثة تفاعلية مرتبطة بأدلة المشروع مع دعم محلي وDeepSeek وGroq وGemini Vision.' : 'Grounded project chat with citations — works offline or with DeepSeek, Groq, and Gemini Vision.'}</span>
                </div>
                <div className="gov-feed-item static">
                  <strong><CheckCircle2 size={14} color="#0f6e53" /> {isAr ? 'مُصدّر السحب الحمراء (ZA-DC-T-120)' : 'Dubai Red-Cloud Diff Exporter (ZA-DC-T-120)'}</strong>
                  <span>{isAr ? 'تطويق تلقائي لجميع التعديلات المرئية على مخططات PNG وJPEG وPDF.' : 'Automatically clouds visual changes on PNG, JPEG, and PDF site-plan pairs.'}</span>
                </div>
                <div className="gov-feed-item static">
                  <strong><CheckCircle2 size={14} color="#0f6e53" /> {isAr ? 'حزمة التقديم الموحدة (.zip)' : 'One-Click Pre-Submission Bundle (.zip)'}</strong>
                  <span>{isAr ? 'جواز SHA-256 وقائمة التحقق ومسودات RTA وDEWA ثنائية اللغة في ملف واحد.' : 'SHA-256 Passport, CSV checklist, Red-Cloud PNG, and bilingual RTA/DEWA drafts.'}</span>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 7. Useful Links + Dubai Authority Reference Strip */}
      {!archived && (
        <section id="portal-links" className="gov-section">
          <div className="gov-section-head">
            <h2>{isAr ? 'روابط الجهات والأنظمة المرجعية في دبي' : 'USEFUL LINKS & DUBAI AUTHORITIES'}</h2>
            <p className="pl-muted">
              {isAr ? 'روابط مرجعية رسمية منشورة فقط — ليست بوابة حكومية رسمية.' : 'Published official Dubai permitting references — informational links only.'}
            </p>
          </div>

          <div className="gov-links-grid">
            <ul className="gov-links-list">
              {DUBAI_RULES.map(r => (
                <li key={r.code}>
                  <a href={r.url} target="_blank" rel="noreferrer">
                    {isAr ? r.titleAr : r.titleEn} <ExternalLink size={12} />
                  </a>
                </li>
              ))}
              <li>
                <a href="https://www.dm.gov.ae/" target="_blank" rel="noreferrer">
                  {isAr ? 'كود دبي للتصميم الشامل — إمكانية الوصول' : 'Dubai Universal Design Code (Accessibility Guidance)'} <ExternalLink size={12} />
                </a>
              </li>
              <li>
                <a href="https://rta.ae/wps/portal/rta/ae/home/rta-services/service-details?serviceId=315" target="_blank" rel="noreferrer">
                  {isAr ? 'خدمة شهادة عدم ممانعة التنفيذ — هيئة الطرق (RTA)' : 'RTA Construction NOC Service & Permit Coordination'} <ExternalLink size={12} />
                </a>
              </li>
            </ul>
            <div className="gov-links-art">
              <img src="/portal/portal-permits-illustration.jpg" alt="Dubai permitting architecture" />
            </div>
          </div>

          <div className="gov-authority-strip" aria-label={isAr ? 'شعارات مرجعية' : 'Reference authorities'}>
            {[
              ['DM', isAr ? 'بلدية دبي' : 'Dubai Municipality'],
              ['RTA', isAr ? 'هيئة الطرق' : 'RTA Right-of-Way'],
              ['DEWA', isAr ? 'ديوا للمرافق' : 'DEWA Utilities'],
              ['273/25', isAr ? 'قرار 273/2025' : 'Res. 273 of 2025'],
              ['ZA-DC', isAr ? 'معيار السحب' : 'ZA-DC-T-120'],
              ['2040', isAr ? 'دبي 2040' : 'Dubai 2040'],
            ].map(([code, label]) => (
              <div key={code} className="gov-authority-circle">
                <div className="gov-circle-badge">{code}</div>
                <span>{label}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      <PortalFooter />

      {/* Project Create / Manage Modal (100% preserved functionality) */}
      {editing && (
        <div className="pl-modal-backdrop">
          <form
            className="pl-modal"
            role="dialog"
            aria-label="Project details"
            onSubmit={e => {
              e.preventDefault();
              void update(archived ? 'archived' : 'active');
            }}
          >
            <h2>{editing.id ? (isAr ? 'تفاصيل المشروع' : 'Project details') : (isAr ? 'مشروع جديد' : 'New project')}</h2>
            <label>
              {isAr ? 'اسم المشروع' : 'Project name'}
              <input
                autoFocus
                required
                minLength={2}
                maxLength={120}
                className="pl-input"
                value={editing.name}
                onChange={e => edit({ ...editing, name: e.target.value })}
              />
            </label>
            <label>
              {isAr ? 'الموقع (اختياري)' : 'Location (optional)'}
              <input
                maxLength={120}
                className="pl-input"
                value={editing.location}
                onChange={e => edit({ ...editing, location: e.target.value })}
              />
            </label>
            {err && <p role="alert">{err}</p>}
            {!editing.id && (
              <p className="pl-muted">
                {isAr
                  ? 'ابدأ برفع مخطط هندسي أو أنشئ مشروعاً فارغاً وأضف الملفات لاحقاً.'
                  : 'Start with a drawing or create an empty project and add files later.'}
              </p>
            )}
            <div className="tools">
              {!editing.id && (
                <button
                  className="pl-btn"
                  type="button"
                  disabled={saving || editing.name.trim().length < 2}
                  onClick={() => void update('active', 'workspace')}
                >
                  {isAr ? 'إنشاء وإضافة مخطط' : 'Create and add drawing'}
                </button>
              )}
              <button type="submit" disabled={saving || editing.name.trim().length < 2} className="pl-btn primary">
                {editing.id ? (isAr ? 'حفظ التغييرات' : 'Save changes') : (isAr ? 'إنشاء المشروع' : 'Create project')}
              </button>
              <button type="button" className="pl-btn" onClick={() => { edit(null); error(''); }}>
                {isAr ? 'إلغاء' : 'Cancel'}
              </button>
              {editing.id && (
                <>
                  <button disabled={saving} type="button" className="pl-btn" onClick={() => update(archived ? 'active' : 'archived')}>
                    {archived ? (isAr ? 'استعادة' : 'Restore') : (isAr ? 'أرشفة' : 'Archive')}
                  </button>
                  {archived && (
                    <button disabled={saving} className="pl-btn" type="button" onClick={() => update('deleted')}>
                      {isAr ? 'حذف' : 'Delete'}
                    </button>
                  )}
                </>
              )}
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
