// 14 Dec 2026 (FL8 Cash forecast boards): the forecast line's work page as six stations (GET /work/{id}/forecast-stations) beside the existing
// forecast read (GET /work/{id}/forecast: the review roles, the disclosure, the actuals and the jobs). The review, the group review, the
// disclosure and the actuals are that read's own commands (features/forecast); the inputs and opening cash are the shared "station recorded"
// write. The page shows the months as the read gives them and works out nothing: unknown stays Unknown, never 0.
import type { paths } from '@/api/live-schema';
import type { LiveForecast } from '@/api/types';
import { nonempty, record, revision } from '@/api/validate';
import { forecastCommands } from '@/features/forecast/forecastCommands';
import type { CommandDescriptor, LineContext } from '@/features/workspace/adapter';

import { recordCommand } from '../line-stations/record';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
type StationBody = paths['/api/v1/work/{work_id}/station-record']['post']['requestBody']['content']['application/json'];
export type ForecastInputs = NonNullable<Extract<StationBody, { station: 'inputs' }>['payload']>;
export type ForecastRead = Get<'/api/v1/work/{work_id}/forecast-stations'>;
export type Readback = { st: ForecastRead; forecast: LiveForecast | null };
/** A row Finance added: `key` is null until it has been saved. */
export type AddedRow = { id: string; book_key?: string; key: string | null; direction: 'in' | 'out'; what: string; amount: string; unknown: boolean; expected_on: string; why: string };
export type FcStation = 'inputs' | 'opening' | 'review' | 'versions' | 'actuals' | 'roll';
export const STATIONS: FcStation[] = ['inputs', 'opening', 'review', 'versions', 'actuals', 'roll'];
export const SAVE_INPUTS = 'forecast-stations.inputs';
export const SAVE_OPENING = 'forecast-stations.opening';
export const RELEASE = 'forecast-stations.release';
export const ROLL = 'forecast-stations.roll';

const SCALE = 8;
/** A plain decimal text as whole 1e-8 units, so a sum is exact; text that is not an amount is null. */
export function units(value: unknown): bigint | null {
  if (typeof value !== 'string' || !/^-?\d+(\.\d{1,8})?$/.test(value.trim())) return null;
  const [whole, frac = ''] = value.trim().split('.');
  const negative = whole.startsWith('-');
  const n = BigInt(whole.replace('-', '') + frac.padEnd(SCALE, '0'));
  return negative ? -n : n;
}

/** The units back as plain decimal text. */
export function plainOf(n: bigint): string {
  const negative = n < 0n;
  const digits = (negative ? -n : n).toString().padStart(SCALE + 1, '0');
  const frac = digits.slice(-SCALE).replace(/0+$/, '');
  return `${negative ? '-' : ''}${digits.slice(0, -SCALE)}${frac ? `.${frac}` : ''}`;
}

type Owed = ForecastRead['in_books'][number];
export type BookPlacement = Owed & { draft: boolean };

export function remainder(item: Owed) {
  const balance = units(item.balance);
  const left = units(item.remaining);
  return balance !== null && left !== null && left >= 0n && left <= balance ? left : null;
}

// The server appends this sentence pair after any independent source warnings.
const EXCESS_SUFFIX = /(?:^| )The amount placed exceeds the book balance(?: by ₦\d+(?:\.\d+)?)?\. Correct the linked rows\.$/;

export function bookPlacement(item: Owed, edits: AddedRow[] | null): BookPlacement {
  const balance = units(item.balance);
  if (!edits || !item.direction || balance === null || remainder(item) === null) return { ...item, draft: false };
  // The editor owns the complete list, including resized or removed saved rows.
  const linked = edits.filter(row => row.book_key === item.key && row.direction === item.direction);
  const draft = linked.some(row => !row.key);
  let placed = 0n;
  for (const row of linked) {
    const amount = row.unknown ? null : units(row.amount);
    if (amount === null || amount < 0n) return { ...item, draft, added: false, remaining: '' };
    placed += amount;
  }
  const remaining = balance - placed;
  const sourceNote = item.excess ? item.note?.replace(EXCESS_SUFFIX, '') : item.note;
  const excessNote = remaining < 0n ? 'The amount placed exceeds the book balance. Correct the linked rows.' : null;
  return { ...item, draft, added: remaining === 0n, remaining: plainOf(remaining < 0n ? 0n : remaining),
    excess: remaining < 0n, note: [sourceNote, excessNote].filter(Boolean).join(' ') || null };
}

/** The exact sum of the amounts that are known; null when there is none. Unknown amounts are left out, never counted as 0. */
export function known(values: (string | null)[]): string | null {
  const parts = values.map(units).filter((n): n is bigint => n !== null);
  return parts.length === 0 ? null : plainOf(parts.reduce((a, b) => a + b, 0n));
}

/** Why the calculation can't use this amount, with the row's name when given; undefined when it can. Nothing is rounded. */
export function decimalsError(amount: string, places: number | null | undefined, name?: string): string | undefined {
  if (places === null || places === undefined) return;
  // With no amount and a name, the words alone are wanted: the caller has already found the row.
  if (!(name !== undefined && amount === '') && (amount.split('.')[1]?.replace(/0+$/, '').length ?? 0) <= places) return;
  const most = places === 0 ? 'whole amounts' : `at most ${places} decimal${places === 1 ? '' : 's'}`;
  return `Use ${most}${name === undefined ? '' : ` for ${name}`}.`;
}

/** Two amount texts are the same amount (or both unknown). */
export const sameAmount = (a: string | null | undefined, b: string | null | undefined) => units(a ?? null) === units(b ?? null);

/** The station the line is at, from the read's own stage and recordings. */
export function stationOf(st: ForecastRead): FcStation {
  // An approval that has to be given again before anything is sent is given at the review station.
  if (st.approve_again && st.can_review) return 'review';
  if (st.stage === 'rework' && st.can_review) return 'review';
  if (st.stage === 'source' || st.stage === 'rework') return st.inputs_saved === null || st.stage === 'rework' ? 'inputs' : st.opening_saved === null ? 'opening' : 'review';
  if (st.stage === 'review' && st.can_review) return 'review';
  if (st.stage === 'calculate' || st.stage === 'review') return st.inputs_saved === null ? 'inputs' : st.opening_saved === null ? 'opening' : 'review';
  if (st.stage === 'complete') return 'versions';
  return 'versions';
}

/** Holds the server words for developers, said for people. The stored text is never changed. */
const HOLDS: Record<string, string> = {
  'Forecast sources, actuals, matches, date or policy changed; calculate and review current evidence': 'The figures or rules behind this forecast changed. Work it out again, then review it.',
  'Configured policy holds this incomplete forecast': 'PSL’s rules hold this forecast until what is missing is in.',
  'Supplied support declaration authority changed; record a current authorized correction': 'Who may confirm some of the support has changed. Record a correction.',
};
/** The server's own refusal once the balances in the books differ from the ones this draft starts from. */
const BOOKS_MOVED = 'The balances in the books changed. Prepare the forecast from the corrected reading.';
/** The monthly page that prepares the fresh draft: the month whose closing balances this forecast starts from. Null while the books still agree. */
export function redraftPage(st: ForecastRead): string | null {
  if (st.hold !== BOOKS_MOVED || !st.inputs) return null;
  const [year, month] = st.inputs.as_of.split('-').map(Number);
  return `/finance/reports?period=${month === 1 ? `${year - 1}-12` : `${year}-${String(month - 1).padStart(2, '0')}`}`;
}
export function plainHold(hold: string | null): string | null {
  if (!hold) return null;
  return HOLDS[hold] ?? (/\b(native|exact|configured|digest|evidence|binding|readiness)\b/i.test(hold) ? 'Something here has to be checked before this can be approved.' : hold);
}

export function approvalCurrent(st: ForecastRead) {
  return st.review?.verdict === 'approve' && st.approval_current === true;
}

export function matchingRevisions({ st, forecast }: Readback) {
  return !!st && revision(st.expected_revision) && revision(st.case_revision) &&
    (forecast === null || (!!forecast && forecast.expected_revision === st.expected_revision && forecast.case_revision === st.case_revision));
}

const strings = (value: unknown) => Array.isArray(value) && value.every(v => typeof v === 'string');
const rows = (value: unknown) => Array.isArray(value) && value.every(record);
export function validForecastRead(pair: Readback) {
  if (!matchingRevisions(pair)) return false;
  const { st, forecast: f } = pair;
  if (!record(st.header) || !record(st.release) || !record(st.roll) || !strings(st.release.approvers)
      || !strings(st.asks) || !strings(st.recipients) || !rows(st.not_in) || !rows(st.unsettled) || !rows(st.weeks)
      || !rows(st.in_books) || !st.in_books.every(b => nonempty(b.key) && nonempty(b.account) && (b.note == null || typeof b.note === 'string'))) return false;
  const i = st.inputs;
  if (i !== null && (!i || !strings(i.months) || !strings(i.accounts) || !strings(i.omissions)
      || !rows(i.items) || !i.items.every(row => nonempty(row.key) && (row.added
        ? nonempty(row.label) && (row.why == null || typeof row.why === 'string') && (row.expected_on == null || typeof row.expected_on === 'string')
        : strings(row.changed)))
      || !rows(i.openings) || !i.openings.every(row => nonempty(row.account)))) return false;
  if (!f) return true;
  if (!strings(f.review_roles) || !rows(f.jobs) || !f.jobs.every(job => nonempty(job.status))) return false;
  const d = f.disclosure;
  if (d !== null && (!record(d) || !strings(d.row_keys) || !Array.isArray(d.recipient_ids) || !rows(d.oracle_choices) || !rows(d.decision_choices)
      || !strings(d.selected_rows) || !strings(d.selected_fields) || !strings(d.selected_metadata))) return false;
  return f.result === null || (!!f.result && rows(f.result.periods)
    && f.result.periods.every(p => typeof p.month === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(p.month)));
}

export function validDate(value: string) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

export function forecastStationCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  if (!validForecastRead(r)) return [];
  const out: CommandDescriptor[] = [];
  if (r.st.can_record) {
    // The server refuses these from an old revision, so one that may not have landed can be pressed again once the page is read again.
    out.push(...[recordCommand(SAVE_INPUTS, 'Save the inputs', 'inputs', ctx.workId, r.st), recordCommand(SAVE_OPENING, 'Save the opening cash', 'opening', ctx.workId, r.st)].map((c) => ({ ...c, refusedIfStale: true })));
  }
  if (!r.forecast || r.st.weeks.some(w => !validDate(w.from) || !validDate(w.to))) return out;
  if (approvalCurrent(r.st) && r.st.release.can_release) out.push(recordCommand(RELEASE, 'Approve the internal release', 'release', ctx.workId, r.st));
  if (r.st.roll.can_roll) out.push(recordCommand(ROLL, 'Roll the items', 'roll', ctx.workId, r.st));
  return [...out, ...forecastCommands(r.forecast, ctx)];
}

export type Month = { month: string; opening: string | null; inflow: string | null; outflow: string | null; closing: string | null };

/** The forecast's months as the result carries them; a period that is not a month row is left out. */
export function monthsOf(f: LiveForecast | null): Month[] {
  const periods = (f?.result as { periods?: unknown } | null | undefined)?.periods;
  if (!Array.isArray(periods)) return [];
  const text = (v: unknown) => (typeof v === 'string' && v !== '' ? v : null);
  return periods.flatMap((p) => {
    const o = p as Record<string, unknown> | null;
    const month = o && text(o.month);
    return month ? [{ month, opening: text(o.opening), inflow: text(o.inflow), outflow: text(o.outflow), closing: text(o.closing) }] : [];
  });
}
