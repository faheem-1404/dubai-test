import { BookOpen, X } from 'lucide-react';
import { useLang } from '../i18n';

const TAB_EXPLAINERS: Record<string, { headline: string; simple: string; why: string }> = {
  projects: {
    headline: 'Your Building Plan Folder',
    simple: 'Think of this as a smart folder for every apartment block or villa project. Click "Open sample project" to see a ready-made example where a driveway moved and broke older paperwork.',
    why: 'Instead of hunting through emails and PDFs, every plan and government letter lives in one place.',
  },
  overview: {
    headline: 'The Big Picture — What Needs Another Look Before Submitting?',
    simple: 'When a developer moves a building’s driveway, old road drawings and utility letters can quietly go out of date. This page gives you one short checklist: what changed, where the proof is, and who needs to check it.',
    why: 'Catching mismatched paperwork before sending it to Dubai Municipality prevents rejections and months of delay.',
  },
  workspace: {
    headline: 'Compare Old vs. New Plans (2D, 3D Site & Utilities & Neighbor Radar)',
    simple: 'Put the old plan and new plan side by side — or open "3D Site & Utilities" to see underground water pipes and power cables under the pavement. Drag the driveway slider to see which spots are clear (green) vs. blocked (red).',
    why: 'Even if someone writes "minor internal change" on the cover note, Plotline spots if the outside driveway actually moved.',
  },
  dna: {
    headline: 'Promises & Conditions From Earlier Approvals',
    simple: 'Earlier letters often say "Approved as long as the driveway stays here." This page lists every rule or condition attached to the project and flags which ones need a fresh check.',
    why: 'A change in one drawing can silently break a promise made in an earlier government approval.',
  },
  impact: {
    headline: 'How the Change Affects People & Public Streets',
    simple: 'Checks five real-world things outside the building: wheelchair paths, pedestrian crossings, underground water pipes (DEWA), 11kV electricity cables (DEWA), and fire-truck emergency lanes.',
    why: 'A driveway crosses public pavement — making sure it does not block wheelchairs, pipes, or fire trucks protects the whole neighborhood.',
  },
  alternatives: {
    headline: 'Smarter Backup Spots for the Driveway',
    simple: 'Instead of just saying "this spot has a conflict," Plotline tests other spots along the road and shows safer locations that avoid underground pipes and crossings.',
    why: 'Saves engineers days of guesswork by showing workable options right away.',
  },
  coordination: {
    headline: 'Checking Government Replies (And Catching Loopholes)',
    simple: 'Upload or test a reply from Roads (RTA) or Utilities (DEWA). If a reply says "only for the old plan" or "provided that...", Plotline blocks closing the issue until a real engineer confirms the fix.',
    why: 'A reply from the roads team clears the roads question — it must NOT accidentally clear an unanswered water or electricity question.',
  },
  memory: {
    headline: 'Full Timeline & Official Dubai Law Links',
    simple: 'Every decision, reopened issue, and official Dubai rulebook link (RTA, DEWA, Dubai Municipality) is saved in order so nothing gets forgotten when teams change.',
    why: 'Creates a clear, honest paper trail for both the developer and government reviewers.',
  },
  report: {
    headline: 'Printable Pre-Submission Passport & Pilot Proof',
    simple: 'Prints one clean summary with a tamper-evident digital fingerprint (SHA-256) showing what is ready and what is still open — plus the 3 proof metrics (missed issues, wrong clears, minutes saved).',
    why: 'Gives Dubai Municipality reviewers a crystal-clear cover sheet before official permit review begins.',
  },
  settings: {
    headline: 'Language, Privacy & Optional AI Model Switch',
    simple: 'Switch the entire interface between English and Arabic (Dubai). By default, Plotline runs 100% locally on your computer — zero drawings leave your device. You can also optionally add a temporary DeepSeek, Groq, or Gemini key.',
    why: 'Supports bilingual Dubai teams while protecting confidential building plans.',
  },
};

const TAB_EXPLAINERS_AR: Record<string, { headline: string; simple: string; why: string }> = {
  projects: {
    headline: 'ملف مخططات المباني الخاص بك',
    simple: 'اعتبر هذه الصفحة مجلداً ذكياً لكل مشروع مبنى أو فيلا. انقر على "فتح مشروع نموذجي (دبي)" لاستكشاف مثال جاهز تحرّك فيه مدخل المركبات فتسبب بتعارض مع الموافقات السابقة.',
    why: 'بدلاً من البحث بين رسائل البريد وملفات PDF المتفرقة، تجتمع كل المخططات وخطابات الجهات الحكومية في مكان واحد.',
  },
  overview: {
    headline: 'الصورة الكاملة — ما الذي يحتاج لمراجعة قبل التقديم؟',
    simple: 'عندما يُحرّك المطوّر مدخل المركبات، قد تصبح مخططات الطرق وشهادات عدم الممانعة القديمة غير مطابقة بصمت. تمنحك هذه الصفحة قائمة مختصرة: ما الذي تغيّر، وأين الدليل، ومن الجهة التي يجب مخاطبتها.',
    why: 'اكتشاف تعارض الأوراق قبل إرسالها إلى بلدية دبي يمنع الرفض وتأخر التصاريح لأشهر.',
  },
  workspace: {
    headline: 'مقارنة المخطط القديم والجديد (ثنائي وثلاثي الأبعاد ورادار الجيران)',
    simple: 'اعرض المخطط القديم والجديد جنباً إلى جنب، أو افتح "الموقع ثلاثي الأبعاد والمرافق" لرؤية أنابيب المياه وكابلات الكهرباء أسفل الرصيف. جرّب تحريك المدخل لمعرفة المواقع الخالية (خضراء) مقابل المتعارضة (حمراء).',
    why: 'حتى لو كتب أحدهم "تعديل داخلي بسيط" في الملاحظة، يكتشف بلوت لاين ما إذا كان المدخل الخارجي قد تحرّك فعلاً.',
  },
  dna: {
    headline: 'الاشتراطات والوعود من الموافقات السابقة',
    simple: 'كثيراً ما تنص الخطابات السابقة على "موافقة مشروطة ببقاء المدخل في هذا الموقع". تعرض هذه الصفحة كل شرط مرتبط بالمشروع وتنبهك إلى البنود التي تحتاج إعادة تقييم.',
    why: 'تعديل في مخطط واحد قد يخلّ بصمت بشرط أساسي في موافقة حكومية سابقة.',
  },
  impact: {
    headline: 'كيف يؤثر التعديل على الناس والشارع العام؟',
    simple: 'يفحص 5 عناصر واقعية خارج المبنى: مسارات أصحاب الهمم، ممرات عبور المشاة، أنابيب المياه (ديوا)، كابلات الكهرباء 11 كيلوفولت (ديوا)، وممر وصول مركبات الطوارئ.',
    why: 'مدخل المركبات يعبر الرصيف العام — والتأكد من عدم إعاقة الكراسي المتحركة أو الأنابيب أو سيارات الإطفاء يحمي الحي بالكامل.',
  },
  alternatives: {
    headline: 'مواقع بديلة أذكى لمدخل المركبات',
    simple: 'بدلاً من الاكتفاء بقول "هذا الموقع فيه تعارض"، يختبر بلوت لاين مواقع أخرى على طول واجهة الطريق ويعرض خيارات آمنة تتجنب الأنابيب وممرات المشاة.',
    why: 'يوفر على المهندسين أياماً من التخمين عبر اقتراح بدائل عملية مباشرة.',
  },
  coordination: {
    headline: 'فحص ردود الجهات الحكومية (وكشف الثغرات)',
    simple: 'ارفع أو اختبر رداً من هيئة الطرق (RTA) أو ديوا (DEWA). إذا كان الرد مشروطاً أو يخص المخطط القديم فقط، يمنع بلوت لاين إغلاق الملاحظة حتى يؤكد المهندس المختص معالجتها.',
    why: 'رد قطاع الطرق يغلق بند الطرق فقط — ولا يجوز أن يغلق بالخطأ بند مياه أو كهرباء لم يتم الرد عليه.',
  },
  memory: {
    headline: 'السجل الزمني الكامل وروابط قوانين دبي الرسمية',
    simple: 'يُحفظ كل قرار هندسي وبند مُعاد فتحه وروابط القوانين الرسمية في دبي (هيئة الطرق، ديوا، بلدية دبي) بترتيب واضح حتى لا يضيع شيء عند تغيّر الفرق.',
    why: 'ينشئ مسار تدقيق شفافاً وموثوقاً للمطوّر ومراجعي الجهات الحكومية.',
  },
  report: {
    headline: 'جواز الجاهزية القابل للطباعة وبطاقة الأداء',
    simple: 'يطبع ملخصاً واحداً واضحاً مزوداً ببصمة رقمية (SHA-256) توضّح ما هو جاهز وما هو مفتوح، مع مؤشرات الأداء الثلاثة (القضايا الفائتة، الإغلاقات الخاطئة، والوقت الموفّر).',
    why: 'يمنح مراجعي بلدية دبي غلاف تدقيق واضحاً قبل بدء الفحص الرسمي لتصريح البناء.',
  },
  settings: {
    headline: 'اللغة، الخصوصية، وخيارات نماذج الذكاء الاصطناعي',
    simple: 'يمكنك تبديل لغة النظام بالكامل بين العربية (دبي) والإنجليزية. يعمل بلوت لاين افتراضياً بشكل محلي 100% على جهازك دون إرسال أي مخططات، مع خيار إضافة مفتاح جلسة لـ DeepSeek أو Groq أو Gemini.',
    why: 'يدعم فرق العمل ثنائية اللغة في دبي مع حماية سرية المخططات الهندسية.',
  },
};

const GLOSSARY: Array<[string, string]> = [
  ['NOC (No Objection Certificate)', 'Official written consent from a Dubai authority (like RTA or DEWA) saying they are okay with the exact work shown on your plans.'],
  ['Right-of-Way', 'The public road, pavement, and underground space outside your private plot used for water pipes, power cables, and sidewalks (regulated by Dubai Admin. Resolution No. 273 of 2025).'],
  ['RTA', 'Roads and Transport Authority — checks driveways, kerb cuts, pavements, and pedestrian crossings connecting to public roads.'],
  ['DEWA', 'Dubai Electricity and Water Authority — protects underground water mains and electricity cables near your construction.'],
  ['Dubai Municipality Single Window', 'Dubai’s shared online system for building permits (including Dubai’s AI permitting system). Plotline checks your pack *before* it goes there.'],
  ['Undeclared Change', 'When a drawing moves something major (like a driveway) even though the engineer’s cover note only mentions a small indoor tweak.'],
  ['3D Site & Subsurface View', 'Shows underground utility corridors beneath the pavement — and honestly warns when a physical depth survey is still missing instead of guessing.'],
  ['SHA-256 Passport', 'A unique digital fingerprint of your entire submission folder so reviewers know nothing was quietly swapped after checking.'],
];

const GLOSSARY_AR: Array<[string, string]> = [
  ['شهادة عدم الممانعة (NOC)', 'موافقة خطية رسمية من جهة حكومية في دبي (مثل هيئة الطرق أو ديوا) تؤكد عدم ممانعتها على الأعمال المحددة في مخططاتك.'],
  ['حرم الطريق (Right-of-Way)', 'الشارع العام والرصيف والمساحة تحت الأرض خارج حدود قسيمتك الخاصة، والتي تضم أنابيب المياه وكابلات الكهرباء (ينظمها القرار الإداري رقم 273 لسنة 2025).'],
  ['هيئة الطرق والمواصلات (RTA)', 'الجهة المسؤولة عن تدقيق مداخل المركبات وقطع الأرصفة وممرات عبور المشاة المتصلة بالطرق العامة.'],
  ['هيئة كهرباء ومياه دبي (DEWA)', 'الجهة المسؤولة عن حماية خطوط المياه الرئيسية وكابلات الكهرباء تحت الأرض المجاورة لمشروعك.'],
  ['النافذة الموحدة لبلدية دبي', 'المنصة الموحدة لتراخيص البناء في دبي (بما في ذلك نظام التراخيص بالذكاء الاصطناعي). يفحص بلوت لاين ملفك قبل إرساله إليها.'],
  ['تعديل غير مُعلن', 'عندما يحرّك المخطط عنصراً جوهرياً مثل مدخل المركبات رغم أن ملاحظة النسخة تذكر تعديلاً داخلياً بسيطاً فقط.'],
  ['العرض ثلاثي الأبعاد والمرافق', 'يعرض مسارات المرافق تحت الرصيف وينبه بوضوح عند غياب مسح العمق الفعلي بدلاً من التخمين.'],
  ['جواز الجاهزية (SHA-256)', 'بصمة رقمية فريدة لكامل ملف التقديم تضمن للمراجعين عدم تبديل أي مستند بعد التدقيق.'],
];

export function PlainEnglishBanner({ tab, onClose }: { tab: string; onClose: () => void }) {
  const { isAr } = useLang();
  const map = isAr ? TAB_EXPLAINERS_AR : TAB_EXPLAINERS;
  const info = map[tab] || map.overview;
  const glossary = isAr ? GLOSSARY_AR : GLOSSARY;

  return (
    <section
      className="pl-card no-print no-translate"
      dir={isAr ? 'rtl' : 'ltr'}
      style={{
        background: '#ffffff',
        border: '1px solid var(--border)',
        padding: '16px 20px',
        marginBottom: 20,
      }}
      aria-label={isAr ? 'الدليل المبسط' : 'Plain English Guide'}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
        <div style={{ flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
            <BookOpen size={16} color="#475569" />
            <span className="pl-muted" style={{ fontSize: 13, fontWeight: 600 }}>
              {isAr ? 'الدليل المبسط بلغة واضحة' : 'Plain-language guide'}
            </span>
          </div>
          <h3 style={{ margin: '2px 0 6px', fontSize: 18 }}>{info.headline}</h3>
          <p style={{ margin: '0 0 6px', color: 'var(--ink)', fontSize: 15 }}>{info.simple}</p>
          <p style={{ margin: 0, color: 'var(--ink-muted)', fontSize: 14 }}>
            <strong>{isAr ? 'لماذا يهم ذلك:' : 'Why it matters:'}</strong> {info.why}
          </p>
          <details style={{ marginTop: 10 }}>
            <summary style={{ cursor: 'pointer', color: 'var(--accent)', fontWeight: 600, fontSize: 14 }}>
              {isAr
                ? 'قاموس مصطلحات تراخيص البناء في دبي (NOC، هيئة الطرق، ديوا، حرم الطريق)'
                : 'Glossary of Dubai permitting terms (NOC, RTA, DEWA, Right-of-Way)'}
            </summary>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 10, marginTop: 10 }}>
              {glossary.map(([term, def]) => (
                <div key={term} style={{ background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 8, padding: '10px 12px' }}>
                  <strong style={{ color: 'var(--ink)', fontSize: 14 }}>{term}</strong>
                  <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--ink-muted)' }}>{def}</p>
                </div>
              ))}
            </div>
          </details>
        </div>
        <button
          type="button"
          className="pl-btn sm"
          aria-label={isAr ? 'إخفاء الدليل المبسط' : 'Hide Simple Guide'}
          onClick={onClose}
          style={{ minHeight: 34, padding: '4px 10px' }}
        >
          <X size={15} /> {isAr ? 'إغلاق' : 'Close'}
        </button>
      </div>
    </section>
  );
}
