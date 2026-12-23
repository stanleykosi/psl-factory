// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's eight stations on the accounting read and the stations read, pure.
// Line up (Chidi's mapping, and its working state), Adjustments, Review (the Finance reviewer's decision), Notes, Balance sheet, Budget,
// Income breakdown and Publish (the Finance Lead's decision, then the factory's sending and receipt check). Nothing here says who may act (the
// reads' flags do); an unknown value reads "Not known yet" or "Not recorded", never 0, and a missing report line reads "Not matched".
import { naira as nairaOf } from '@/features/finance/naira';
import { accountingBoard } from '@/features/accounts-intake/publishModel';
import type { Readback } from '@/features/accounts-intake/accountingAdapter';
import type { MappingRow } from '@/features/accounts-intake/model';
import type { AgentStep } from '@/components';

export type Station = 'lineup' | 'adjustments' | 'review' | 'notes' | 'balance' | 'budget' | 'breakdown' | 'verify';
export const STATIONS: Station[] = ['lineup', 'adjustments', 'review', 'notes', 'balance', 'budget', 'breakdown', 'verify'];

/** What a person recorded at a station: its version (the token the next save sends), the data, who and when. */
export type Rec<T> = { version: number; data: T; by: string; at: string } | null;
export type Choice = { account: string; report_line: string | null; suggested?: string | null; why?: string | null };
/** Chidi's suggestion for one account with no report line, and the reason she gives. */
export type Suggestion = { account: string; report_line: string; why: string };
/** An attached Excel file: its record's version, who and when, and what the page says about it (tabs and lookups, or filled rows). */
export type FileRec = { version: number; data: { upload: number; name: string; size: number; sha256: string; tabs: number; lookups: number; rows: number }; by: string; at: string } | null;
/** `month` is there for an income or cost line drafted from the books: `total` is then the year so far and `month` the month's own (null: not known). */
export type NoteRow = { name: string; accounts: number; total: string | null; unknown: number; month?: string | null };
export type Movement = { label: string; change: string | null; reason: string };
export type AdjustmentRow = { id: number; selected: boolean; reference: string; kind: string; note: string; lines: { account: string; amount: string }[]; balances: boolean; net: string | null };
export type BalanceLine = { label: string; amount: string | null };
export type IncomeRow = { client: string; amount: string | null };
export type IncomeMove = { to: string; amount: string; kind: string; why: string };
export type StationsRead = {
  worked: boolean;
  records: {
    lineup: Rec<{ choices: Choice[] }>;
    adjustments: Rec<{ adjustment_ids: number[]; movements: Movement[] }>;
    notes: Rec<{ notes: NoteRow[]; unmatched: { account: string; amount: string | null }[]; remark: string }>;
    balance: Rec<{ assets: BalanceLine[]; liabilities: BalanceLine[]; equity: BalanceLine[] }>;
    budget: Rec<{ budget: number; reference: string }>;
    breakdown: Rec<{ rows: IncomeRow[]; moves: IncomeMove[]; trial_balance_income: string | null }>;
    publish: Rec<{ published: boolean }>;
  };
  can: Record<'lineup' | 'adjustments' | 'notes' | 'balance' | 'budget' | 'breakdown' | 'publish', boolean>;
  held: Record<string, string[]>;
  accounting_basis: string | null;
  period: string | null;
  mapped_rows: number | null;
  report_lines: string[];
  unmatched: { account: string; amount: string | null }[];
  notes: NoteRow[];
  adjustments: AdjustmentRow[];
  available_adjustments: number[];
  balance: { assets: string | null; liabilities: string | null; equity: string | null; liabilities_and_equity: string | null; difference: string | null } | null;
  budget: { reference: string; version: number; rows: { line: string; actual: string | null; budget: string | null; difference: string | null }[]; findings: string[]; rows_without_unit: number } | null;
  breakdown: { rows: IncomeRow[]; total: string | null; moves: IncomeMove[] } | null;
  publish_ready: boolean;
  publish_why_not: string | null;
  work_revision: number;
  suggestions: Suggestion[];
  files: { workbook: FileRec; income_detail: FileRec };
  /** The reviewer's return, once the work is sent back. */
  returned: { verdict: string; part: string; note: string; by: string; at: string } | null;
  recipients: { name: string; received_at: string | null }[];
  finance_lead: string | null;
};

/** ₦ with thousands grouped; an unknown figure is never 0. */
export const naira = (value: string | null | undefined) => nairaOf(value, NOT_YET);

/** The records saved so far, as station keys (the station row's "Done"). */
export const savedStations = (s: StationsRead | null) => new Set(s ? (Object.keys(s.records) as (keyof StationsRead['records'])[]).filter((k) => s.records[k] !== null) : []);
export const NOT_YET = 'Not known yet';
/** The accounting read with the stations read beside it (null when it could not be read: the older stations still draw). */
export type Back = Readback & { stations?: StationsRead | null };
export const NOT_MATCHED = 'Not matched';

export const VERDICT_WORDS = { approve: 'Approve', return: 'Send back', reject: 'Reject' } as const;

/** The station the reader lands on: the one the read is at. A reviewer with a review to claim or decide lands on Review; a work not sent
 *  for review is at Line up; after that the first station with no record, then Publish. */
export function stationOf(r: Back): Station {
  const board = accountingBoard(r.work);
  const s = r.stations ?? null;
  if (board === 'publishing' || board === 'uncertain' || board === 'verified') return 'verify';
  if (s?.returned) return 'review';
  if (board === 'reviews' && r.work.tasks.some((t) => t.can_decide || t.can_claim)) return 'review';
  if (s === null) return board === 'reviews' ? 'review' : board === 'drafting' ? 'verify' : 'lineup';
  if (!s.worked) return board === 'reviews' ? 'review' : board === 'drafting' ? 'verify' : 'lineup';
  if (s.records.adjustments === null) return 'adjustments';
  if (board === 'reviews') return 'review';
  return (['notes', 'balance', 'budget', 'breakdown'] as const).find((k) => s.records[k] === null) ?? 'verify';
}

/** Chidi has not finished lining the accounts up: no mapping and no review has been opened. */
export const lining = (r: Readback): boolean => r.work.mapping_id === null && r.work.tasks.length === 0 && r.work.review_stations.length === 0;

/** The working state's step list, from what the read really carries (no counts are served, so none is drawn). */
export function lineupSteps(r: Readback): AgentStep[] {
  const w = r.work;
  const flags = [w.source_id !== null, w.mapping_id !== null, w.mapping_id !== null, w.tasks.length > 0 || w.review_stations.length > 0];
  const words = ['Picking the trial balance', 'Picking the approved mapping', 'Matching every account to a report line', 'Opening the review for the Finance reviewer'];
  const at = flags.findIndex((f) => !f);
  return words.map((text, i) => ({ text, status: flags[i] ? 'done' : i === at ? 'now' : 'next' }));
}

/** Matched and not matched, from the rows read (a page of at most 100 rows: `more` says there are others, so the counts are "at least"). */
export function matchOf(rows: MappingRow[]) {
  const unmatched = rows.filter((x) => x.report_line === null || x.report_line.trim() === '');
  return { total: rows.length, matched: rows.length - unmatched.length, unmatched };
}

/** The task the receipt's one action belongs to: the first the reader can claim or decide. */
export function firstTask(r: Readback) {
  return r.work.tasks.find((t) => t.can_decide) ?? r.work.tasks.find((t) => t.can_claim) ?? null;
}

/** Parts reviewed: approved subjects over all subjects. */
export function partsOf(r: Readback) {
  const subjects = r.work.review_stations.flatMap((s) => s.subjects);
  return { total: subjects.length, approved: subjects.filter((s) => s.status === 'approved').length };
}

// ---- exact sums for the running summaries (the server's own sums are the record; these only update the page as you type) ----
const SCALE = 8;
/** A plain decimal string as whole units of 10^-8, or null when it is empty or not a number (an unknown figure, never 0). */
export function units(value: string | null | undefined): bigint | null {
  const raw = (value ?? '').trim();
  if (!/^-?(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,8})?|\.\d{1,8})$/.test(raw)) return null;
  const text = raw.replaceAll(',', '');
  const [whole, frac = ''] = text.replace('-', '').split('.');
  const n = BigInt(whole + frac.padEnd(SCALE, '0'));
  return text.startsWith('-') ? -n : n;
}
export function plain(n: bigint): string {
  const sign = n < 0n ? '-' : '';
  const digits = (n < 0n ? -n : n).toString().padStart(SCALE + 1, '0');
  const frac = digits.slice(-SCALE).replace(/0+$/, '');
  return `${sign}${digits.slice(0, -SCALE)}${frac ? `.${frac}` : ''}`;
}
/** The sum of the known amounts; null as soon as any amount is unknown. */
export function sumOf(values: (string | null | undefined)[]): string | null {
  if (!values.length) return null;
  let total = 0n;
  for (const value of values) {
    const part = units(value);
    if (part === null) return null;
    total += part;
  }
  return plain(total);
}
export function minus(a: string | null, b: string | null): string | null {
  const left = units(a);
  const right = units(b);
  return left === null || right === null ? null : plain(left - right);
}
