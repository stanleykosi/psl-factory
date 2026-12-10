// F-122: the leadership report (SCR-52) on the live work item. Turns GET /work/{id}/leadership-report into the Section objects the
// workspace draws and describes its two writes (correct the draft, decide the review). Presentation only: which verdicts are offered,
// whether the draft can be corrected and who may act are the readback's answers. Nothing here is summed, derived or filled in: a
// source the readback does not count reads "Not recorded", a count of 0 from the API reads 0, an empty section reads "Not recorded".
import type { StaffRecords } from '@/features/staff-records/staffRecords';
import type { LiveLeadershipReport } from '@/api/types';
import { formatDate, formatDateTime } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

export type Report = LiveLeadershipReport;
/** The report read, and (3 Dec 2026) the monthly review the PMO Lead records when its reviewer cannot sign in. */
export type LeadershipReadback = Report & { staff?: StaffRecords | null };
export type Domain = Report['coverage']['counts'][number]['domain'];
type Editable = NonNullable<Report['editable_sections']>;
export type SectionKey = keyof Editable | string;
export type Coverage = 'supported' | 'partial' | 'unknown' | 'not_applicable';

export const NOT_RECORDED = 'Not recorded';
export const IDS = { correct: 'leadership-report.correct', review: 'leadership-report.review' } as const;
export const TEXT = {
  noDecide: 'This report can’t be decided right now.',
  noCorrect: 'This report can’t be corrected now.',
  noDraft: 'The draft isn’t ready yet.',
  decideDenied: 'You can’t decide this review.',
  decideChanged: 'This report changed. Read the new version before deciding.',
  editChanged: 'This report changed. Your edits are kept below; check them against the new version.',
  decideLocked: 'We couldn’t confirm that your decision was recorded. Check the page before trying again.',
  approving: 'Approving sends this exact version to the audience.',
  noteHint: 'Needed to return or refuse',
  checkedWhat: 'Check the page before trying again.',
} as const;
export const NOTE_LIMIT = 4000;
export const REASON_LIMIT = 2000;
export const SECTION_LIMIT = 10000;

export const DOMAINS: [Domain, string][] = [
  ['meetings', 'Meetings'],
  ['actions', 'Actions'],
  ['milestones', 'Milestones'],
  ['issues', 'Issues'],
  ['changes', 'Changes'],
  ['escalations', 'Escalations'],
];
const DOMAIN_WORDS = new Map<string, string>(DOMAINS);
const SECTION_NAMES: Record<string, string> = {
  progress: 'Progress',
  risks: 'Risks',
  blockers: 'Blockers',
  dependencies: 'Dependencies',
  delivery_health: 'Delivery health',
  performance: 'Performance',
  escalations: 'Escalations',
  critical_incidents: 'Critical incidents',
};
export const sectionName = (key: string) => SECTION_NAMES[key] ?? key;
const COVERAGE: Record<Coverage, { label: string; tone: 'verified' | 'uncertain' | 'neutral' }> = {
  supported: { label: 'Supported', tone: 'verified' },
  partial: { label: 'Partly supported', tone: 'uncertain' },
  unknown: { label: 'Unknown', tone: 'neutral' },
  not_applicable: { label: 'Not applicable', tone: 'neutral' },
};
export const coverageWords = (coverage: Coverage) => COVERAGE[coverage]?.label ?? capital(coverage);
const SCOPE_WORDS: Record<Report['coverage']['scope'], string> = {
  selected_records: 'Selected records',
  approved_project_scope: 'Your approved projects',
  all_psl_projects: 'All PSL projects',
};
/** The report as it reads (10 Dec 2026, L11 stations): its sections in the document's order, and the latest decision. Null where the reader may not read it. */
export type ReportDocument = NonNullable<Report['document']>;
export type Station = 'period' | 'draft' | 'review' | 'publish';
const HEADLINE = 'Headline';
/** A section's plain name: the summary is the report's "Headline". */
export const documentName = (key: string) => (key === 'executive_summary' ? HEADLINE : sectionName(key));
export const wordCount = (text: string) => (text.trim() === '' ? 0 : text.trim().split(/\s+/).length);
const DAY_MS = 86_400_000;
/** "1 Nov to 30 Nov 2026": the period's end is the start of the next day, so the last day shown is the one before it. */
export function periodWords(selection: Pick<Report['selection'], 'start_at' | 'end_at'>): string {
  const start = new Date(selection.start_at);
  const end = new Date(selection.end_at);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return NOT_RECORDED;
  // a period ends at midnight (WAT) of the day after its last day
  const last = formatDateTime(end).includes('· 00:00 ') ? new Date(end.getTime() - DAY_MS / 2) : end;
  const from = formatDate(start);
  const to = formatDate(last);
  return from === to ? from : `${from.replace(/ \d{4}$/, (y) => (to.endsWith(y) ? '' : y))} to ${to}`;
}
/** The station on screen when the work page does not say (its tracking read is not in). */
export function stationOf(report: Report): Station {
  if (report.recipients.length > 0) return 'publish';
  return report.document_version_id === null ? 'period' : 'review';
}

export const scopeWords = (scope: Report['coverage']['scope']) => SCOPE_WORDS[scope];

const cited = (n: number) => `${n} ${n === 1 ? 'record' : 'records'} cited`;
const capital = (value: string) => (value ? value.charAt(0).toUpperCase() + value.slice(1) : value);
const list = (values: string[]) => (values.length <= 1 ? (values[0] ?? '') : `${values.slice(0, -1).join(', ')} and ${values[values.length - 1]}`);
const domainsIn = (domains: string[]) => list(domains.map((d) => (DOMAIN_WORDS.get(d) ?? d).toLowerCase()));

/** Projects with at least one source the person can't see. */
const leftOut = (report: Report) => report.coverage.project_register.filter((p) => p.unavailable_domains.length > 0);

/** The sentence under the state while the draft is being written. */
export const leftOutSentence = (report: Report) => {
  const names = leftOut(report).map((p) => p.name);
  return names.length > 0 ? `Some projects are left out of this report for the sources you can’t see: ${list(names)}.` : null;
};

/** The sections of the draft in the API's order, or null when none exist yet. */
export function draftSections(report: Report): { key: string; text: string; evidence_ids: number[]; coverage: Coverage }[] | null {
  return report.editable_sections ? Object.entries(report.editable_sections).map(([key, s]) => ({ key, text: s.text, evidence_ids: s.evidence_ids, coverage: s.coverage })) : null;
}

/** "Received by every recipient": only when the item is verified and every row has a receipt. */
export const receivedByAll = (report: Report, state: string | undefined) => state === 'verified' && report.recipients.length > 0 && report.recipients.every((r) => r.receipt_id !== null);

export function leadershipSections(report: Report, ctx: Pick<LineContext, 'state'>): Section[] {
  const out: Section[] = [];
  const sections = draftSections(report);
  const drafting = sections === null && report.document_version_id === null;
  if (drafting) {
    const sentence = leftOutSentence(report);
    if (sentence) out.push({ key: 'left-out', kind: 'text', items: [{ id: 'left-out', text: sentence }] });
  } else {
    const counts = new Map(report.coverage.counts.map((c) => [c.domain, c.count]));
    out.push({
      key: 'facts',
      kind: 'facts',
      title: 'What the report covers',
      items: [
        { id: 'scope', label: 'Scope', value: scopeWords(report.coverage.scope) },
        { id: 'as-of', label: 'As of', value: formatDateTime(report.coverage.captured_at) },
        { id: 'projects', label: 'Projects covered', value: String(report.coverage.projects) },
        ...DOMAINS.map(([domain, label]): Item => ({ id: `count-${domain}`, label, value: counts.has(domain) ? `${counts.get(domain)} in this report` : NOT_RECORDED })),
      ],
    });
    const rows = leftOut(report);
    if (rows.length > 0) {
      out.push({ key: 'left-out', kind: 'text', title: 'Left out', items: rows.map((p): Item => ({ id: `out-${p.id}`, text: `${p.name}: ${domainsIn(p.unavailable_domains)} not available to you.` })) });
    }
    out.push({
      key: 'narrative',
      kind: 'text',
      title: 'The report',
      items: sections
        ? sections.map((s): Item => ({ id: s.key, label: sectionName(s.key), text: s.text.trim() === '' ? NOT_RECORDED : s.text, tag: { label: COVERAGE[s.coverage]?.label ?? capital(s.coverage), tone: COVERAGE[s.coverage]?.tone ?? 'neutral' }, cite_label: cited(s.evidence_ids.length) }))
        : [{ id: 'not-ready', text: report.document_version_id !== null ? 'Report drafted from current PSL project records.' : TEXT.noDraft }],
    });
  }
  if (report.recipients.length > 0) {
    const n = report.recipients.length;
    out.push({
      key: 'recipients',
      kind: 'recipients',
      title: `${n} ${n === 1 ? 'recipient' : 'recipients'}`,
      items: report.recipients.map(
        (r, i): Item => ({
          id: String(i),
          text: `${r.name} · ${capital(r.status)}`,
          tag: r.receipt_id === null ? { label: 'No receipt yet', tone: 'neutral' } : { label: 'Receipt recorded', tone: 'verified' },
          ...(r.receipt_id !== null && r.recorded_at ? { at: r.recorded_at } : {}),
        }),
      ),
    });
    if (receivedByAll(report, ctx.state)) out.push({ key: 'received', kind: 'text', items: [{ id: 'received', text: 'Received by every recipient' }] });
  }
  if (report.next_action) out.push({ key: 'next', kind: 'text', title: 'Next', items: [{ id: 'next', text: report.next_action }] });
  return out;
}

export const VERDICTS = [
  ['approve', 'Approve and send'],
  ['return', 'Return with a note'],
  ['reject', 'Refuse'],
] as const;
export type Verdict = (typeof VERDICTS)[number][0];

/** The two writes. Tokens come from the readback; a null one stays null in the body and disables the command. */
export function leadershipCommands(report: Report, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const tokens = { expected_revision: report.expected_revision, case_revision: report.case_revision };
  const missing = tokens.expected_revision == null || tokens.case_revision == null;
  const url = (path: string) => `/api/v1/work/${ctx.workId}/${path}`;
  const correct = makeCommand({
    id: IDS.correct,
    label: 'Save changes',
    url: url('leadership-report'),
    tokens,
    action: null,
    ...(!report.can_correct ? { disabledReason: TEXT.noCorrect } : report.editable_sections === null ? { disabledReason: TEXT.noDraft } : missing ? { disabledReason: TEXT.noCorrect } : {}),
    successStatuses: [200],
  });
  const review = makeCommand({
    id: IDS.review,
    label: 'Decide',
    url: url('reviews'),
    tokens,
    action: null,
    fixed: { kind: 'document', version_id: report.document_version_id },
    ...(missing || report.document_version_id == null ? { disabledReason: TEXT.noDecide } : {}),
    successStatuses: [200],
  });
  return [correct, review];
}

/** The correct body's selection: the readback's, with the scope mode, actor and configuration dropped. */
export function correctionSelection(report: Report) {
  const s = report.selection;
  return {
    template_id: s.template_id,
    content_id: s.content_id,
    start_at: s.start_at,
    end_at: s.end_at,
    kind: s.kind,
    audience: s.audience,
    selections: s.selections,
    ...(s.scope ? { scope: { domains: s.scope.domains } } : {}),
  };
}

/** The correct body's sections: every section as read, with the text the person typed. */
export function correctionSections(report: Report, texts: Record<string, string>) {
  return Object.fromEntries((draftSections(report) ?? []).map((s) => [s.key, { text: texts[s.key] ?? s.text, evidence_ids: s.evidence_ids, coverage: s.coverage }]));
}
