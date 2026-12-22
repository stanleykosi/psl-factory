// F-108: restricted payroll inputs (SCR-09) and matching (SCR-18). Pure functions: the words, the row and report mappers, the request
// bodies and the checks made before a file is sent. Nothing here reads a network or keeps a value. A staff name, staff ID or amount
// only ever passes through these functions on its way to the protected page that fetched it; no error text is built from one.
import type { ApiError } from '@/api/errors';
import type { PayrollCreateBody, PayrollInput, PayrollInputs, PayrollOperations, PayrollProviderOption, PayrollReport, PayrollRow } from '@/api/types';
import { formatAmount, PROOF_MAX_BYTES, UNKNOWN } from '@/components';
import { isoFromLocal } from '@/features/accounts-intake/model';

export const TEXT = {
  restricted: 'Payroll is restricted. You aren’t admitted to this payroll record.',
  notFound: 'This payroll record wasn’t found.',
  signedOut: 'You’re signed out.',
  loadFailed: 'We couldn’t load this page. Try again.',
  noRequests: 'No payroll requests yet.',
  uncertain: 'We couldn’t confirm that this happened. Check the page before trying again.',
  changed: 'This changed while you were working. Reload to see the latest.',
  csrf: 'Press the button again.',
  shortly: 'Try again shortly.',
  denied: 'You aren’t admitted to do this.',
  unreadable: 'Sent. We couldn’t reload the page; reload it to see what changed.',
  restrictedNote: 'Individual pay is restricted.',
  nothingChanged: 'Nothing was imported and nothing was changed.',
  noCounts: 'Counts aren’t available yet.',
  noNeeds: 'No payroll need is recorded yet.',
  needsUnavailable: 'The recorded payroll needs are not available yet, so a request cannot be started.',
  referenceUsed: 'A request with this reference already exists.',
} as const;

/** A positive whole number from a route segment, or null (the page then says the record wasn't found). */
export function parseId(segment: string): number | null {
  return /^[1-9]\d{0,9}$/.test(segment) ? Number(segment) : null;
}

// ---- failures ----

export type Failure = { kind: 'signed_out' | 'gone' | 'denied' | 'changed' | 'csrf' | 'invalid' | 'retry' | 'refused' | 'uncertain'; text: string; fields: Record<string, string> };

/** What the person is told after a failed write. A 403 never shows the server's reason; a 5xx or a lost answer may have happened. */
export function failureOf(error: ApiError): Failure {
  const none = {};
  switch (error.kind) {
    case 'unauthenticated':
      return { kind: 'signed_out', text: TEXT.signedOut, fields: none };
    case 'not_found':
      return { kind: 'gone', text: TEXT.notFound, fields: none };
    case 'forbidden':
      return { kind: 'denied', text: TEXT.denied, fields: none };
    case 'stale':
      return { kind: 'changed', text: TEXT.changed, fields: none };
    case 'csrf':
      return { kind: 'csrf', text: TEXT.csrf, fields: none };
    case 'invalid': {
      // the server's own words are shown only for a field of the person's own form
      const fields: Record<string, string> = {};
      for (const f of error.fields) fields[f.name] = fields[f.name] ? `${fields[f.name]} ${f.message}` : f.message;
      return { kind: 'invalid', text: error.fields.length > 0 ? 'Check the highlighted fields and try again.' : 'That wasn’t accepted. Check the form and try again.', fields };
    }
    case 'bad_request':
      return { kind: 'refused', text: 'We could not read that. Reload and try again.', fields: none };
    case 'rate_limited':
    case 'read_limited':
      return { kind: 'retry', text: TEXT.shortly, fields: none };
    case 'too_large':
    case 'unsupported':
      return { kind: 'refused', text: error.message, fields: none };
    default:
      return { kind: 'uncertain', text: TEXT.uncertain, fields: none };
  }
}

/** What a read that failed says; a 403 and a 404 are the two refusal blocks, every other failure is "Try again". */
export const refusalOf = (error: ApiError): 'restricted' | 'not_found' | null => (error.kind === 'forbidden' ? 'restricted' : error.kind === 'not_found' ? 'not_found' : null);

// ---- amounts and codes ----

/** An amount as served; a missing or unreadable one reads "Unknown", never 0. */
export function amountText(value: string | null | undefined): string {
  return value === null || value === undefined ? UNKNOWN : formatAmount(value, { sign: false });
}

/** The wording the API served for a code, else null (the raw code is shown muted, never reworded). */
export function codeWords(code: string, findings: { code: string; message: string }[]): string | null {
  return findings.find((f) => f.code === code)?.message ?? null;
}

// ---- inputs (SCR-09) ----

export type InputView = { id: number; provider: string; version: number; label: string; tone: 'done' | 'waiting' | 'neutral'; created: string; replaces: string | null; codes: { code: string; text: string | null }[] };

/** One row per input: provider, version, accepted or held, time, "Replaces version N" and the codes as served. */
export function inputViews(inputs: PayrollInput[]): InputView[] {
  return inputs.map((i) => {
    const earlier = i.replaces_input_id === null ? undefined : inputs.find((x) => x.id === i.replaces_input_id);
    return {
      id: i.id,
      provider: i.provider,
      version: i.version,
      label: !i.accepted ? 'Refused' : i.status === 'held' ? 'Held' : 'Accepted',
      tone: !i.accepted ? 'neutral' : i.status === 'held' ? 'waiting' : 'done',
      created: i.created_at,
      replaces: i.replaces_input_id === null ? null : earlier ? `Replaces version ${earlier.version}` : 'Replaces an earlier file',
      codes: i.codes.map((code) => ({ code, text: codeWords(code, i.findings) })),
    };
  });
}

/** The newest accepted input of each provider, for the start button. */
export function newestAccepted(inputs: { id: number; provider: string; version: number }[], providers: string[]): Record<string, number | null> {
  const out: Record<string, number | null> = {};
  for (const p of providers) {
    const mine = inputs.filter((i) => i.provider === p).sort((a, b) => b.version - a.version);
    out[p] = mine[0]?.id ?? null;
  }
  return out;
}

// ---- the file check and the upload body ----

export type UploadForm = { provider: string; file: File | null; sourceVersion: string; extractedAt: string; completeness: '' | 'complete' | 'partial' | 'unknown'; controlTotal: string; replacesId: string };
export const emptyUpload = (provider = ''): UploadForm => ({ provider, file: null, sourceVersion: '', extractedAt: '', completeness: '', controlTotal: '', replacesId: '' });

export const extensionOf = (name: string): string => (name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '');

/** Why a file is not sent: over the limit, or a format the provider does not list. The service stays the final rule. */
export function refuseUpload(file: Pick<File, 'name' | 'size'>, option: Pick<PayrollProviderOption, 'formats'> | undefined): string | null {
  if (file.size > PROOF_MAX_BYTES) return 'That file is too large.';
  if (!option || !(option.formats as string[]).includes(extensionOf(file.name))) return `That file type isn’t accepted. Use ${option ? option.formats.join(', ') : 'a listed format'}.`;
  return null;
}

/** The multipart body. Optional fields are left out unless filled; a control total that is empty stays empty (unknown). */
export function uploadBody(form: UploadForm, revision: number, operationKey: string): FormData | null {
  if (!form.file || form.provider === '') return null;
  const body = new FormData();
  body.append('revision', String(revision));
  body.append('provider', form.provider);
  body.append('operation_key', operationKey);
  body.append('file', form.file);
  if (form.sourceVersion.trim() !== '') body.append('source_version', form.sourceVersion.trim());
  const at = isoFromLocal(form.extractedAt);
  if (at !== null) body.append('extracted_at', at);
  if (form.completeness !== '') body.append('completeness', form.completeness);
  if (form.controlTotal.trim() !== '') body.append('control_total', form.controlTotal.trim());
  if (form.replacesId !== '') body.append('replaces_input_id', form.replacesId);
  return body;
}

/** The expected sheet name of the provider's templates as served, or null (the block is then not drawn). */
export function expectedSheet(option: PayrollProviderOption | undefined): string | null {
  return option?.templates.find((t) => t.sheet !== null && t.sheet.trim() !== '')?.sheet ?? null;
}

// ---- the request form ----

export type CreateForm = { reference: string; entity: string; period: string; currency: string; providerA: string; providerB: string; evidenceId: string };
export const emptyCreate = (): CreateForm => ({ reference: '', entity: '', period: '', currency: '', providerA: '', providerB: '', evidenceId: '' });

export const CURRENCY_WORDS: Record<string, string> = { NGN: 'Nigerian naira', USD: 'US dollar' };

/** A recorded need's kind in plain words ("bu_staff_cost" → "Business unit staff cost"). */
export const needWords = (kind: string) => kind.replace(/_/g, ' ').replace(/\bbu\b/g, 'business unit').replace(/^./, (c) => c.toUpperCase());

/** Why the request cannot be sent yet, or null. */
export function createHeld(f: CreateForm): string | null {
  if ([f.reference, f.entity, f.period, f.currency, f.providerA, f.providerB].some((v) => v.trim() === '')) return 'Fill in every field first.';
  if (f.providerA.trim() === f.providerB.trim()) return 'Name two different providers.';
  if (!/^[1-9]\d*$/.test(f.evidenceId.trim())) return 'Choose a payroll need first.';
  return null;
}

export function createBody(f: CreateForm, revision: number): PayrollCreateBody | null {
  if (createHeld(f) !== null) return null;
  return {
    revision,
    reference: f.reference.trim(),
    metadata: { entity: f.entity.trim(), period: f.period.trim(), currency: f.currency.trim().toUpperCase(), providers: [f.providerA.trim(), f.providerB.trim()], purpose: 'bu_staff_cost' },
    evidence_id: Number(f.evidenceId.trim()),
  };
}

// ---- starting the run ----

export type StartBody = { line: 'finance-payroll/v1'; case_id: string; case_revision: number; idempotency_key: string; reference: string; intake: { request_id: number; inputs: { input_ids: number[]; hr_snapshot_id: number | null } } };

export function startBody(caseId: string, caseRevision: number, key: string, reference: string, requestId: number, inputIds: number[], snapshotId: number | null): StartBody {
  return { line: 'finance-payroll/v1', case_id: caseId, case_revision: caseRevision, idempotency_key: key, reference, intake: { request_id: requestId, inputs: { input_ids: inputIds, hr_snapshot_id: snapshotId } } };
}

const total = (ready: (number | null)[]) => ready.reduce<number>((a, b) => a + (b ?? 0), 0);

/** "Continue to matching", with a row count only when a ready count was served for every selected input. */
export function continueLabel(ready: (number | null)[]): string {
  return ready.length > 0 && ready.every((n): n is number => typeof n === 'number') ? `Continue to matching · ${total(ready)} ${total(ready) === 1 ? 'row' : 'rows'}` : 'Continue to matching';
}

// ---- rows (the protected reads) ----

export type HeldRowView = { key: string; row: string; what: string[]; result: string; amount: string };

/** One problem row: where it is, what is wrong as served (never composed), "Held", and the amount (a held row's source amount as served; unknown reads "Unknown"). */
export function heldRowView(r: PayrollRow): HeldRowView {
  const what = r.findings.length > 0 ? r.findings : r.codes;
  const shown = r.quarantined ? r.source_amount : (r.amount ?? r.source_amount);
  return { key: `held-${r.position}`, row: `Row ${r.data_row ?? r.position}`, what, result: 'Held', amount: amountText(shown) };
}

export type RunRowView = { key: string; employee: string; component: string; amount: string; unit: string; result: string };

/** One matching row: only served fields; a business unit that is not served reads "Unknown". */
export function runRowView(r: PayrollRow): RunRowView {
  const result = r.quarantined ? 'Held' : r.ready ? 'Ready' : (r.findings.length > 0 ? r.findings : r.codes).join(' · ') || 'Held';
  return { key: `row-${r.position}`, employee: r.employee, component: r.component, amount: amountText(r.amount), unit: r.bu === null ? UNKNOWN : r.bu, result };
}

/** The row's key for a name check, only when it has one (it goes in a request body, never a URL). */
export const rowKeyOf = (r: PayrollRow): string | null => r.row_ref;

// ---- the match counts (from payroll-operations) ----

const COUNT_WORDS: [string, string][] = [['total', 'Staff rows'], ['matched', 'Matched'], ['unmatched', 'Unmatched'], ['conflict', 'Conflict'], ['held', 'Held']];

/** The counts of the match run: a figure for each key the API sent (a null figure reads "Unknown"); null when no counts were served. */
export function matchingRun(ops: PayrollOperations, runId: number, requestId: number) {
  return ops.request_id === requestId && ops.working.some((run) => run.kind === 'match' && run.id === runId);
}

export function matchCounts(ops: PayrollOperations, runId?: number): { label: string; value: string }[] | null {
  const run = ops.working.find((w) => w.kind === 'match' && (runId === undefined || w.id === runId));
  const c = run?.counts;
  if (!c || typeof c !== 'object') return null;
  const out = COUNT_WORDS.filter(([key]) => key in c).map(([key, label]) => ({ label, value: typeof (c as Record<string, unknown>)[key] === 'number' ? String((c as Record<string, number>)[key]) : UNKNOWN }));
  return out.length > 0 ? out : null;
}

// ---- the report (Finance's view) ----

export type ReportView = { heading: string; rows: { unit: string; amount: string }[]; total: string; currency: string };

/** One row per unit the API listed, never one it did not; a total or amount that is not a number reads "Unknown". No staff count. */
export function reportView(r: PayrollReport): ReportView {
  return {
    heading: `${r.period} staff costs by business unit`,
    rows: Object.entries(r.by_business_unit).map(([unit, amount]) => ({ unit, amount: amountText(amount) })),
    total: amountText(r.eligible_total),
    currency: r.currency,
  };
}

// ---- name checks ----

/** The words for a comparison's result. */
export const RESULT_WORDS = { awaiting_source: 'Waiting for the other side’s name', same: 'Names match', different: 'Names differ' } as const;

export type NameFlags = { configured: boolean; can_compare: boolean; can_route_difference: boolean; attestation_sides: ('payroll' | 'hr')[] };

/** What the name-check area may draw: nothing at all unless it is configured; each control by its own flag. */
export function nameControls(flags: NameFlags, result: keyof typeof RESULT_WORDS | undefined) {
  if (!flags.configured) return { any: false, compare: false, route: false, sides: [] as ('payroll' | 'hr')[] };
  return { any: true, compare: flags.can_compare, route: flags.can_route_difference && result === 'different', sides: flags.attestation_sides };
}

export type { PayrollInputs };
