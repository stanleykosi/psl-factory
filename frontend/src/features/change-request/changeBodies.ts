// F-112B: the pure parts of the change page's follow-through writes (notice and go-live review, execution evidence, closure, delivery
// jobs, restart): what the read says about each document and job, why a press is held, and the inputs of each body. The command adds
// `action`, both revisions and `change_version_id`; `close` also gets its `operation_key` from the command. Nothing here decides who may
// act: the controls exist because the read lists a verdict, `can_retry`, `can_close` or `can_restart`. An empty or unlisted value is
// refused, never filled in.
import { NOTE_LIMIT, TEXT, type Change, type Verdict } from './changeModel';

export type ChangeDocument = Change['documents'][number];
export type ChangeJob = Change['jobs'][number];
export type Purpose = ChangeDocument['purpose'];

export const RESTART_LIMIT = 2000;

export const FOLLOW_TEXT = {
  notDrafted: 'Not drafted yet',
  notDelivered: 'Not delivered yet',
  noProof: TEXT.noProof,
  ownerConfirm: 'This closes the change without a client signature.',
  restartConfirm: 'This restarts the change from the beginning of its approvals. It cannot be undone here.',
  signatureHelp: 'Copy these from the signed proof. Use the real source system, reference, decision id and version, signer and signed time.',
} as const;

// ---- documents and jobs, as the read tells them ----

export const documentOf = (c: Change, purpose: Purpose): ChangeDocument | null => c.documents.find((d) => d.purpose === purpose) ?? null;

/** "Delivered" is said only when the read lists a receipt; otherwise "Not delivered yet". */
export const deliveryWords = (d: ChangeDocument): string => (d.receipt_ids.length > 0 ? 'Delivered' : FOLLOW_TEXT.notDelivered);

/** A job whose status text says it is over cannot be cancelled; any other text, known or not, keeps Cancel on (the server decides). */
export const jobFinished = (status: string) => /^(delivered|cancelled|canceled|complete|completed)$/i.test(status.trim());
export const cancelOffered = (j: ChangeJob) => !jobFinished(j.status);

/** The receipts the close may name: each document's `receipt_ids`, the go-live note's first, without repeats. */
export function receiptChoices(c: Change): number[] {
  const ordered = [...c.documents].sort((a, b) => Number(b.purpose === 'go_live') - Number(a.purpose === 'go_live'));
  return [...new Set(ordered.flatMap((d) => d.receipt_ids))];
}

const listed = (c: Change, id: string | undefined) => id !== undefined && c.evidence.some((e) => String(e.id) === id);
const noteHeld = (note: string, what: string, limit = NOTE_LIMIT): string | null => {
  if (note.trim() === '') return `Add ${what}.`;
  if (note.length > limit) return `Use ${limit} characters or fewer.`;
  return null;
};

// ---- document_review ----

export type ReviewChoice = { versionId: number; verdict: Verdict; note: string };

/** The verdict must be one the document's own row lists; the note is required for all three. */
export function reviewHeld(c: Change, r: ReviewChoice): string | null {
  const doc = c.documents.find((d) => d.id === r.versionId);
  if (!doc || !doc.verdicts.includes(r.verdict)) return 'This review isn’t open to you.';
  return noteHeld(r.note, 'a note for this review');
}
export const reviewInputs = (r: ReviewChoice): Record<string, unknown> => ({ version_id: r.versionId, verdict: r.verdict, note: r.note.trim() });

// ---- execution ----

export const EXECUTION_KINDS = [
  ['plan_updated', 'Plan updated'],
  ['implemented', 'Implemented'],
  ['testing_validated', 'Testing validated'],
  ['documentation_updated', 'Documentation updated'],
] as const;
export type ExecutionKind = (typeof EXECUTION_KINDS)[number][0];
export const kindWords = (kind: string) => EXECUTION_KINDS.find(([k]) => k === kind)?.[1] ?? kind;

export type ExecutionChoice = { kind: string | undefined; evidence: string | undefined; note: string; scope: string };

export const SCOPE_ITEM_MAX = 240;
export const SCOPE_MAX_ITEMS = 100;
/** One item per line, blank lines dropped; null when none. */
export const scopeList = (scope: string): string[] | null => {
  const items = scope.split('\n').map((s) => s.trim()).filter((s) => s !== '');
  return items.length === 0 ? null : items;
};

export function executionHeld(c: Change, e: ExecutionChoice): string | null {
  if (c.stage !== 'execution') return 'Execution is not the current step.';
  if (c.evidence.length === 0) return FOLLOW_TEXT.noProof;
  if (!EXECUTION_KINDS.some(([k]) => k === e.kind)) return 'Choose which step this evidence is for.';
  const note = noteHeld(e.note, 'what was done');
  if (note) return note;
  if (!listed(c, e.evidence)) return 'Choose the proof for this step.';
  const items = scopeList(e.scope);
  if (items && (items.length > SCOPE_MAX_ITEMS || items.some((s) => s.length > SCOPE_ITEM_MAX))) return `Keep each scope item to ${SCOPE_ITEM_MAX} characters and at most ${SCOPE_MAX_ITEMS} items.`;
  return null;
}

/** `dossier_id` and `candidate_id` are required keys no board draws and no read supplies: they are null. */
export const executionInputs = (e: ExecutionChoice): Record<string, unknown> => ({
  kind: e.kind,
  evidence: Number(e.evidence),
  note: e.note.trim(),
  scope_items: scopeList(e.scope),
  dossier_id: null,
  candidate_id: null,
});

// ---- close ----

export const SIGNATURE_FIELDS = [
  ['source_system', 'Source system'],
  ['source_reference', 'Source reference'],
  ['decision_id', 'Decision id'],
  ['decision_version', 'Decision version'],
  ['signer_reference', 'Signer'],
] as const;
export type SignatureDraft = Record<(typeof SIGNATURE_FIELDS)[number][0], string> & { signed_at: string; evidence: string | undefined };
export const blankSignature = (): SignatureDraft => ({ source_system: '', source_reference: '', decision_id: '', decision_version: '', signer_reference: '', signed_at: '', evidence: undefined });

export type CloseMode = 'signed' | 'owner_applicability';
export const MODE_WORDS: Record<CloseMode, string> = { signed: 'Signed by both', owner_applicability: 'Owner applicability, no client signature' };
export type CloseChoice = { mode: CloseMode | undefined; receipt: string | undefined; pm: SignatureDraft; client: SignatureDraft; note: string };

/** "2026-11-22T14:30" (what the date and time picker gives) as an ISO 8601 string with the device's offset, or null when it is not a time. */
export function signedAtIso(local: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(local)) return null;
  const at = new Date(local);
  if (Number.isNaN(at.getTime())) return null;
  const offset = -at.getTimezoneOffset();
  const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, '0');
  const sign = offset < 0 ? '-' : '+';
  return `${local}:00${sign}${pad(offset / 60)}:${pad(offset % 60)}`;
}

/** The first signature field that is empty or not a time, as its label; null when all six are filled and `signed_at` is a time. */
export function signatureGap(s: SignatureDraft): string | null {
  const empty = SIGNATURE_FIELDS.find(([k]) => s[k].trim() === '');
  if (empty) return empty[1];
  return signedAtIso(s.signed_at) === null ? 'Signed at' : null;
}

export function closeHeld(c: Change, f: CloseChoice): string | null {
  if (!c.can_close || c.closure_id !== null) return 'The change can’t be closed yet.';
  if (f.mode === undefined) return 'Choose how the change is signed.';
  if (receiptChoices(c).length === 0) return 'No receipt is recorded for the notice or the go-live note yet.';
  if (f.receipt === undefined || !receiptChoices(c).some((id) => String(id) === f.receipt)) return 'Choose the receipt.';
  if (c.evidence.length === 0) return FOLLOW_TEXT.noProof;
  if (!listed(c, f.pm.evidence)) return 'Choose the PM’s signature proof.';
  const pm = signatureGap(f.pm);
  if (pm) return `Fill in the PM’s ${pm.toLowerCase()}.`;
  if (f.mode === 'signed') {
    if (!listed(c, f.client.evidence)) return 'Choose the client’s signature proof.';
    const client = signatureGap(f.client);
    if (client) return `Fill in the client’s ${client.toLowerCase()}.`;
  }
  return noteHeld(f.note, 'a note for the closure');
}

const signatureBody = (s: SignatureDraft) => ({
  source_system: s.source_system.trim(),
  source_reference: s.source_reference.trim(),
  decision_id: s.decision_id.trim(),
  decision_version: s.decision_version.trim(),
  signer_reference: s.signer_reference.trim(),
  signed_at: signedAtIso(s.signed_at),
});

/** Owner applicability sends no client signature at all (both null). `operation_key` is added by the command. */
export const closeInputs = (f: CloseChoice): Record<string, unknown> => ({
  mode: f.mode,
  receipt_id: Number(f.receipt),
  pm_signature_id: Number(f.pm.evidence),
  client_signature_id: f.mode === 'signed' ? Number(f.client.evidence) : null,
  note: f.note.trim(),
  pm_signature: signatureBody(f.pm),
  client_signature: f.mode === 'signed' ? signatureBody(f.client) : null,
});

// ---- operate_delivery and restart ----

export type JobOperation = 'retry' | 'cancel';
export type JobChoice = { job: ChangeJob; operation: JobOperation; reason: string };

export function jobHeld(c: Change, j: JobChoice): string | null {
  const row = c.jobs.find((x) => x.id === j.job.id);
  if (!row) return 'This job isn’t listed.';
  if (j.operation === 'retry' && !row.can_retry) return 'This job can’t be retried.';
  if (j.operation === 'cancel' && !cancelOffered(row)) return 'This job is already over.';
  return noteHeld(j.reason, 'a reason');
}
export const jobInputs = (j: JobChoice): Record<string, unknown> => ({ job_id: j.job.id, operation: j.operation, reason: j.reason.trim() });

export function restartHeld(c: Change, reason: string): string | null {
  if (!c.can_restart) return 'The change can’t be restarted.';
  return noteHeld(reason, 'a reason', RESTART_LIMIT);
}
export const restartInputs = (reason: string): Record<string, unknown> => ({ reason: reason.trim() });
