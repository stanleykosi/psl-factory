// F-105: management accounts (SCR-53), pure. The live shapes, the words, and the bodies of the writes. Presentation and body
// building only: whether a file is held, may have its units confirmed or may start the line is the server's flags, never derived
// from `status`. Unknown reads "Unknown" or "Not recorded", never 0; an empty control total is sent as null ("Not given").
import type { paths } from '@/api/live-schema';
import { ApiError } from '@/api/errors';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type IntakeRead = Get<'/api/v1/projects/{case_id}/accounting-intake'>;
export type Submission = IntakeRead['submissions'][number];
export type ExtractRef = IntakeRead['extracts'][number];
export type MappingRead = Get<'/api/v1/projects/{case_id}/accounting-mappings/{mapping_id}'>;
export type MappingRow = MappingRead['rows'][number];
export type AccountingRead = Get<'/api/v1/work/{work_id}/accounting'>;
export type Completeness = 'complete' | 'partial' | 'unknown';
export type Unit = 'major_currency' | 'thousands_currency' | 'millions_currency';

export const TEXT = {
  noneYet: 'No trial balances submitted yet.',
  heldHead: 'The file wasn’t accepted.',
  replaced: 'Replaced by a newer submission',
  unitsNote: 'This is a new submission of the same file; the first one stays held.',
  unitsHelp: 'Check one total against the source before you confirm.',
  notGiven: 'Not given',
  notRecorded: 'Not recorded',
  notPosted: 'Not posted to the ledger',
  ledgerUnknown: 'Ledger status unknown',
  unavailable: 'This record is unavailable.',
  changedSubmit: 'This changed while you were working. Check and submit again.',
  changedTry: 'This changed while you were working. Check and try again.',
  uncertain: 'We couldn’t confirm that this happened. Check the page before trying again.',
  csrf: 'Press submit again.',
  csrfPress: 'Press the button again.',
  shortly: 'Try again shortly.',
  noEvidence: 'No evidence is available to attach.',
  notEvidenceYet: 'This file is not yet recorded as evidence.',
  noPaging: 'More rows exist and can’t be paged from here.',
} as const;

export const IDS = { recheck: 'accounting.recheck_reviewers', reassess: 'accounting.reassess', upload: 'accounting.upload' } as const;

// ---- the list ----

/** Newest first: the highest id first. */
export const newestFirst = (subs: Submission[]): Submission[] => [...subs].sort((a, b) => b.id - a.id);

/** The backend's free text, as sent, with its first letter capitalised (A9). */
export const statusWord = (status: string): string => (status === '' ? 'Unknown' : status.charAt(0).toUpperCase() + status.slice(1));

export type FindingRow = { key: string; code: string | null; message: string; where: string | null };

/** One row per finding_details item; when there are none, one row per findings string. Nothing is dropped. */
export function findingRows(s: Pick<Submission, 'findings' | 'finding_details'>): FindingRow[] {
  if (s.finding_details.length > 0) {
    return s.finding_details.map((d, i) => ({
      key: `${i}-${d.code}`,
      code: d.code,
      message: d.message,
      where: d.line !== null ? `Line ${d.line}` : d.field !== null ? `Field ${d.field}` : null,
    }));
  }
  return s.findings.map((message, i) => ({ key: `${i}`, code: null, message, where: null }));
}

/** Held: it has findings and no accepted source. */
export const isHeld = (s: Submission): boolean => findingRows(s).length > 0 && s.source_id === null;

export const findingsLine = (n: number): string => `${n} ${n === 1 ? 'finding' : 'findings'}. Nothing has started.`;

export const unitOptions = (currency: string | null) => [
  { value: 'major_currency', label: currency === 'NGN' ? 'Naira' : 'Whole units' },
  { value: 'thousands_currency', label: 'Thousands' },
  { value: 'millions_currency', label: 'Millions' },
];
const UNIT_WORDS: Record<string, string> = { major_currency: 'Whole units', thousands_currency: 'Thousands', millions_currency: 'Millions' };
/** The unit in words; a unit the page does not know is shown as sent. */
export const unitWord = (unit: string | null | undefined): string => (unit ? (UNIT_WORDS[unit] ?? unit) : 'Unknown');

export const extractLabel = (e: ExtractRef): string => `Evidence ${e.id} · version ${e.version} · ${e.kind}`;

// ---- the submit form ----

export type SubmitForm = {
  reference: string;
  entity: string;
  period: string;
  currency: string;
  basis: string;
  extractedAt: string;
  completeness: Completeness | '';
  controlTotal: string;
  evidenceId: string;
  sourceEvidenceId: string;
};
export const emptySubmit = (): SubmitForm => ({ reference: '', entity: '', period: '', currency: '', basis: '', extractedAt: '', completeness: '', controlTotal: '', evidenceId: '', sourceEvidenceId: '' });

const filled = (v: string) => v.trim() !== '';
/** "2026-11-17T14:30" typed in Lagos time (no daylight saving), as an ISO instant. Null when it is not a date and time. */
export function isoFromLocal(local: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(local)) return null;
  const at = new Date(`${local}:00+01:00`);
  return Number.isNaN(at.getTime()) ? null : at.toISOString();
}
/** Empty is null ("Not given"), never "0". */
export const controlTotalOf = (value: string): string | null => (filled(value) ? value.trim() : null);

/** Why the form can't be sent yet, or null. The server stays the final rule. */
export function submitHeld(form: SubmitForm, uploaded: boolean, extracts: ExtractRef[]): string | null {
  if (!filled(form.evidenceId)) return uploaded ? TEXT.notEvidenceYet : 'Choose the trial balance file.';
  if (!filled(form.sourceEvidenceId)) return 'Choose the source evidence.';
  if (!filled(form.reference) || form.reference.length > 160) return 'Give a reference of up to 160 characters.';
  if (!filled(form.entity) || !filled(form.basis)) return 'Fill in the entity and the accounting basis.';
  if (!/^\d{4}-\d{2}$/.test(form.period.trim())) return 'Write the period as YYYY-MM.';
  if (!/^[A-Z]{3}$/.test(form.currency.trim())) return 'Write the currency as three capital letters.';
  if (isoFromLocal(form.extractedAt) === null) return 'Choose when it was extracted.';
  if (form.completeness === '') return 'Say whether the extract is complete.';
  if (!extracts.some((e) => String(e.id) === form.evidenceId)) return TEXT.notEvidenceYet;
  return null;
}

export type SubmitBody = {
  case_revision: number;
  idempotency_key: string;
  reference: string;
  evidence_id: number;
  context: { entity: string; period: string; currency: string; accounting_basis: string; extracted_at: string; completeness: Completeness; control_total: string | null; source_evidence_id: number };
};
/** The submit body. `correction` is not sent from this form. */
export function submitBody(form: SubmitForm, caseRevision: number, key: string): SubmitBody | null {
  const at = isoFromLocal(form.extractedAt);
  if (at === null || form.completeness === '') return null;
  return {
    case_revision: caseRevision,
    idempotency_key: key,
    reference: form.reference.trim(),
    evidence_id: Number(form.evidenceId),
    context: {
      entity: form.entity.trim(),
      period: form.period.trim(),
      currency: form.currency.trim(),
      accounting_basis: form.basis.trim(),
      extracted_at: at,
      completeness: form.completeness,
      control_total: controlTotalOf(form.controlTotal),
      source_evidence_id: Number(form.sourceEvidenceId),
    },
  };
}

// ---- units and the line start ----

export type UnitsForm = { unit: string; note: string; evidenceId: string };
export const emptyUnits = (): UnitsForm => ({ unit: '', note: '', evidenceId: '' });
export const unitsHeld = (f: UnitsForm): string | null => (!f.unit ? 'Choose a unit.' : !filled(f.note) ? 'Write a note.' : !filled(f.evidenceId) ? 'Choose the evidence.' : null);
export function unitsBody(f: UnitsForm, caseRevision: number) {
  return { action: 'confirm_units' as const, case_revision: caseRevision, unit: f.unit as Unit, evidence_id: Number(f.evidenceId), note: f.note.trim() };
}
export function startBody(caseId: string, caseRevision: number, key: string, reference: string, sourceId: number) {
  return { line: 'finance-accounts/v1' as const, case_id: caseId, case_revision: caseRevision, idempotency_key: key, reference: reference.trim(), intake: { source_id: sourceId, adjustment_ids: [] as number[] } };
}

// ---- failures ----

export type Failure = { kind: 'signed_out' | 'gone' | 'denied' | 'changed' | 'csrf' | 'invalid' | 'retry' | 'uncertain' | 'refused'; text: string; fields: Record<string, string> };

/** What the person is told after a failed write. A 403 never shows the server's reason. 5xx and a lost answer are "uncertain". */
export function failureOf(error: ApiError, changed: string = TEXT.changedSubmit, csrf: string = TEXT.csrf): Failure {
  const none = {};
  switch (error.kind) {
    case 'unauthenticated':
      return { kind: 'signed_out', text: 'You are signed out.', fields: none };
    case 'not_found':
      return { kind: 'gone', text: TEXT.unavailable, fields: none };
    case 'forbidden':
      return { kind: 'denied', text: 'You can’t do this.', fields: none };
    case 'stale':
      return { kind: 'changed', text: changed, fields: none };
    case 'csrf':
      return { kind: 'csrf', text: csrf, fields: none };
    case 'invalid':
    case 'bad_request': {
      const fields: Record<string, string> = {};
      for (const f of error.fields) fields[f.name] = fields[f.name] ? `${fields[f.name]} ${f.message}` : f.message;
      return { kind: 'invalid', text: error.message, fields };
    }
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

// ---- the mapping ----

/** The `after_row` to ask for the next rows: the last row's numeric source_line; null when it has none. */
export function nextAfterRow(rows: MappingRow[]): number | null {
  const last = rows[rows.length - 1]?.source_line;
  return typeof last === 'number' && Number.isFinite(last) ? last : null;
}
export const amountWord = (amount: string | null): string => (amount === null ? TEXT.notRecorded : amount);
/** "Not posted to the ledger" only when the page is told it is false; anything else is unknown. */
export const ledgerWord = (posted: unknown): string => (posted === false ? TEXT.notPosted : TEXT.ledgerUnknown);

// ---- the corrected extract ----

export type CorrectedForm = { reference: string; extractedAt: string; completeness: Completeness | ''; controlTotal: string; sourceEvidenceId: string; file: File | null };
export const emptyCorrected = (): CorrectedForm => ({ reference: '', extractedAt: '', completeness: '', controlTotal: '', sourceEvidenceId: '', file: null });
export function correctedHeld(f: CorrectedForm): string | null {
  if (f.file === null) return 'Choose the corrected file.';
  if (!filled(f.reference) || f.reference.length > 160) return 'Give a reference of up to 160 characters.';
  if (isoFromLocal(f.extractedAt) === null) return 'Choose when it was extracted.';
  if (f.completeness === '') return 'Say whether the extract is complete.';
  if (!filled(f.sourceEvidenceId)) return 'Choose the source evidence.';
  return null;
}
/** The inputs of the multipart write; the command adds `case_revision`, `head_id` and `decision_id`. A null control total is left out. */
export function correctedInputs(f: CorrectedForm, key: string): Record<string, unknown> {
  return {
    idempotency_key: key,
    reference: f.reference.trim(),
    extracted_at: isoFromLocal(f.extractedAt),
    completeness: f.completeness,
    source_evidence_id: Number(f.sourceEvidenceId),
    control_total: controlTotalOf(f.controlTotal),
    file: f.file,
  };
}
