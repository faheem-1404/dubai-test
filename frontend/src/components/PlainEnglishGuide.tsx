import { BookOpen, X } from 'lucide-react';

const TAB_EXPLAINERS: Record<string, { headline: string; simple: string; why: string }> = {
  projects: {
    headline: 'Your Building Plan Folder',
    simple: 'Think of this as a smart folder for every apartment block or villa project. Click "Launch Dubai Demo" to see a ready-made example where a driveway moved and broke older paperwork.',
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
    headline: 'Privacy & Optional AI Model Switch',
    simple: 'By default, Plotline runs 100% locally on your computer — zero drawings leave your device. Here you can optionally add a temporary DeepSeek, Groq, or Gemini key for AI-assisted summaries.',
    why: 'Protects confidential building plans while letting teams choose their preferred AI engine.',
  },
};

const GLOSSARY = [
  ['NOC (No Objection Certificate)', 'Official written consent from a Dubai authority (like RTA or DEWA) saying they are okay with the exact work shown on your plans.'],
  ['Right-of-Way', 'The public road, pavement, and underground space outside your private plot used for water pipes, power cables, and sidewalks (regulated by Dubai Admin. Resolution No. 273 of 2025).'],
  ['RTA', 'Roads and Transport Authority — checks driveways, kerb cuts, pavements, and pedestrian crossings connecting to public roads.'],
  ['DEWA', 'Dubai Electricity and Water Authority — protects underground water mains and electricity cables near your construction.'],
  ['Dubai Municipality Single Window', 'Dubai’s shared online system for building permits (including Dubai’s AI permitting system). Plotline checks your pack *before* it goes there.'],
  ['Undeclared Change', 'When a drawing moves something major (like a driveway) even though the engineer’s cover note only mentions a small indoor tweak.'],
  ['3D Site & Subsurface View', 'Shows underground utility corridors beneath the pavement — and honestly warns when a physical depth survey is still missing instead of guessing.'],
  ['SHA-256 Passport', 'A unique digital fingerprint of your entire submission folder so reviewers know nothing was quietly swapped after checking.'],
];

export function PlainEnglishBanner({ tab, onClose }: { tab: string; onClose: () => void }) {
  const info = TAB_EXPLAINERS[tab] || TAB_EXPLAINERS.overview;
  return (
    <section
      className="pl-card no-print"
      style={{
        background: '#ffffff',
        border: '1px solid var(--border)',
        padding: '16px 20px',
        marginBottom: 20,
      }}
      aria-label="Plain English Guide"
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
        <div style={{ flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
            <BookOpen size={16} color="#475569" />
            <span className="pl-muted" style={{ fontSize: 13, fontWeight: 600 }}>Plain-language guide</span>
          </div>
          <h3 style={{ margin: '2px 0 6px', fontSize: 18 }}>{info.headline}</h3>
          <p style={{ margin: '0 0 6px', color: 'var(--ink)', fontSize: 15 }}>{info.simple}</p>
          <p style={{ margin: 0, color: 'var(--ink-muted)', fontSize: 14 }}><strong>Why it matters:</strong> {info.why}</p>
          <details style={{ marginTop: 10 }}>
            <summary style={{ cursor: 'pointer', color: 'var(--accent)', fontWeight: 600, fontSize: 14 }}>
              Glossary of Dubai permitting terms (NOC, RTA, DEWA, Right-of-Way)
            </summary>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 10, marginTop: 10 }}>
              {GLOSSARY.map(([term, def]) => (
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
          aria-label="Hide Simple Guide"
          onClick={onClose}
          style={{ minHeight: 34, padding: '4px 10px' }}
        >
          <X size={15} /> Close
        </button>
      </div>
    </section>
  );
}
