// F-110: the payroll run (SCR-59 part 1) on the live work item. Turns GET /work/{id}/payroll-operations, the input and report reads and
// the prior receipt into the Section objects the workspace renderer draws, and describes the two writes (run a station, confirm the
// HR snapshot). Presentation only: which station is next is the only thing derived from the read and the server still refuses an
// invalid press. Unknown stays unknown ("Not recorded"), never 0. No staff name or pay value is read, kept or drawn here: the row
// reads are reduced to three counts before they leave the API layer.
import type { paths } from '@/api/live-schema';
import { formatAmount, formatDate, formatDayTime, UNKNOWN } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

import { restartKey, reviewKey } from './payrollRunWrites';

export type Ops = paths['/api/v1/work/{work_id}/payroll-operations']['get']['responses'][200]['content']['application/json'];
export type Report = paths['/api/v1/projects/{case_id}/payroll/reports/{publication_id}']['get']['responses'][200]['content']['application/json'];
export type Recovery = paths['/api/v1/work/{work_id}/payroll-recovery']['get']['responses'][200]['content']['application/json'];
export type Run = Ops['working'][number];
export type Kind = Run['kind'];

/** One input's row: provider and check from the imports read, counts from the working-rows read (nothing else of it is kept). */
export type InputRow = { id: number; provider: string | null; version: number | null; status: 'complete' | 'held' | null; counts: { total: number; held: number } | 'unavailable' | null };
export type ReportRead = Report | 'unavailable' | 'failed';
export type Readback =
  | { kind: 'unavailable' }
  | { kind: 'run'; ops: Ops; request: { period: string; reference: string } | null; inputs: InputRow[]; inputsFailed: boolean; report: ReportRead | null; restart?: Recovery['restart'] }
  | { kind: 'recovery'; previous: Recovery['previous_receipt']; failed: boolean };

export const UNAVAILABLE = 'This record is unavailable.';
export const NOT_RECORDED = 'Not recorded';
export const NOT_YOURS = 'Not available to you.';
export const HELD_NOTICE = 'Matching can’t start.';
export const NO_SNAPSHOT = 'No HR staff snapshot is assigned to you.';
export const NO_PROOF = 'No receipt proof is available yet.';
/** A proof's words in a list: its kind and version, never the bare id. */
export const proofWords = (p: { kind: string; version: number }) => `${p.kind.replace(/_/g, ' ')} · version ${p.version}`;
export const NO_REVIEW_EVIDENCE = 'No review evidence is available yet.';
export const NO_WITHDRAW_EVIDENCE = 'No evidence is available yet to withdraw these totals.';
export const TOTALS_HIDDEN = 'The totals aren’t available to you.';
const NO_TOKEN = 'This can’t be changed right now.';
const UNSETTLED = 'We couldn’t confirm that this ran. Check the page before trying again.';

export const STATIONS: readonly Kind[] = ['combine', 'match', 'aggregate'];
export const KIND_WORDS: Record<Kind, string> = { combine: 'Combined', match: 'Match', aggregate: 'Aggregate' };
const RUN_WORDS: Record<Kind, string> = { combine: 'Run combine', match: 'Run match', aggregate: 'Run aggregate' };
/** Words for the hold codes this page knows; any other code is shown as it came. */
export const CODE_WORDS: Record<string, string> = { hr_receipt_missing: 'The HR staff snapshot has not been confirmed.' };
export const codeText = (code: string) => (Object.hasOwn(CODE_WORDS, code) ? CODE_WORDS[code] : code);

export const IDS = {
  combine: 'payroll.run_combine',
  match: 'payroll.run_match',
  aggregate: 'payroll.run_aggregate',
  receive: 'payroll.receive_hr',
  publish: 'payroll.publish',
  withdraw: 'payroll.withdraw',
  successor: 'payroll.successor',
  restart: 'payroll.restart',
  correct: 'payroll.correct',
  review: 'payroll.review',
  acknowledge: 'payroll.acknowledge',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

const text = (id: string, value: string, extra: Partial<Item> = {}): Item => ({ id, text: value, ...extra });
const fact = (id: string, label: string, value: string, extra: Partial<Item> = {}): Item => ({ id, label, value, ...extra });
const num = (n: number | null | undefined) => (typeof n === 'number' ? String(n) : NOT_RECORDED);

/** The next station: the first whose run is not complete. None once all three are complete. */
export function nextStation(working: Run[]): Kind | null {
  return STATIONS.find((k) => !working.some((w) => w.kind === k && w.status === 'complete')) ?? null;
}
const matchHeld = (ops: Ops) => ops.working.some((w) => w.kind === 'match' && w.status === 'held');
/** The held notice: matching is held and the person can confirm the snapshot that is not yet confirmed. */
export const showHeldNotice = (ops: Ops) => matchHeld(ops) && ops.hr_receipt !== null && ops.hr_receipt.receipt_id === null && ops.hr_receipt.can_acknowledge;
/** Whether the HR snapshot is unconfirmed for the person (the match run cannot start). */
export const hrUnconfirmed = (ops: Ops) => ops.hr_receipt !== null && ops.hr_receipt.receipt_id === null;
export const settled = (state: string | undefined) => state !== 'effect_uncertain' && state !== 'awaiting_reconciliation';
export const UNSETTLED_TEXT = UNSETTLED;

function inputRow(row: InputRow): Item {
  const name = row.provider === null ? `Input ${row.id}` : row.version === null ? row.provider : `${row.provider} · version ${row.version}`;
  const counts = row.counts;
  const rows = counts === 'unavailable' ? NOT_YOURS : counts === null ? NOT_RECORDED : String(counts.total);
  const checks =
    counts === 'unavailable' ? NOT_YOURS : counts !== null && counts.held > 0 ? `${counts.held} held` : counts !== null && row.status === 'complete' ? 'Passed' : NOT_RECORDED;
  return { id: `input-${row.id}`, cells: [{ column: 'provider', text: name }, { column: 'rows', text: rows }, { column: 'checks', tag: { label: checks, tone: checks === 'Passed' ? 'verified' : checks.endsWith(' held') ? 'stopped' : 'neutral' } }] };
}

function runSection(run: Run): Section {
  const c = run.counts;
  const items: Item[] = [fact('status', 'Result', run.status === 'complete' ? 'Complete' : 'Held', { tag: { label: run.status === 'complete' ? 'Complete' : 'Held', tone: run.status === 'complete' ? 'verified' : 'stopped' } })];
  if (c === null) items.push(fact('counts', 'Counts', NOT_RECORDED));
  else {
    items.push(fact('total', 'Staff rows', num(c.total)), fact('matched', 'Matched', num(c.matched)), fact('unmatched', 'Unmatched · ask HR', num(c.unmatched)), fact('conflict', 'Conflict', num(c.conflict)), fact('held', 'Held from import', num(c.held)));
  }
  run.codes.forEach((code, i) => items.push(fact(`code-${i}`, 'Held because', codeText(code))));
  return { key: `run-${run.id}`, kind: 'facts', title: KIND_WORDS[run.kind], items };
}

/** The eligible total as returned, with its currency; an amount the formatter does not take is not drawn as a number. */
export function totalText(report: Report): string | null {
  const shown = formatAmount(report.eligible_total, { sign: false });
  return shown === UNKNOWN ? null : `${report.currency} ${shown}`;
}

function reportSections(read: ReportRead): Section[] {
  if (read === 'unavailable') return [{ key: 'report', kind: 'text', title: 'Totals', items: [text('hidden', TOTALS_HIDDEN)] }];
  if (read === 'failed') return [{ key: 'report', kind: 'text', title: 'Totals', items: [text('failed', 'We couldn’t load the totals. Try again.')] }];
  const total = totalText(read);
  const out: Section[] = [
    {
      key: 'report',
      kind: 'facts',
      title: `Totals · version ${read.version}`,
      items: [
        total === null ? { id: 'eligible', label: 'Eligible total' } : fact('eligible', 'Eligible total', total),
        fact('version', 'Version', `Version ${read.version}`),
        fact('receipt', 'Your receipt', read.receipt_id === null ? 'None' : 'Recorded'),
      ],
    },
  ];
  const units = Object.entries(read.by_business_unit);
  if (units.length > 0) {
    out.push({
      key: 'report-units',
      kind: 'table',
      title: 'By business unit',
      columns: [
        { key: 'unit', label: 'Business unit', kind: 'text' },
        { key: 'total', label: `Total (${read.currency})`, kind: 'text' },
      ],
      items: units.map(([unit, amount], i): Item => {
        const shown = formatAmount(amount, { sign: false });
        return { id: `unit-${i}`, cells: [{ column: 'unit', text: unit }, { column: 'total', text: shown === UNKNOWN ? NOT_RECORDED : shown }] };
      }),
    });
  }
  return out;
}

export function previousReceiptSection(previous: NonNullable<Recovery['previous_receipt']>): Section {
  const items: Item[] = [text('withdrawn', `Totals version ${previous.version} were withdrawn ${formatDate(previous.withdrawn_at)}.`)];
  items.push(text('receipt', previous.receipt_id === null ? 'No receipt was recorded.' : `Receipt recorded ${previous.received_at === null ? NOT_RECORDED : formatDayTime(previous.received_at)}`));
  return { key: 'previous', kind: 'text', title: 'Already delivered', items };
}

/** What the page draws, in order: where it stands, the inputs, each run so far, the HR snapshot, the totals. */
export function payrollSections(r: Readback): Section[] {
  if (r.kind === 'unavailable') return [{ key: 'unavailable', kind: 'text', items: [text('unavailable', UNAVAILABLE)] }];
  if (r.kind === 'recovery') {
    if (r.failed) return [{ key: 'previous', kind: 'text', title: 'Already delivered', items: [text('failed', 'We couldn’t load the earlier receipt. Try again.')] }];
    return r.previous ? [previousReceiptSection(r.previous)] : [];
  }
  const { ops } = r;
  const out: Section[] = [];
  const where: Item[] = [];
  const finding = ops.finding.trim();
  const stage = ops.stage.trim();
  if (finding !== '' || stage !== '') where.push({ id: 'where', text: finding !== '' ? finding : stage, ...(finding !== '' && stage !== '' ? { label: stage } : {}) });
  const heading = r.request ? `Payroll run · ${r.request.period}` : 'Payroll run';
  if (r.request && r.request.reference.trim() !== '') where.push(text('reference', `Reference ${r.request.reference}`));
  out.push({ key: 'where', kind: 'text', title: heading, items: where });

  const rows: InputRow[] = ops.selected.input_ids.map((id) => r.inputs.find((i) => i.id === id) ?? { id, provider: null, version: null, status: null, counts: null });
  out.push({
    key: 'inputs',
    kind: 'table',
    title: 'Inputs',
    columns: [
      { key: 'provider', label: 'Input', kind: 'text' },
      { key: 'rows', label: 'Rows', kind: 'text' },
      { key: 'checks', label: 'Checks', kind: 'tag' },
    ],
    items: rows.map(inputRow),
  });
  if (r.inputsFailed) out.push({ key: 'inputs-failed', kind: 'text', items: [text('failed', 'We couldn’t load the input details. Try again.')] });

  ops.working.forEach((run) => out.push(runSection(run)));
  if (showHeldNotice(ops)) out.push({ key: 'held', kind: 'text', items: [text('held', HELD_NOTICE)] });

  const hr = ops.hr_receipt;
  if (hr === null) {
    if (ops.selected.hr_snapshot_id !== null) out.push({ key: 'hr', kind: 'text', title: 'HR staff snapshot', items: [text('none', NO_SNAPSHOT)] });
  } else {
    out.push({
      key: 'hr',
      kind: 'facts',
      title: `HR staff snapshot ${hr.snapshot_id}`,
      items: [fact('receipt', 'Receipt', hr.receipt_id === null ? 'Not confirmed' : 'Received', { ...(hr.receipt_id === null ? {} : { detail: `Receipt ${hr.receipt_id}` }), tag: { label: hr.receipt_id === null ? 'Not confirmed' : 'Received', tone: hr.receipt_id === null ? 'stopped' : 'verified' } })],
    });
  }
  if (r.report !== null) out.push(...reportSections(r.report));
  return out;
}

const tokenOk = (n: number | null | undefined): n is number => typeof n === 'number' && Number.isInteger(n) && n > 0;

/** The writes from the read, each carrying the read's own two revisions. A missing token disables the write; it is never sent as 0 or null. */
export function payrollCommands(r: Readback, ctx: Pick<LineContext, 'workId' | 'revision'> & { state?: string }): CommandDescriptor[] {
  if (r.kind !== 'run') return [];
  const { ops } = r;
  const url = `/api/v1/work/${ctx.workId}/payroll-operations`;
  const tokens = { expected_revision: ops.expected_revision, case_revision: ops.case_revision };
  const noToken = !tokenOk(ops.expected_revision) || !tokenOk(ops.case_revision) || ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const hr = ops.hr_receipt;
  const hold = hr === null ? { disabledReason: NO_SNAPSHOT } : {};
  const runs = STATIONS.map((kind) => makeCommand({ id: IDS[kind], label: RUN_WORDS[kind], url, tokens, action: 'working', fixed: { stage: kind }, successStatuses: [200], ...noToken }));
  const out = [...runs, makeCommand({ id: IDS.receive, label: 'Confirm I received it', url, tokens, action: 'receive_hr', fixed: { snapshot_id: hr?.snapshot_id ?? null }, successStatuses: [200], ...hold, ...noToken })];
  const work = `/api/v1/work/${ctx.workId}`;
  // review decisions: every approve or return needs a proof the person chooses from `review.proofs` (API 1.27); a read without it keeps them off
  out.push(makeCommand({ id: IDS.review, label: 'Review', url: `${work}/reviews`, tokens, action: null, fixed: { kind: 'payroll', operation_key: reviewKey() }, successStatuses: [200], ...(ops.review ? noToken : { disabledReason: NO_REVIEW_EVIDENCE }) }));
  const published = ops.publication_id;
  if (published === null && ops.working.some((w) => w.kind === 'aggregate' && w.status === 'complete')) out.push(makeCommand({ id: IDS.publish, label: 'Publish totals', url, tokens, action: 'publish', successStatuses: [200], ...noToken }));
  if (published !== null) {
    out.push(makeCommand({ id: IDS.withdraw, label: 'Withdraw totals', url, tokens, action: 'withdraw', fixed: { publication_id: published }, successStatuses: [200], ...(ops.withdrawal ? noToken : { disabledReason: NO_WITHDRAW_EVIDENCE }) }));
    out.push(makeCommand({ id: IDS.successor, label: 'Replace these totals', url, tokens, action: 'successor', fixed: { publication_id: published }, successStatuses: [200], ...noToken }));
  }
  const match = ops.working.find((w) => w.kind === 'match' && w.status === 'complete');
  if (match?.counts && ((match.counts.unmatched ?? 0) > 0 || match.counts.conflict > 0)) out.push(makeCommand({ id: IDS.correct, label: 'Ask HR to correct', url: `${work}/corrections`, tokens, action: null, fixed: { line: 'finance-payroll/v1' }, successStatuses: [200], ...noToken }));
  const restart = r.restart;
  if (restart && (ctx.state === 'cancelled' || ctx.state === 'followup_needed')) {
    const own = { expected_revision: restart.expected_revision, case_revision: restart.case_revision };
    const held = !tokenOk(own.expected_revision) || !tokenOk(own.case_revision) || ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
    out.push(makeCommand({ id: IDS.restart, label: 'Start a corrected run', url, tokens: own, action: 'restart', fixed: { request_id: restart.request_id, inputs: { input_ids: restart.selected.input_ids, hr_snapshot_id: restart.selected.hr_snapshot_id }, configuration_id: restart.configuration_id, instruction_key: restartKey() }, successStatuses: [200], ...held }));
  }
  const report = r.report;
  if (published !== null && report !== null && typeof report === 'object' && report.can_acknowledge && report.receipt_id === null) {
    out.push(makeCommand({ id: IDS.acknowledge, label: 'Confirm I received it', url: `${work}/aggregate-receipt`, tokens: {}, action: null, fixed: { publication_id: published }, successStatuses: [200] }));
  }
  return out;
}
