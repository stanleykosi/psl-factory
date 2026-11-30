// F-107: BU totals (SCR-57 part 1) on the live work item. Turns GET /work/{id}/business-units (and, when the person may use
// it, the intake options that give reference words) into the Section objects the workspace renderer draws, and describes the
// writes. Presentation only: which part is drawn is a pure function of the served read; the page infers no role, computes no
// sum, count or percentage, and draws only fields the API served this person (D-187). A value that is not served is not drawn
// (no 0, no placeholder); an amount that is served as null reads Unknown. "Recorded" is said only from the re-read.
import type { paths } from '@/api/live-schema';
import { newIdempotencyKey } from '@/features/start-work/intake';
import { moneyCell, words } from '@/features/forecast/labels';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type BuRead = Get<'/api/v1/work/{work_id}/business-units'>;
export type Intake = Get<'/api/v1/projects/{case_id}/business-unit-intake'>;
export type Subject = BuRead['review_subjects'][number];
export type Purpose = Subject['purposes'][number];
export type Verdict = 'approve' | 'return' | 'revoke';

/** `unavailable`: the read answered 403 or 404 (the same words for both). `intake` is null when it was not asked or failed. */
export type Readback = { unavailable: true; bu: null; intake: null } | { unavailable: false; bu: BuRead; intake: Intake | null };

export const UNAVAILABLE = 'This record is unavailable.';
export const TEXT = {
  noVersion: 'We don’t have this item’s current version yet. Reload and try again.',
  noProof: 'No evidence is available to attach to a decision.',
  chooseProof: 'Choose the evidence this decision rests on.',
  locked: 'Check the page before trying again.',
  pending: 'Recorded. The page will update when the review is applied.',
  publishPending: 'Recorded. The page will update when the publication is applied.',
  receiptPending: 'Recorded. The page will update when the receipt is applied.',
  confirmed: 'You confirmed receipt.',
  publishTo: 'The CEO and the business unit heads.',
  next: 'Each recipient confirms receipt in the app. Only totals are sent; never names or pay.',
  receiptNote: 'This records that you received these totals.',
  held: 'Publishing is blocked by small-group protection.',
  noTotals: 'No totals were served for this result.',
  nothingYet: 'Nothing has been published to you yet.',
} as const;

export type View = 'reduced' | 'source' | 'investigating' | 'held' | 'result' | 'publish' | 'waiting' | 'verified';
/** What a recipient sees under the reduced view: the first row of the F-107B table that matches. */
export type Receipt = 'verified' | 'confirmed' | 'receipt' | 'none';

/** Which part is drawn: a pure function of the served read. */
export function viewOf(bu: BuRead): View {
  if (bu.recipient_only) return 'reduced';
  if (bu.verified_at !== null) return 'verified';
  if (bu.publication_id !== null) return 'waiting';
  if (bu.result === null) return bu.review_subjects.length > 0 ? 'source' : 'investigating';
  if (bu.result.status === 'held') return 'held';
  if (bu.result.status === 'complete' && bu.can_publish === true && bu.review_subjects.length === 0) return 'publish';
  return 'result';
}

/** A recipient's receipt state, from the served ids only. */
export function receiptOf(bu: BuRead): Receipt {
  if (bu.verified_at !== null) return 'verified';
  if (bu.publication_id === null) return 'none';
  return bu.receipt_id !== null ? 'confirmed' : 'receipt';
}

/** The viewer's local format of a served timestamp; an unreadable one is shown as served. */
const whenText = (iso: string): string => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-GB');
};

const present = (v: string | null | undefined): v is string => typeof v === 'string' && v.trim() !== '';
const COMPARED: Record<string, string> = { revenue: 'revenue', direct_cost: 'direct cost', staff_cost: 'staff cost', opex: 'operating expenses', other: 'other costs' };

const NEEDS: Item['tag'] = { label: 'Needs you', tone: 'person' };
const APPROVED: Item['tag'] = { label: 'Approved', tone: 'verified' };
const VERIFIED: Item['tag'] = { label: 'Verified', tone: 'verified' };

/** The purposes the person may decide in this view, once each, in the order served. Source and rule before a result; the rest after. */
export function decidable(bu: BuRead, view: View): Purpose[] {
  const wanted: Purpose[] = view === 'source' ? ['source', 'rule'] : view === 'result' ? ['staff', 'event', 'historical'] : [];
  const out: Purpose[] = [];
  for (const s of bu.review_subjects) for (const p of s.purposes) if (wanted.includes(p) && !out.includes(p)) out.push(p);
  return out;
}

const listed = (bu: BuRead, kind: Subject['kind'], version: number | null) => bu.review_subjects.some((s) => s.kind === kind && (version === null || s.version === version));

/** The Inputs list: one row per served input; "Needs you" where a review subject of the same kind (and version, when the intake gives it) is listed. */
function inputRows(bu: BuRead, intake: Intake | null): Item[] {
  const inputs = bu.inputs;
  if (inputs === null) return [];
  const rows: Item[] = [];
  const row = (id: string, text: string, detail: string | null, needs: boolean): Item => ({ id, text, ...(detail ? { detail } : {}), tag: needs ? NEEDS : APPROVED });
  if (inputs.mode === 'staff') {
    const ref = intake?.payroll.find((p) => p.id === inputs.payroll_id)?.reference;
    rows.push(row('source', 'Payroll staff match', present(ref) ? ref : null, listed(bu, 'source', null)));
  } else {
    const ev = intake?.events.find((e) => e.id === inputs.source_id);
    rows.push(row('source', 'Event source', ev && present(ev.reference) ? ev.reference : null, listed(bu, 'event', ev?.version ?? null)));
  }
  for (const id of inputs.rule_ids) {
    const rule = intake?.rules.find((r) => r.id === id);
    rows.push(row(`rule-${id}`, 'Exception rule', rule && present(rule.reference) ? `${rule.reference} · version ${rule.version}` : null, listed(bu, 'rule', rule?.version ?? null)));
  }
  if (inputs.comparison) rows.push({ id: 'comparison', text: `Compared with Finance ${COMPARED[inputs.comparison.metric] ?? words(inputs.comparison.metric).toLowerCase()}` });
  return rows;
}

const inputsSection = (bu: BuRead, intake: Intake | null): Section[] => {
  const items = inputRows(bu, intake);
  return items.length === 0 ? [] : [{ key: 'inputs', kind: 'checklist', title: 'Inputs', items }];
};

/** The one-line status and the served sentence under it. */
function statusSection(bu: BuRead, withFinding: boolean): Section {
  const items: Item[] = [];
  // a stage that says verified is a claim, not a fact: the word is drawn only for a served verified_at
  if (present(bu.stage) && (bu.verified_at !== null || !/verified/i.test(bu.stage))) items.push({ id: 'stage', text: words(bu.stage) });
  if (withFinding && present(bu.finding)) items.push({ id: 'finding', text: bu.finding });
  return { key: 'status', kind: 'text', items };
}

const periodLine = (bu: BuRead): string | undefined => {
  const parts = [bu.result?.scope?.entity, bu.period, bu.currency].filter(present);
  return parts.length > 0 ? parts.join(' · ') : undefined;
};

/** One row per served key: the key as the business unit, the served amount (null reads Unknown). Nothing is added up. */
function totalsSection(bu: BuRead, title: string): Section {
  const entries = Object.entries(bu.totals ?? {});
  if (entries.length === 0) return { key: 'totals', kind: 'text', title, items: [{ id: 'none', text: TEXT.noTotals }] };
  return {
    key: 'totals',
    kind: 'table',
    title,
    ...(periodLine(bu) ? { coverage: periodLine(bu) } : {}),
    columns: [
      { key: 'bu', label: 'Business unit', kind: 'text' },
      { key: 'cost', label: 'Staff cost', kind: 'money' },
    ],
    items: entries.map(([unit, amount]): Item => ({ id: unit, cells: [{ column: 'bu', text: unit }, moneyCell('cost', amount, bu.currency)] })),
  };
}

/** What the page draws, in order. */
export function businessUnitSections(rb: Readback): Section[] {
  if (rb.unavailable) return [{ key: 'unavailable', kind: 'text', note: UNAVAILABLE, items: [] }];
  const { bu, intake } = rb;
  switch (viewOf(bu)) {
    case 'reduced': {
      const state = receiptOf(bu);
      const line: Section[] =
        state === 'verified' && bu.verified_at !== null
          ? [{ key: 'receipt', kind: 'text', items: [{ id: 'verified', text: `Verified ${whenText(bu.verified_at)}`, tag: VERIFIED }] }]
          : state === 'confirmed'
            ? [{ key: 'receipt', kind: 'text', items: [{ id: 'confirmed', text: TEXT.confirmed }] }]
            : [];
      return [
        { key: 'copy', kind: 'text', title: 'Your copy of the BU totals', ...(periodLine(bu) ? { coverage: periodLine(bu) } : {}), items: present(bu.finding) ? [{ id: 'finding', text: bu.finding }] : [] },
        ...line,
        ...(bu.totals === null ? [{ key: 'none', kind: 'text' as const, items: [{ id: 'none', text: TEXT.nothingYet }] }] : [totalsSection(bu, 'Totals · aggregates only')]),
      ];
    }
    case 'publish':
      return [
        statusSection(bu, true),
        { key: 'ready', kind: 'text', items: [{ id: 'ready', tag: { label: 'Ready to publish', tone: 'person' } }] },
        { key: 'to', kind: 'text', title: 'Publish to', items: [{ id: 'to', text: TEXT.publishTo }] },
        { key: 'next', kind: 'text', title: 'What happens next', items: [{ id: 'next', text: TEXT.next }] },
        totalsSection(bu, 'Totals · aggregates only'),
      ];
    case 'waiting':
      return [
        statusSection(bu, true),
        { key: 'waiting', kind: 'text', items: [{ id: 'waiting', tag: { label: 'Waiting for receipts', tone: 'uncertain' } }] },
        { key: 'receipts', kind: 'text', title: 'Receipts', items: [{ id: 'count', text: `Receipts recorded: ${bu.receipt_ids.length}` }] },
        totalsSection(bu, 'Totals · aggregates only'),
      ];
    case 'verified':
      return [
        statusSection(bu, true),
        { key: 'verified', kind: 'text', items: [{ id: 'verified', text: bu.verified_at !== null ? `Verified ${whenText(bu.verified_at)}` : undefined, tag: VERIFIED }] },
        { key: 'receipts', kind: 'text', title: 'Receipts', items: [{ id: 'count', text: `Receipts: ${bu.receipt_ids.length} recorded` }] },
        totalsSection(bu, 'Totals · aggregates only'),
      ];
    case 'source':
    case 'investigating':
      return [statusSection(bu, true), ...inputsSection(bu, intake)];
    case 'held': {
      // the held word is the status; the reason is the served finding as given, or nothing
      const reasons: Section[] = present(bu.finding) ? [{ key: 'reasons', kind: 'checklist', title: 'Hold reasons', items: [{ id: 'finding', text: bu.finding, tag: { label: 'Blocks publishing', tone: 'stopped' } }] }] : [];
      return [
        { key: 'held', kind: 'text', title: TEXT.held, items: [{ id: 'held', tag: { label: 'Held', tone: 'stopped' } }, ...(present(bu.stage) ? [{ id: 'stage', text: words(bu.stage) }] : [])] },
        ...reasons,
        ...inputsSection(bu, intake),
      ];
    }
    case 'result':
      return [statusSection(bu, true), totalsSection(bu, 'Totals · aggregates only')];
  }
}

// ---- the writes ----

export const IDS = { review: 'business-units.review', prepareRule: 'business-units.prepare_rule', restart: 'business-units.restart', publish: 'business-units.publish', receipt: 'business-units.aggregate-receipt' } as const;

/** The write descriptors, with the revisions of the read they were built from. A null token is unknown: the write is held, never sent as 0.
 *  Review, publish and the recipient's receipt have controls on this page; prepare_rule and restart are described and never drawn.
 *  Publish and the receipt carry no idempotency key (the contract has none): the revision pair, the re-read and the lock guard them. */
export function businessUnitCommands(rb: Readback, ctx: Pick<LineContext, 'workId'>): CommandDescriptor[] {
  if (rb.unavailable) return [];
  const bu = rb.bu;
  const tokens = { expected_revision: bu.expected_revision ?? null, case_revision: bu.case_revision ?? null };
  const noToken = tokens.expected_revision === null || tokens.case_revision === null ? { disabledReason: TEXT.noVersion } : {};
  const view = viewOf(bu);
  const none = view === 'reduced' ? { disabledReason: 'This copy is read only.' } : {};
  const route = `/api/v1/work/${ctx.workId}`;
  return [
    makeCommand({ id: IDS.review, label: 'Review', url: `${route}/reviews`, tokens, keyField: 'operation_key', action: null, fixed: { kind: 'business_unit', work_id: ctx.workId }, successStatuses: [201], ...none, ...noToken }),
    makeCommand({ id: IDS.publish, label: 'Publish totals', url: `${route}/business-units`, tokens, successStatuses: [201], ...noToken }),
    makeCommand({
      id: IDS.receipt,
      label: 'Confirm I received it',
      url: `${route}/aggregate-receipt`,
      tokens: {},
      action: null,
      fixed: { publication_id: bu.publication_id },
      successStatuses: [200],
      ...(bu.publication_id === null ? { disabledReason: TEXT.nothingYet } : {}),
    }),
    makeCommand({ id: IDS.prepareRule, label: 'Prepare exception rule', url: `${route}/business-units`, tokens, keyField: 'operation_key', successStatuses: [201], ...(bu.can_correct ? {} : { disabledReason: 'You can’t correct this.' }), ...noToken }),
    makeCommand({ id: IDS.restart, label: 'Restart', url: `${route}/business-units`, tokens, fixed: { instruction_key: newIdempotencyKey() }, successStatuses: [201], ...(bu.can_correct ? {} : { disabledReason: 'You can’t correct this.' }), ...noToken }),
  ];
}

export const PURPOSE_WORDS: Record<Purpose, string> = { source: 'Source', rule: 'Exception rule', staff: 'Staff totals', event: 'Event totals', historical: 'Historical review' };
export const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approved', return: 'Returned', revoke: 'Withdrawn' };

/** Why a decision may not be pressed yet, or null. */
export const decisionHeld = (bu: BuRead, evidence: string | undefined): string | null =>
  bu.proofs.length === 0 ? TEXT.noProof : evidence === undefined || !bu.proofs.some((p) => String(p.id) === evidence) ? TEXT.chooseProof : null;

/** The words under a write from the shared sender's notice: a refusal to act gives no reason; everything else is as the sender said it. */
export function reviewNotice(notice: { kind: 'success' | 'error'; text: string; detail?: string }): { text: string; detail?: string } | null {
  if (notice.kind === 'success') return null;
  if (notice.text === 'You can’t do this.') return { text: notice.text };
  return notice.detail ? { text: notice.text, detail: notice.detail } : { text: notice.text };
}
