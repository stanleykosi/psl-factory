// F-106: management accounts reviews, drafting, publication, uncertain delivery and the verified result (SCR-53), pure. The board is
// chosen from the one accounting read; nothing here decides who may act (the read's flags do). Unknown reads "Not recorded", never 0;
// no money figure is drawn; no ledger posting is claimed. Parts the read does not carry are not drawn.
import { formatDayTime } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import { makeCommand } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

import { statusWord, TEXT, type AccountingRead } from './model';

export type Board = 'reviews' | 'drafting' | 'publishing' | 'uncertain' | 'verified' | 'other';
export type Task = AccountingRead['tasks'][number];
export type Verdict = Task['verdicts'][number];

export const NOTE_MAX = 2000;
export const PUBLISH_IDS = { claim: (id: number) => `accounting.claim.${id}`, decide: (id: number) => `accounting.decide.${id}` } as const;
export const PUBLISH_TEXT = {
  noEvidence: 'No review evidence is available yet.',
  noteNeeded: 'Write a note to return or reject.',
  noteLong: `Keep the note to ${NOTE_MAX} characters or fewer.`,
  reasonLong: `Keep the reason to ${NOTE_MAX} characters or fewer.`,
  noSource: 'No source to reassess',
  chooseEvidence: 'Choose what you reviewed against.',
} as const;
export const VERDICT_LABEL: Record<Verdict, string> = { approve: 'Approve', return: 'Return with a note', reject: 'Reject' };

const UNCERTAIN_STATES = new Set(['effect_uncertain', 'awaiting_reconciliation']);
const OTHER_STATES = new Set(['setup_needed', 'owner_needed', 'followup_needed', 'cancelled']);

/** Which board the read draws. First match wins; `other` is the intake boards' (F-105). Presentation only. */
export function accountingBoard(a: Pick<AccountingRead, 'state' | 'publication' | 'delivery_jobs' | 'tasks' | 'review_stations' | 'report_version_id' | 'calculated_at'>): Board {
  if (a.state === 'verified' && a.publication !== null) return 'verified';
  if (UNCERTAIN_STATES.has(a.state) || a.delivery_jobs.some((j) => j.status === 'unknown')) return 'uncertain';
  if (OTHER_STATES.has(a.state)) return 'other';
  if (a.delivery_jobs.length > 0) return 'publishing';
  const subjects = a.review_stations.flatMap((s) => s.subjects);
  const allApproved = subjects.every((s) => s.status === 'approved');
  if (a.report_version_id === null && (a.tasks.length > 0 || !allApproved)) return 'reviews';
  if ((a.report_version_id !== null || a.calculated_at !== null) && allApproved) return 'drafting';
  return 'other';
}

const text = (id: string, value: string): Item => ({ id, text: value });
const fact = (id: string, label: string, value: string): Item => ({ id, label, value });
const said = (id: string, value: string | null | undefined): Item[] => (value && value.trim() !== '' ? [text(id, value)] : []);
const when = (value: string | null) => (value === null ? TEXT.notRecorded : formatDayTime(value));

/** Raw status word, lightly capitalised. */
export const jobRows = (a: Pick<AccountingRead, 'delivery_jobs'>) => a.delivery_jobs.map((j, i) => ({ id: j.id, label: `Delivery ${i + 1}`, status: statusWord(j.status) }));

/** The ledger line, on every board that has a publication; only `false` reads "Not posted". */
const ledger = (a: AccountingRead): Item[] => (a.publication === null ? [] : [fact('ledger', 'Posting to the ledger', (a.publication.ledger_posted as unknown) === false ? 'Not posted' : TEXT.notRecorded)]);
const head = (a: AccountingRead): Item[] => [...said('finding', a.finding), ...said('next', a.next_action ? `Next: ${a.next_action}` : null)];

function reviews(a: AccountingRead): Section[] {
  const rows = a.review_stations.flatMap((s, si) => s.subjects.map((sub, i) => ({ s, sub, key: `${si}-${i}` })));
  const out: Section[] = [{ key: 'reviews-next', kind: 'text', items: head(a) }];
  if (rows.length > 0) {
    out.push({
      key: 'reviews',
      kind: 'table',
      title: 'Reviews · one per part',
      columns: [
        { key: 'part', label: 'Part', kind: 'text' },
        { key: 'status', label: 'Status', kind: 'text' },
        { key: 'reviewed', label: 'Reviewed', kind: 'text' },
      ],
      items: rows.map(({ s, sub, key }): Item => ({
        id: key,
        cells: [
          { column: 'part', text: s.label },
          { column: 'status', text: statusWord(sub.status) },
          { column: 'reviewed', text: `${when(sub.reviewed_at)}${sub.review_id !== null ? ' · Decided' : ''}${sub.evidence_id !== null ? ` · Evidence ${sub.evidence_id}` : ''}` },
        ],
      })),
    });
    out.push({ key: 'reviews-note', kind: 'text', items: [text('note', `Approving doesn’t publish anything; the report is drafted after all ${rows.length} reviews.`)] });
  }
  return out.filter((s) => s.items.length > 0);
}

function drafting(a: AccountingRead): Section[] {
  const done = [
    [a.mapping_id, 'Mapped accounts'],
    [a.allocation_id, 'Allocated to business units'],
    [a.formula_id, 'Applied the formula rule'],
    [a.report_version_id, 'Report drafted'],
  ] as const;
  return [
    { key: 'drafting', kind: 'text', title: 'Drafting the report', items: [...head(a), text('calculated', a.calculated_at === null ? 'Not calculated yet' : `Calculated ${formatDayTime(a.calculated_at)}`)] },
    { key: 'done', kind: 'text', items: done.filter(([id]) => id !== null).map(([, label], i) => text(`d${i}`, label)) },
    { key: 'missing', kind: 'text', title: 'Needed before it can be published', items: a.setup_missing.map((m, i) => text(`m${i}`, m)) },
    { key: 'ledger', kind: 'facts', items: ledger(a) },
  ].filter((s) => s.items.length > 0) as Section[];
}

function publishing(a: AccountingRead): Section[] {
  const p = a.publication;
  return [
    { key: 'published', kind: 'text', title: 'Publishing', items: [text('at', p ? `Published ${when(p.published_at)}` : 'Not published yet'), ...head(a)] },
    {
      key: 'who',
      kind: 'facts',
      title: 'Who has it',
      items: [
        ...jobRows(a).map((j) => fact(`j${j.id}`, j.label, j.status)),
        ...(p ? [fact('receipts', 'Receipts recorded', String(p.receipt_ids.length))] : []),
      ],
    },
    {
      key: 'publishing-note',
      kind: 'text',
      items: [
        text('verify', 'Verified once every recipient has a receipt.'),
        ...(!a.can_reconcile && a.delivery_jobs.some((j) => j.status === 'held') ? [text('held', 'Needs controlled recovery')] : []),
      ],
    },
    { key: 'ledger', kind: 'facts', items: ledger(a) },
  ].filter((s) => s.items.length > 0) as Section[];
}

function uncertain(a: AccountingRead): Section[] {
  const open = a.delivery_jobs.filter((j) => j.status === 'unknown' || j.status === 'leased');
  return [
    {
      key: 'uncertain',
      kind: 'text',
      title: 'We don’t know if the report reached everyone.',
      items: [text('no-send', 'No new delivery is allowed until this is checked, so nobody gets it twice.'), ...head(a), ...(a.can_reconcile ? [text('check', 'Use Check what happened at the top of the page.')] : [])],
    },
    {
      key: 'known',
      kind: 'facts',
      title: 'What we know',
      items: [...open.map((j) => fact(`j${j.id}`, `Delivery ${a.delivery_jobs.indexOf(j) + 1}`, statusWord(j.status))), ...(a.publication ? [fact('at', 'Published', when(a.publication.published_at))] : [])],
    },
    { key: 'ledger', kind: 'facts', items: ledger(a) },
  ].filter((s) => s.items.length > 0) as Section[];
}

function verified(a: AccountingRead): Section[] {
  const p = a.publication!;
  const subjects = a.review_stations.flatMap((s) => s.subjects);
  const approved = subjects.filter((s) => s.status === 'approved').length;
  return [
    {
      key: 'verified',
      kind: 'facts',
      title: 'Verified',
      items: [
        ...(a.calculated_at !== null ? [fact('calc', 'Calculated', formatDayTime(a.calculated_at))] : []),
        fact('pub', 'Published', when(p.published_at)),
        fact('ver', 'Verified', when(p.verified_at)),
        fact('rec', 'Receipts', String(p.receipt_ids.length)),
        ...(subjects.length > 0 ? [fact('rev', 'Reviews', `${subjects.length} ${subjects.length === 1 ? 'subject' : 'subjects'}${approved === subjects.length ? ', all approved' : `, ${approved} approved`}`)] : []),
      ],
    },
    { key: 'not-done', kind: 'facts', title: 'Not done by this line', items: ledger(a) },
  ].filter((s) => s.items.length > 0) as Section[];
}

/** The sections of one of the five boards; `other` has none here. */
export function publishSections(a: AccountingRead): Section[] {
  switch (accountingBoard(a)) {
    case 'reviews':
      return reviews(a);
    case 'drafting':
      return drafting(a);
    case 'publishing':
      return publishing(a);
    case 'uncertain':
      return uncertain(a);
    case 'verified':
      return verified(a);
    default:
      return [];
  }
}

/** The claim and decide of each task: the task's own revision is the token, no key field. A null revision cannot happen (the read types it). */
export function taskCommands(a: AccountingRead): CommandDescriptor[] {
  const out: CommandDescriptor[] = [];
  for (const t of a.tasks) {
    const tokens = { expected_revision: t.revision };
    if (t.can_claim) out.push(makeCommand({ id: PUBLISH_IDS.claim(t.id), label: 'Take this review', url: `/api/v1/tasks/${t.id}/claim`, tokens, action: null, successStatuses: [200] }));
    if (t.can_decide) {
      out.push(makeCommand({ id: PUBLISH_IDS.decide(t.id), label: t.label, url: `/api/v1/tasks/${t.id}/decision`, tokens, action: null, successStatuses: [200], disabledReason: a.review_evidence.length === 0 ? PUBLISH_TEXT.noEvidence : undefined }));
    }
  }
  return out;
}

/** Why this verdict cannot be sent yet, or null. Return and reject need a note; every note is at most NOTE_MAX characters. */
export function decideHeld(verdict: Verdict, note: string, evidenceId: string): string | null {
  if (evidenceId === '') return PUBLISH_TEXT.chooseEvidence;
  if (note.length > NOTE_MAX) return PUBLISH_TEXT.noteLong;
  if (verdict !== 'approve' && note.trim() === '') return PUBLISH_TEXT.noteNeeded;
  return null;
}
export const decideInputs = (verdict: Verdict, note: string, evidenceId: string) => ({ verdict, evidence_id: Number(evidenceId), note: note.trim() });
