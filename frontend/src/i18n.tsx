import React, { createContext, useContext, useEffect, useState } from 'react';

export type Lang = 'en' | 'ar';

interface LangContextValue {
  lang: Lang;
  isAr: boolean;
  setLang: (next: Lang) => void;
  toggleLang: () => void;
}

const LangContext = createContext<LangContextValue>({
  lang: 'en',
  isAr: false,
  setLang: () => {},
  toggleLang: () => {},
});

export function useLang() {
  return useContext(LangContext);
}

/**
 * Exact English -> Modern Standard / Dubai Government Arabic dictionary.
 * Keys are trimmed strings (case-sensitive first, then case-insensitive fallback).
 */
const AR_EXACT: Record<string, string> = {
  // Brand & Navigation
  'Plotline': 'بلوت لاين',
  'Workspace': 'مساحة العمل',
  'Projects': 'المشاريع',
  'Archive': 'الأرشيف',
  'Archived projects': 'المشاريع المؤرشفة',
  'Overview': 'نظرة عامة',
  'Drawings': 'المخططات',
  'Requirements': 'المتطلبات والاشتراطات',
  'Impact analysis': 'تحليل الأثر',
  'Alternatives': 'البدائل التصميمية',
  'Issues': 'القضايا والملاحظات',
  'History': 'السجل والتاريخ',
  'Reports': 'التقارير',
  'Settings': 'الإعدادات',
  'Simple Guide': 'الدليل المبسط',
  'Simple Guide: ON': 'الدليل المبسط: مفعّل',
  'Close': 'إغلاق',
  'Cancel': 'إلغاء',
  'Retry': 'إعادة المحاولة',
  'Reload': 'إعادة التحميل',
  'Save': 'حفظ',
  'Save changes': 'حفظ التغييرات',
  'Restore': 'استعادة',
  'Delete': 'حذف',
  'Open': 'فتح',
  'Manage': 'إدارة',
  'Back': 'رجوع',
  'Confirm': 'تأكيد',

  // Project Library
  'New project': 'مشروع جديد',
  'Open sample project': 'فتح مشروع نموذجي (دبي)',
  'Loading sample…': 'جاري تحميل المشروع النموذجي…',
  'Loading projects…': 'جاري تحميل المشاريع…',
  'Loading project…': 'جاري تحميل المشروع…',
  'No archived projects': 'لا توجد مشاريع مؤرشفة',
  'Create your first project': 'أنشئ مشروعك الأول',
  'Bring your drawings, revisions and review decisions together in one place — or explore the fictional Dubai Al Safa Residences demo pack in one click.':
    'اجمع مخططاتك ومراجعاتك وقرارات التدقيق الهندسي في مكان واحد — أو استكشف مشروع الصفا السكني التجريبي في دبي بنقرة واحدة.',
  'Search by name or location': 'ابحث بالاسم أو الموقع',
  'Recently updated': 'المحدّثة مؤخراً',
  'Name': 'الاسم',
  'List': 'قائمة',
  'Grid': 'شبكة',
  'Awaiting baseline': 'بانتظار المخطط المرجعي',
  'No matching projects.': 'لا توجد مشاريع مطابقة.',
  'Project details': 'تفاصيل المشروع',
  'Project name': 'اسم المشروع',
  'Location (optional)': 'الموقع (اختياري)',
  'Start with a drawing or create an empty project and add files later.':
    'ابدأ برفع مخطط هندسي أو أنشئ مشروعاً فارغاً وأضف الملفات لاحقاً.',
  'Create and add drawing': 'إنشاء وإضافة مخطط',
  'Create project': 'إنشاء المشروع',

  // Ask Plotline & Review
  'Ask Plotline': 'اسأل بلوت لاين',
  'Ask about the active revision': 'اسأل عن النسخة النشطة للمخطط',
  'Run this review with': 'تشغيل المراجعة باستخدام',
  'Local checks': 'فحص محلي (بدون إنترنت)',
  'Local checks only': 'فحص محلي فقط',
  'Local checks only. No project data leaves this device.':
    'فحص محلي فقط. لا تغادر أي بيانات للمشروع هذا الجهاز.',
  'Use local Ollama': 'استخدام Ollama المحلي',
  'Run review': 'تشغيل المراجعة',
  'Cancel review': 'إلغاء المراجعة',
  'Review steps': 'خطوات المراجعة',
  'Inspect drawings': 'فحص المخططات',
  'Review drawings': 'مراجعة المخططات',

  // Settings
  'Analysis settings': 'إعدادات التحليل واللغة',
  'Language': 'اللغة',
  'Display language': 'لغة العرض',
  'Interface language': 'لغة الواجهة',
  'Choose English or Arabic (UAE / Dubai) for the entire workspace. Switching to Arabic enables right-to-left (RTL) layout.':
    'اختر اللغة الإنجليزية أو العربية (الإمارات / دبي) لكامل مساحة العمل. التبديل إلى العربية يفعّل اتجاه العرض من اليمين إلى اليسار.',
  'English': 'English (الإنجليزية)',
  'Arabic (Dubai)': 'العربية (دبي)',
  'Geometry comparisons, utility overlap checks, and resolution rules run locally by default. Optional cloud models (DeepSeek, Groq, Gemini) are selected per review in Ask Plotline.':
    'تعمل مقارنات الهندسة وفحوصات تداخل المرافق وقواعد الاعتماد محلياً بشكل افتراضي. يمكن اختيار نماذج الذكاء الاصطناعي السحابية (DeepSeek أو Groq أو Gemini) لكل مراجعة من خلال "اسأل بلوت لاين".',
  'Model provider keys (session only)': 'مفاتيح مزودي الذكاء الاصطناعي (للجلسة الحالية فقط)',
  'Held in memory only — never written to disk. Cleared when the server stops or when you click Clear.':
    'تُحفظ في الذاكرة المؤقتة فقط ولا تُكتب على القرص أبداً. تُمسح فور إيقاف الخادم أو عند النقر على مسح.',
  'Provider': 'المزود',
  'API key': 'مفتاح API',
  'Model': 'النموذج',
  'Save key': 'حفظ المفتاح',
  'Ready': 'جاهز',
  'Not set': 'غير مضبوط',

  // Overview & Dubai Hub
  'Submission workflow': 'مسار تقديم تصريح البناء',
  'Dubai AI permitting reference': 'مرجع نظام دبي للتراخيص بالذكاء الاصطناعي',
  'Stage 1 · Current step': 'المرحلة 1 · الخطوة الحالية',
  'Pre-submission review': 'التدقيق قبل التقديم',
  'Checks drawing revisions, stale NOCs, and missing utility surveys before submission.':
    'يفحص تعديلات المخططات وشهادات عدم الممانعة القديمة ومسوحات المرافق المفقودة قبل التقديم.',
  'Stage 2 · Aligned': 'المرحلة 2 · متوافق',
  'RTA & DEWA coordination': 'التنسيق مع هيئة الطرق والمواصلات وديوا',
  'Road replies clear road items only after confirmation; utility items stay open until answered.':
    'ردود الطرق تغلق بنود الطرق فقط بعد التأكيد؛ بينما تبقى بنود المرافق مفتوحة حتى ورود الرد.',
  'Stage 3 · Downstream intake': 'المرحلة 3 · الاستلام الرسمي',
  'Dubai Municipality Single Window': 'النافذة الموحدة لتراخيص البناء — بلدية دبي',
  'Receives a consistent document pack with a SHA-256 readiness summary.':
    'تستلم ملف تقديم متناسق ومرفق بملخص جاهزية موثق ببصمة SHA-256.',
  'Pre-submission checklist': 'قائمة التحقق قبل التقديم',
  'Issues & replies': 'القضايا والردود',
  'What Changed / Flagged': 'ما تغيّر / الملاحظة المرصودة',
  'Exact Page Evidence': 'الدليل الدقيق والصفحة',
  'Whom to Ask': 'الجهة المختصة للمراجعة',
  'Check': 'فحص',
  'Open items': 'بنود مفتوحة',
  'open': 'مفتوحة',
  'confirmed': 'مؤكدة',
  'confirmed.': 'مؤكدة.',
  'Items to verify for': 'البنود المطلوب التحقق منها للنسخة',
  'No open checklist items on this revision yet. Switch to a revised plan (e.g. REV-07) or upload a revision in Drawings.':
    'لا توجد بنود مفتوحة في قائمة التحقق لهذه النسخة حالياً. انتقل إلى مخطط معدّل (مثل REV-07) أو ارفع نسخة جديدة من قسم المخططات.',
  'Dubai regulatory checkpoints': 'نقاط التحقق التنظيمية في دبي',
  'Reference mapping to published Dubai permitting guidance. Final applicability is decided by the relevant authority.':
    'ربط مرجعي بإرشادات التراخيص المنشورة في دبي. القرار النهائي بالانطباق يعود للجهة المختصة.',
  'Tracked': 'قيد التتبع',
  'Review needed': 'يتطلب مراجعة',
  'Reference': 'مرجع',
  'Rule 1': 'القاعدة 1',
  'Rule 2': 'القاعدة 2',
  'Rule 3': 'القاعدة 3',
  'Rule 4': 'القاعدة 4',
  'Rule 5': 'القاعدة 5',
  'Building permit covers the exact submitted plans': 'تصريح البناء يغطي المخططات المقدمة تحديداً',
  'Active revision is tracked against baseline; verify all attachments match before submission.':
    'تتم مقارنة النسخة النشطة بالمخطط المرجعي؛ تأكد من تطابق جميع المرفقات قبل التقديم.',
  'Right-of-way protects public road, pavement & pipes': 'حرم الطريق يحمي الشارع العام والرصيف والأنابيب',
  'Driveway movement crosses a new stretch of public pavement/right-of-way outside the private plot.':
    'تحريك المدخل يعبر جزءاً جديداً من الرصيف العام أو حرم الطريق خارج حدود القسيمة الخاصة.',
  'An NOC is official consent only for the specific work it covers': 'شهادة عدم الممانعة تغطي الأعمال المحددة فيها فقط',
  'Check whether your revised road interface still matches the drawings listed on the RTA NOC.':
    'تحقق مما إذا كانت واجهة الطريق المعدلة لا تزال تطابق المخططات المذكورة في شهادة هيئة الطرق والمواصلات.',
  'Utility provider must be checked when pipes or cables are nearby': 'يجب مراجعة مزود المرافق عند قرب الأنابيب أو الكابلات',
  'Verify whether power or water infrastructure sits beneath or next to the revised entrance.':
    'تحقق مما إذا كانت تمديدات الكهرباء أو المياه تقع أسفل أو بجوار المدخل المعدل.',
  'Ask whether old paperwork still covers the new plan': 'تأكد مما إذا كانت الموافقات السابقة لا تزال تغطي المخطط الجديد',
  'No open stale references on the active revision. Only the authority decides final applicability.':
    'لا توجد مراجع قديمة مفتوحة في النسخة النشطة. الجهة المختصة وحدها تقرر صلاحية الموافقة.',
  'Check an older NOC or letter': 'فحص شهادة عدم ممانعة أو خطاب قديم',
  'Load sample DEWA letter': 'تحميل خطاب ديوا تجريبي',
  'Upload NOC / Letter PDF': 'رفع ملف PDF للشهادة أو الخطاب',
  'or paste letter / email text below:': 'أو الصق نص الخطاب أو البريد الإلكتروني أدناه:',
  'Paste any RTA / DEWA letter or email text referencing a drawing number or revision...':
    'الصق أي خطاب أو بريد من هيئة الطرق (RTA) أو ديوا (DEWA) يشير إلى رقم مخطط أو نسخة…',
  'Scan for Stale References': 'فحص المراجع القديمة',
  'Review queue': 'ملخص المراجعة',
  'Revisions': 'النسخ',
  'Detected changes': 'التغييرات المكتشفة',
  'Engineering tasks': 'المهام الهندسية',
  'Findings': 'الملاحظات',
  'Recent activity': 'النشاط الأخير',

  // Drawings & 3D & Neighbor Radar
  'Drawing viewer · PDF, PNG or JPEG': 'عارض المخططات · PDF أو PNG أو JPEG',
  'Save two pages to analyse visible changes. Use the geometry importer below for engineering checks.':
    'احفظ صفحتين لتحليل التغييرات المرئية، واستخدم مستورد الهندسة أدناه للفحوصات الهندسية.',
  'Page': 'الصفحة',
  'Save sheet': 'حفظ اللوحة',
  'Baseline drawing': 'المخطط المرجعي',
  'This project has no established baseline. Upload and validate a baseline before comparing revisions.':
    'لا يوجد مخطط مرجعي معتمد لهذا المشروع بعد. ارفع مخططاً مرجعياً وتحقّق منه قبل مقارنة النسخ.',
  'Drawing Ingestion & Revision Upload': 'استيراد المخططات ورفع النسخ',
  'Vector PDF': 'ملف PDF متجهي',
  'Geometry JSON': 'بيانات هندسية JSON',
  'Revision code': 'رمز النسخة',
  'Stated revision description': 'وصف التعديل المعلن',
  'Upload supported vector engineering PDF': 'رفع ملف PDF هندسي متجهي مدعوم',
  'PDF page': 'صفحة PDF',
  'Manual plot width (m, optional)': 'عرض القسيمة اليدوي (متر، اختياري)',
  'Scale pt/m (optional)': 'المقياس نقطة/متر (اختياري)',
  'Extract Vector Geometry': 'استخراج الهندسة المتجهية',
  'Save as Draft': 'حفظ كمسودة',
  'Confirm & Save Revision': 'تأكيد وحفظ النسخة',
  'Site plan · Geometry in metres': 'مخطط الموقع · الأبعاد بالمتر',
  '2D Plan': 'مخطط ثنائي الأبعاد',
  '3D Site & Utilities': 'الموقع ثلاثي الأبعاد والمرافق',
  'Neighbor Radar': 'رادار القسائم المجاورة',
  'Compare': 'مقارنة',
  'Current': 'الحالي',
  'Baseline': 'المرجعي',
  'Current driveway': 'المدخل الحالي',
  'Water': 'المياه',
  'Pedestrian / accessible': 'المشاة / ذوو الهمم',
  'Electrical': 'الكهرباء',
  '2D overlap': 'تداخل ثنائي الأبعاد',
  '2D supplied geometry · subsurface clearance unverified':
    'هندسة ثنائية الأبعاد مقدمة · الخلوص تحت السطحي غير متحقق منه',
  'Building footprint': 'مسطح البناء',
  'Emergency corridor': 'ممر الطوارئ',
  'Accessible route': 'مسار أصحاب الهمم',
  'Subsurface On': 'إظهار المرافق تحت الأرض',
  'Subsurface Off': 'إخفاء المرافق تحت الأرض',
  'Reset View': 'إعادة ضبط المنظور',
  'Move to clear zone': 'نقل إلى منطقة خالية',
  'Road-frontage conflict strip': 'شريط تداخل واجهة الطريق',
  'Shared right-of-way radar': 'رادار حرم الطريق المشترك',

  // Requirements (Approval DNA)
  'Approval DNA': 'سجل الاشتراطات والموافقات',
  'Requirements & Approvals': 'المتطلبات والموافقات',
  'Condition checks': 'فحص الاشتراطات والموافقات',
  'Derived from real project records': 'مستخلصة من سجلات المشروع الفعلية',
  'Historical decision': 'القرار التاريخي',
  'Condition / property': 'الاشتراط / الخاصية',
  'Current element': 'العنصر الحالي',
  'Public consequence': 'الأثر العام',
  'Source:': 'المصدر:',
  'Required action:': 'الإجراء المطلوب:',
  'View PDF': 'عرض PDF',
  'Inspect PDF': 'فحص PDF',
  'geometric inconsistency': 'تعارض هندسي',
  'Geometric inconsistency': 'تعارض هندسي',
  'potential impact review required': 'يتطلب مراجعة الأثر المحتمل',
  'insufficient evidence': 'الأدلة غير كافية',
  'no identified issue': 'لا توجد ملاحظات مرصودة',
  'supported by available evidence': 'مدعوم بالأدلة المتاحة',
  'requires reassessment': 'يتطلب إعادة تقييم',
  'Condition': 'الاشتراط',
  'Documented Requirement': 'المتطلب الموثق',
  'Expected': 'المتوقع',
  'Observed': 'المرصود',
  'Verification / Status': 'التحقق / الحالة',
  'Actions': 'الإجراءات',
  'Previous:': 'السابق:',
  'Current:': 'الحالي:',
  'Discipline:': 'التخصص:',
  'Drawing': 'المخطط',
  'Referenced': 'المرجع',
  'Action': 'إجراء',
  'Reject': 'رفض',
  'verified': 'مؤكد',
  'rejected': 'مرفوض',
  'pending_review': 'قيد المراجعة',
  'Add requirement': 'إضافة متطلب',
  'Add issue': 'إضافة قضية',
  'Reassessment required': 'يتطلب إعادة تقييم',
  'Supported': 'مدعوم ومستوفى',
  'Stale supporting documents': 'مستندات داعمة قديمة',
  'Supporting evidence': 'الأدلة الداعمة',

  // Impact Analysis
  'Public infrastructure and accessibility': 'البنية التحتية العامة وإمكانية الوصول',
  'Pedestrian Connectivity': 'اتصال مسارات المشاة',
  'Accessibility (Step-Free Route)': 'إمكانية الوصول (مسار خالٍ من العوائق)',
  'Public Utilities Protection': 'حماية المرافق العامة',
  'Emergency Access Corridor': 'ممر وصول مركبات الطوارئ',
  'Sustainability & Avoidable Rework Proxies': 'مؤشرات الاستدامة وتجنب إعادة العمل',
  'Evidence gaps': 'فجوات الأدلة الهندسية',
  'Community Impact': 'الأثر المجتمعي والحضري',

  // Alternatives
  'Design alternatives': 'البدائل التصميمية',
  'Save a verified proposal as a draft, then review it in Drawings before promotion.':
    'احفظ المقترح المعتمد كمسودة، ثم راجعه في قسم المخططات قبل ترقيته كنسخة نشطة.',
  'Natural language modification request': 'طلب تعديل باللغة الطبيعية',
  'Find a clear driveway position': 'ابحث عن موقع خالٍ لمدخل المركبات',
  'Find a less disruptive driveway configuration': 'إيجاد موقع أقل تأثيراً لمدخل المركبات',
  'Restore Baseline': 'استعادة المخطط المرجعي',
  'Run': 'تشغيل',
  'Ranked Candidates': 'البدائل المرشحة المرتّبة',
  'Feasible': 'قابل للتنفيذ',
  'Isolated scenario': 'سيناريو معزول',
  'Incomplete constraint geometry': 'هندسة القيود غير مكتملة',
  'Promote as Draft': 'حفظ كمسودة',

  // Issues & Coordination
  'Engineering follow-up': 'المتابعة الهندسية والتنسيق',
  'External communications remain drafts. Findings are never closed automatically — backend eligibility verification and explicit engineer confirmation are required.':
    'تبقى المراسلات الخارجية كمسودات. لا تُغلق الملاحظات تلقائياً أبداً — إذ يشترط التحقق من الأهلية وتأكيد المهندس المختص.',
  'Record a response': 'تسجيل رد الجهة المختصة',
  'Eligibility checked': 'تم فحص الأهلية',
  'Paste an authority response or load a sample below to check whether it satisfies resolution criteria.':
    'الصق رد الجهة المختصة أو حمّل نموذجاً أدناه للتحقق مما إذا كان يستوفي شروط الإغلاق.',
  'Clean Authority Reply (Eligible)': 'رد رسمي سليم (مؤهل للإغلاق)',
  'Conditional ("provided that...")': 'رد مشروط ("بشرط أن…")',
  'Stale / Limited Scope ("for landscaping only")': 'نطاق قديم أو محدود ("للتشجير فقط")',
  'Rescinded / Withdrawn': 'مُلغى / مسحوب',
  'Evaluate & save response': 'تقييم وحفظ الرد',
  'Bilingual Authority Clarification Draft (EN / العربية)': 'مسودة استيضاح ثنائية اللغة للجهة المختصة (EN / العربية)',
  'Side-by-side': 'جنباً إلى جنب',
  'Copy draft': 'نسخ المسودة',
  'Copied': 'تم النسخ',
  'Use explicit documented Engineer Override (audited separately from evidence-backed resolution)':
    'استخدام تجاوز هندسي موثق صراحةً (يُدقَّق بشكل منفصل عن الإغلاق المدعوم بالأدلة)',
  'I reviewed the supporting evidence and confirm this decision. This is not an official authority approval.':
    'لقد راجعت الأدلة الداعمة وأؤكد هذا القرار. هذا الإجراء لا يمثل موافقة رسمية من الجهة الحكومية.',
  'Confirm Resolution': 'تأكيد الإغلاق',
  'Reopen Finding': 'إعادة فتح الملاحظة',
  'Internal Coordination Tasks': 'مهام التنسيق الداخلي',
  'Task': 'المهمة',
  'Discipline': 'التخصص',
  'Status': 'الحالة',
  'Draft Clarification Request (Not Sent)': 'مسودة طلب استيضاح (غير مرسلة)',
  'No coordination tasks yet. Run a review to identify tasks.':
    'لا توجد مهام تنسيق بعد. شغّل المراجعة لتحديد المهام المطلوبة.',

  // History & Memory
  'Project activity': 'سجل نشاط المشروع',
  'Linked evidence': 'الأدلة المرتبطة',
  'Historical decisions are preserved across all revisions; undocumented rationales are reported honestly.':
    'تُحفظ القرارات الهندسية التاريخية عبر جميع النسخ؛ وتُعرض المسوغات غير الموثقة بشفافية تامة.',
  'Nodes': 'العقد',
  'Edges': 'الروابط',
  'Graph Provenance Queries': 'استعلامات تتبع الأدلة',
  'Documents referencing driveway': 'المستندات التي تشير إلى المدخل',
  'Decisions depending on driveway': 'القرارات المعتمدة على المدخل',
  'Superseded documents': 'المستندات المستبدلة',
  'Decision': 'القرار',
  'Summary': 'الملخص',
  'Documented Rationale': 'المسوّغ الموثق',
  'Undocumented in available records': 'غير موثق في السجلات المتاحة',
  'Dubai Regulatory Reference Registry': 'سجل المراجع التنظيمية في دبي',
  'Metadata only · Offline': 'بيانات مرجعية فقط · دون اتصال',
  'Issuing Org': 'الجهة المصدرة',
  'Title': 'العنوان',
  'Scope': 'النطاق',
  'Link': 'الرابط',
  'Portal': 'البوابة الرسمية',
  'Offline metadata registry. Live retrieval requires network access to official portals. Plotline never invents legal provisions.':
    'سجل مراجع محلي دون اتصال. يتطلب الاستعلام المباشر اتصالاً بالبوابات الرسمية. بلوت لاين لا يختلق أي نصوص قانونية.',

  // Reports & Passport
  'Print / Save PDF': 'طباعة / حفظ PDF',
  'Review scorecard': 'بطاقة أداء المراجعة',
  'Synthetic Walkthrough': 'تجربة محاكاة تجريبية',
  'Important Issues Missed': 'القضايا المهمة الفائتة',
  'Issues Incorrectly Cleared': 'القضايا المغلقة بالخطأ',
  'Minutes to Review': 'مدة المراجعة (بالدقائق)',
  'Recorded review minutes:': 'دقائق المراجعة المسجلة:',
  'Update Scorecard': 'تحديث البطاقة',
  'Plotline / Engineering review': 'بلوت لاين / تقرير المراجعة الهندسية',
  'Preliminary engineering review requiring professional confirmation.':
    'مراجعة هندسية أولية تتطلب تأكيداً مهنياً من المهندس المختص.',
  'Export issues CSV': 'تصدير القضايا CSV',
  'Export review JSON': 'تصدير التقرير JSON',
  'Revision comparison': 'مقارنة النسخ',
  'Source drawings': 'المخططات المصدرية',
  'Conditions and findings': 'الاشتراطات والملاحظات',
  'No engineering findings recorded for this revision.': 'لا توجد ملاحظات هندسية مسجلة لهذه النسخة.',
  'Investigation': 'التحقيق الهندسي',
  'Human review and decision history': 'سجل المراجعة البشرية والقرارات',
  'Review limitations': 'حدود ونطاق المراجعة',
  'Findings relate to supplied evidence and configured engineering assumptions. Absence of a detected conflict does not establish compliance. Human engineering review is required before any consequential action.':
    'تستند الملاحظات إلى الأدلة المقدمة والافتراضات الهندسية المضبوطة. عدم رصد تعارض لا يعني استيفاء المتطلبات التنظيمية، وتبقى المراجعة الهندسية البشرية إلزامية قبل أي إجراء.',
  'Unable to display this view': 'تعذّر عرض هذه الصفحة',
};

const AR_EXACT_LOWER: Record<string, string> = Object.fromEntries(
  Object.entries(AR_EXACT).map(([k, v]) => [k.toLowerCase(), v])
);

const AR_PATTERNS: Array<[RegExp, (...args: string[]) => string]> = [
  [/^Configured:\s*(.+)$/i, (_, list) => `مفعّل: ${list}`],
  [/^Clear\s+(DeepSeek|Groq|Gemini)$/i, (_, p) => `مسح مفتاح ${p}`],
  [/^(DeepSeek|Groq|Gemini)\s*\(configure in Settings\)$/i, (_, p) => `${p} (اضبطه في الإعدادات)`],
  [/^Shares your question and extracted project text with (.+) for this review only \(up to six requests\)\.$/i,
    (_, p) => `يشارك سؤالك والنصوص المستخرجة من المشروع مع ${p} لهذه المراجعة فقط (بحد أقصى 6 طلبات).`],
  [/^Verifies whether a supporting letter or email still cites an older revision instead of (.+)\.$/i,
    (_, rev) => `يتحقق مما إذا كان الخطاب أو البريد الداعم لا يزال يشير إلى نسخة أقدم بدلاً من ${rev}.`],
  [/^Stage 2 · (\d+) open item\(s\)$/i, (_, n) => `المرحلة 2 · ${n} بنود مفتوحة`],
  [/^Stage 2 · Aligned$/i, () => 'المرحلة 2 · متوافق'],
  [/^— (\d+) open, (\d+) confirmed\.$/i, (_, o, c) => `— ${o} مفتوحة، ${c} مؤكدة.`],
  [/^Items to verify for (.+) — (\d+) open, (\d+) confirmed\.$/i,
    (_, rev, open, conf) => `البنود المطلوب التحقق منها للنسخة ${rev} — ${open} مفتوحة، ${conf} مؤكدة.`],
  [/^Layers \((\d+)\)$/i, (_, n) => `الطبقات (${n})`],
  [/^Missing or invalid:\s*(.+?)\.\s*No substitute geometry shown\.$/i,
    (_, items) => `طبقات مفقودة أو غير صالحة: ${items}. لا توجد هندسة بديلة معروضة.`],
  [/^An overlap of ([0-9.]+) m² was detected between the driveway and water corridor in the supplied 2D geometry \((.+?)\)\.\s*Vertical separation remains unverified\.$/i,
    (_, area, rev) => `تم رصد تداخل بمساحة ${area} م² بين مدخل المركبات وممر أنابيب المياه في المخطط ثنائي الأبعاد (${rev}). الفصل الرأسي والعمق غير متحقق منهما.`],
  [/^Required engineering evidence is incomplete for (.+?); affected conclusions cannot be finalised\.$/i,
    (_, rev) => `الأدلة الهندسية المطلوبة غير مكتملة للنسخة ${rev}؛ لا يمكن حسم الاستنتاجات المتأثرة.`],
  [/^STALE REFERENCE DETECTED \((\d+) outdated citation(?:s)?\)$/i,
    (_, n) => `تم رصد مرجع قديم (${n} إشارة غير محدثة)`],
  [/^Prepared (.+)$/i, (_, d) => `تاريخ الإعداد: ${d}`],
  [/^vs\.\s*(\d+)\s*min manual \((.+?)× faster\)$/i,
    (_, m, f) => `مقارنة بـ ${m} دقيقة يدوياً (أسرع بـ ${f}×)`],
  [/^(\d+) review events$/i, (_, n) => `${n} خطوة مراجعة`],
  [/^completed · (\d+) review events$/i, (_, n) => `مكتمل · ${n} خطوة مراجعة`],
  [/^Requested centre X \(m\):\s*(.+)$/i, (_, x) => `المحور X المطلوب (م): ${x}`],
  [/^Driveway width \(m\):\s*(.+)$/i, (_, w) => `عرض المدخل (م): ${w}`],
  [/^Ranked Candidates \((\d+) feasible of (\d+)\)$/i,
    (_, f, t) => `البدائل المرشحة (${f} قابل للتنفيذ من أصل ${t})`],
  [/^Internal Coordination Tasks \((\d+)\)$/i, (_, n) => `مهام التنسيق الداخلي (${n})`],
  [/^Evidence-Linked Dependency Paths \((\d+)\)$/i, (_, n) => `مسارات التبعية المرتبطة بالأدلة (${n})`],
  [/^Documented & Extracted Conditions \((\d+)\)$/i, (_, n) => `الاشتراطات الموثقة والمستخرجة (${n})`],
  [/^Active & Reopened Findings \((\d+)\)$/i, (_, n) => `الملاحظات النشطة والمعاد فتحها (${n})`],
  [/^Supporting Documents Referencing Earlier Revisions \((\d+)\)$/i, (_, n) => `المستندات الداعمة التي تشير إلى نسخ سابقة (${n})`],
  [/^Historical Engineering Decisions \((\d+)\)$/i, (_, n) => `القرارات الهندسية التاريخية (${n})`],
  [/^PLOT BOUNDARY · (.+)$/i, (_, dim) => `حدود القسيمة · ${dim}`],
  [/^Page (\d+)\/(\d+) · (\d+) vector object\(s\)$/i,
    (_, p, t, c) => `صفحة ${p}/${t} · ${c} عنصر متجهي`],
  [/^Extracted (\d+) element\(s\) via (.+)\.$/i,
    (_, n, m) => `تم استخراج ${n} عنصر عبر ${m}.`],
  [/^Source p\.(\d+)$/i, (_, p) => `المصدر ص.${p}`],
];

const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'CODE', 'PRE', 'TEXTAREA', 'INPUT']);

function translateText(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > 500) return null;
  // Skip pure numbers, hashes, coordinates, revision codes, or already-Arabic text
  if (/^[\d\s.,:%+\-–—/×()[\]m²]+$/i.test(trimmed)) return null;
  if (/^[0-9a-f]{12,}$/i.test(trimmed)) return null;
  if (/[\u0600-\u06FF]/.test(trimmed)) return null;

  const exact = AR_EXACT[trimmed] || AR_EXACT_LOWER[trimmed.toLowerCase()];
  if (exact) {
    const leading = raw.match(/^\s*/)?.[0] ?? '';
    const trailing = raw.match(/\s*$/)?.[0] ?? '';
    return leading + exact + trailing;
  }

  for (const [regex, replacer] of AR_PATTERNS) {
    const match = trimmed.match(regex);
    if (match) {
      const leading = raw.match(/^\s*/)?.[0] ?? '';
      const trailing = raw.match(/\s*$/)?.[0] ?? '';
      return leading + replacer(...match) + trailing;
    }
  }
  return null;
}

const originalTextMap = new WeakMap<Text, string>();
const originalAttrMap = new WeakMap<Element, Record<string, string>>();
const translatedNodes = new Set<Text>();
const translatedElements = new Set<Element>();

function applyArabicToNode(root: Node) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  let current: Node | null = walker.currentNode;
  while (current) {
    if (current.nodeType === Node.TEXT_NODE) {
      const textNode = current as Text;
      const parent = textNode.parentElement;
      if (parent && !SKIP_TAGS.has(parent.tagName) && !parent.closest('.no-translate, .pl-mono')) {
        const currentVal = textNode.nodeValue || '';
        const source = originalTextMap.get(textNode) ?? currentVal;
        // If React updated the text node to a new English string, refresh our original source
        if (originalTextMap.has(textNode) && currentVal !== source && !/[\u0600-\u06FF]/.test(currentVal)) {
          originalTextMap.set(textNode, currentVal);
        }
        const effectiveSource = originalTextMap.get(textNode) ?? currentVal;
        const translated = translateText(effectiveSource);
        if (translated && translated !== currentVal) {
          if (!originalTextMap.has(textNode)) {
            originalTextMap.set(textNode, effectiveSource);
          }
          translatedNodes.add(textNode);
          textNode.nodeValue = translated;
        }
      }
    } else if (current.nodeType === Node.ELEMENT_NODE) {
      const el = current as Element;
      if (!SKIP_TAGS.has(el.tagName) || el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
        for (const attr of ['placeholder', 'title'] as const) {
          const val = el.getAttribute(attr);
          if (val) {
            const saved = originalAttrMap.get(el) || {};
            const source = saved[attr] ?? val;
            const translated = translateText(source);
            if (translated && translated !== val) {
              saved[attr] = source;
              originalAttrMap.set(el, saved);
              translatedElements.add(el);
              el.setAttribute(attr, translated);
            }
          }
        }
      }
    }
    current = walker.nextNode();
  }
}

function restoreEnglishAll() {
  for (const textNode of translatedNodes) {
    const orig = originalTextMap.get(textNode);
    if (orig !== undefined && textNode.isConnected) {
      textNode.nodeValue = orig;
    }
    originalTextMap.delete(textNode);
  }
  translatedNodes.clear();

  for (const el of translatedElements) {
    const saved = originalAttrMap.get(el);
    if (saved && el.isConnected) {
      for (const [attr, orig] of Object.entries(saved)) {
        el.setAttribute(attr, orig);
      }
    }
    originalAttrMap.delete(el);
  }
  translatedElements.clear();
}

export function LangProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => {
    try {
      return localStorage.getItem('plotline.lang') === 'ar' ? 'ar' : 'en';
    } catch {
      return 'en';
    }
  });

  const setLang = (next: Lang) => {
    setLangState(next);
    try {
      localStorage.setItem('plotline.lang', next);
    } catch {
      // ignore storage errors
    }
  };

  const toggleLang = () => setLang(lang === 'ar' ? 'en' : 'ar');

  useEffect(() => {
    document.documentElement.lang = lang === 'ar' ? 'ar-AE' : 'en';
    document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr';

    const root = document.getElementById('root');
    if (!root) return;

    if (lang !== 'ar') {
      restoreEnglishAll();
      return;
    }

    let rafId = 0;
    const run = () => {
      rafId = 0;
      applyArabicToNode(root);
    };
    run();

    const observer = new MutationObserver(() => {
      if (!rafId) {
        rafId = window.requestAnimationFrame(run);
      }
    });
    observer.observe(root, { childList: true, subtree: true, characterData: true });

    return () => {
      observer.disconnect();
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [lang]);

  return (
    <LangContext.Provider value={{ lang, isAr: lang === 'ar', setLang, toggleLang }}>
      {children}
    </LangContext.Provider>
  );
}
