// F-109: words and mappers for the payroll-corrections page. Presentation only: no amount is added, reformatted or compared,
// a value the API leaves null reads "Not recorded", and nothing here decides who may see or do anything.
import { ApiError, networkError, type ApiErrorKind } from '@/api/errors';
import { formatDayMonth, formatDayTime } from '@/components';

import type { Correction, HrDisclosure, HrList, Pending, SnapshotRows, Verdict } from './types';

export const NOT_RECORDED = 'Not recorded';
export const NOT_KNOWN = 'Not known';
export const NO_ACCESS = 'This isn’t available to you.';
export const NO_ACTION = 'You can’t decide corrections here';
export const NO_PROOF = 'No proof is available to attach.';
export const UNCERTAIN_DECIDE = 'We couldn’t confirm. Check before trying again.';
export const UNCERTAIN_RECEIPT = 'We couldn’t confirm that this happened. Check the page before trying again.';
export const STALE_TEXT = 'This changed while you were looking. Check it and decide again.';
export const REFRESH_FAILED = 'Recorded. We couldn’t refresh the list.';

export const VERDICTS: { value: Verdict; label: string }[] = [
  { value: 'approve', label: 'Approve' },
  { value: 'return', label: 'Return' },
  { value: 'reject', label: 'Reject' },
];

const FIELD_WORDS: Record<string, string> = {
  employee_id: 'Employee ID',
  bu: 'Business unit',
  effective_from: 'Effective from',
  effective_until: 'Effective until',
  role: 'Role',
  monthly_pay: 'Monthly pay',
  currency: 'Currency',
  gross_pay: 'Gross pay',
  deductions: 'Deductions',
  bank_account: 'Bank account',
  home_address: 'Home address',
  date_of_birth: 'Date of birth',
};
export const fieldWord = (field: string) => FIELD_WORDS[field] ?? field;

/** What a decision reads as, from the re-read's `decision` value. */
export const DECISION_WORDS: Record<string, string> = { response: 'Approved', correction_return: 'Returned', correction_reject: 'Rejected' };

export type PendingRow = { id: number; contractId: number; snapshotId: number; title: string; requested: string };

/** The waiting list as the page draws it: ids as given, the date as "10 Nov", nothing counted or sorted. */
export function pendingRows(pending: Pending[]): PendingRow[] {
  return pending.map((p) => ({ id: p.id, contractId: p.contract_id, snapshotId: p.snapshot_id, title: `Correction #${p.id}`, requested: `Requested ${formatDayMonth(p.requested_at)}` }));
}

/** The disclosure's correction entry for a request: by id; its successor is passed on only when the API gives one. */
export const matchingCorrection = (d: HrDisclosure | null, requestId: number): Correction | undefined => d?.corrections.find((c) => c.id === requestId);


/** Why Record decision cannot be pressed, from the read alone; null when nothing stops it. */
export function decideBlock(list: Pick<HrList, 'actions' | 'proofs'>): string | null {
  if (!list.actions.includes('decide_correction')) return NO_ACTION;
  if (list.proofs.decide_correction.length === 0) return NO_PROOF;
  return null;
}

export const proofLabel = (p: { id: number; version: number }) => `Evidence ${p.id} (v${p.version})`;

/** "As of 30 Nov 09:00": when this page last read the list. */
export const asOfLine = (at: Date) => `As of ${formatDayTime(at)}`;

export const completenessWord = (c: SnapshotRows['completeness']) => (c === 'complete' ? 'Complete' : c === 'partial' ? 'Partial' : NOT_KNOWN);
export const totalWord = (n: unknown) => (typeof n === 'number' ? `${n} rows` : 'Unknown');

export type RowTable = { columns: { field: string; header: string }[]; rows: string[][] };

/** Columns are exactly `fields[]` (a restricted field only when some row carries a value for it); a null or missing cell reads "Not recorded". Values are text as given. */
export function rowTable(body: Pick<SnapshotRows, 'fields' | 'rows'>): RowTable {
  const restricted = new Set(['bank_account', 'home_address', 'date_of_birth']);
  const rows = body.rows as Record<string, string | null | undefined>[];
  const fields = body.fields.filter((f) => !restricted.has(f) || rows.some((r) => r[f] !== null && r[f] !== undefined));
  return { columns: fields.map((f) => ({ field: f, header: fieldWord(f) })), rows: rows.map((r) => fields.map((f) => r[f] ?? NOT_RECORDED)) };
}

/** What a failed read or write says. A 403 never shows the server's reason; a 422 shows the first field message. */
export function writeMessage(error: ApiError, uncertain: string): string {
  const kind: ApiErrorKind = error.kind;
  if (kind === 'csrf') return 'Your session was refreshed. Press the button again.';
  if (kind === 'forbidden') return NO_ACCESS;
  if (kind === 'not_found') return 'This record is unavailable.';
  if (kind === 'stale') return STALE_TEXT;
  if (kind === 'invalid') return error.fields[0]?.message ?? error.message;
  if (kind === 'rate_limited' || error.status === 503) return 'Try again shortly.';
  if (kind === 'unauthenticated') return error.message;
  return uncertain;
}

/** A write whose answer may have been lost: the same key is sent again on the next press. */
export const answerLost = (error: ApiError) => error.kind === 'network' || (error.kind === 'server' && error.status !== 503) || error.kind === 'read_limited';

/** Anything thrown is an ApiError; anything else is a lost answer. */
export const asApiErrorOf = (e: unknown): ApiError => (e instanceof ApiError ? e : networkError());
