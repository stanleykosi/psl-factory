// F-102B: the fixed asset page's writes, described and checked (nothing here sends). What a person may do comes only from the read:
// `review_options`, `review_evidence` and `opening_return`. The page has no rule about who prepared or may review anything; the
// server's answer (a hold message included) is shown as given. An evidence id is only ever one the person chose from the list.
import type { LiveAssets } from '@/api/types';
import { PROOF_MAX_BYTES } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

import { isUnclear } from './labels';

export const IDS = { review: 'assets.review', capture: 'assets.capture', dates: 'assets.dates', opening: 'assets.opening-proof' } as const;
export const ALL_IDS: string[] = Object.values(IDS);

export const NOTE_LIMIT = 4000;
export const REASON_LIMIT = 2000;
/** The server's rule for a register reference, checked here before sending (the server stays the final check). */
export const REFERENCE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export const TEXT = {
  noEvidence: 'No evidence is available to attach.',
  chooseEvidence: 'Choose the evidence first.',
  needNote: 'Write a note first.',
  locked: 'Check the page before trying again.',
  noVersion: 'We don’t have this item’s current version yet.',
  recorded: 'Recorded.',
  referenceBad: 'Use letters, numbers and . _ : - only, starting with a letter or number, up to 100 characters.',
  chooseAsset: 'Choose the asset.',
  chooseBasis: 'Choose how the fraction is decided.',
  badDate: 'Write the date as day, month and year.',
  noFile: 'Choose the PDF proof first.',
  notPdf: 'The proof must be a PDF.',
  tooBig: 'That file is too large.',
  needReason: 'Say why.',
} as const;

type Option = LiveAssets['review_options'][number];
type Verdict = Option['verdicts'][number];
export type ReviewPurpose = Option['purpose'];

const HEADING: Record<ReviewPurpose, string> = { register: 'Review the asset register', basis: 'Review the dates', schedule: 'Review the schedule' };
const APPROVE: Record<ReviewPurpose, string> = { register: 'Approve register', basis: 'Approve dates', schedule: 'Approve schedule' };
const VERDICTS: Verdict[] = ['approve', 'return', 'reject', 'revoke'];

export type ReviewForm = { key: string; option: Option; heading: string; verdicts: { verdict: Verdict; label: string }[] };

/** One form per listed option (a purpose the page does not know is not drawn), with only the verdicts the option lists. */
export function reviewForms(a: Pick<LiveAssets, 'review_options'>): ReviewForm[] {
  return (a.review_options ?? [])
    .filter((o) => Object.hasOwn(HEADING, o.purpose))
    .map((o) => ({
      key: `${o.purpose}-${o.target_id}`,
      option: o,
      heading: HEADING[o.purpose],
      verdicts: VERDICTS.filter((v) => (o.verdicts ?? []).includes(v)).map((verdict) => ({
        verdict,
        label: verdict === 'approve' ? APPROVE[o.purpose] : verdict === 'return' ? 'Return with a note' : verdict === 'reject' ? 'Reject' : 'Withdraw approval',
      })),
    }));
}

export const noteNeeded = (verdict: Verdict) => verdict !== 'approve';

/** Why the verdict may not be pressed yet, or null. Approve may go with an empty note. */
export function reviewHeld(verdict: Verdict, evidenceCount: number, evidenceId: string, note: string): string | null {
  if (evidenceCount === 0) return TEXT.noEvidence;
  if (evidenceId === '') return TEXT.chooseEvidence;
  if (noteNeeded(verdict) && note.trim() === '') return TEXT.needNote;
  return null;
}

/** The body parts of a review. The asset line's schedule review is an asset review too: the server's `schedule` kind belongs to the
 *  income schedules line. With nothing chosen the server attaches the register file itself. The tokens are the descriptor's. */
export function reviewInputs(option: Option, verdict: Verdict, evidenceId: string, note: string): Record<string, unknown> {
  return { kind: 'asset', purpose: option.purpose, target_id: option.target_id, verdict, evidence_id: evidenceId === '' ? null : Number(evidenceId), note };
}

export function captureHeld(evidenceCount: number, evidenceId: string, reference: string): string | null {
  if (evidenceCount === 0) return TEXT.noEvidence;
  if (!REFERENCE.test(reference)) return TEXT.referenceBad;
  if (evidenceId === '') return TEXT.chooseEvidence;
  return null;
}
export const captureInputs = (evidenceId: string, reference: string): Record<string, unknown> => ({ reference, evidence_id: Number(evidenceId) });

/** The proof is refused here before it is sent; the server's 413, 415 and 422 are the final check. */
export function proofRefusal(file: Pick<File, 'type' | 'size'> | null): string | null {
  if (file === null) return TEXT.noFile;
  if (file.type !== 'application/pdf') return TEXT.notPdf;
  if (file.size > PROOF_MAX_BYTES) return TEXT.tooBig;
  return null;
}

export type DatesForm = { assetId: string; delivery: string; service: string; basis: string; evidenceId: string; file: File | null };
export const emptyDates = (): DatesForm => ({ assetId: '', delivery: '', service: '', basis: '', evidenceId: '', file: null });
export const BASES = [
  { value: 'explicit_supplied_fraction', label: 'Supplied fraction' },
  { value: 'reviewed_in_service_date', label: 'Reviewed in-service date' },
];

export function datesHeld(evidenceCount: number, f: DatesForm): string | null {
  if (evidenceCount === 0) return TEXT.noEvidence;
  if (f.assetId === '') return TEXT.chooseAsset;
  if (f.delivery !== '' && !DAY.test(f.delivery)) return TEXT.badDate;
  if (f.service !== '' && !DAY.test(f.service)) return TEXT.badDate;
  if (f.basis === '') return TEXT.chooseBasis;
  if (f.evidenceId === '') return TEXT.chooseEvidence;
  return proofRefusal(f.file);
}
/** An empty date is left out of the body, never sent as a value. */
export const datesInputs = (f: DatesForm): Record<string, unknown> => ({
  evidence_id: Number(f.evidenceId),
  asset_id: f.assetId,
  ...(f.delivery !== '' ? { delivery_date: f.delivery } : {}),
  ...(f.service !== '' ? { in_service_date: f.service } : {}),
  fraction_basis: f.basis,
  file: f.file,
});

export type OpeningForm = { reason: string; file: File | null };
export const emptyOpening = (): OpeningForm => ({ reason: '', file: null });
export function openingHeld(f: OpeningForm): string | null {
  if (f.reason.trim() === '') return TEXT.needReason;
  return proofRefusal(f.file);
}
export const openingInputs = (f: OpeningForm): Record<string, unknown> => ({ reason: f.reason, file: f.file });

/** The assets a dates form may name: those the read lists as having no dates. */
export const unclearAssetIds = (a: Pick<LiveAssets, 'register'>): string[] => (a.register?.assets ?? []).filter(isUnclear).map((x) => x.asset_id);

/** Capture is offered under the empty-register line when the person has evidence to attach (the server is the final check). */
export const canCapture = (a: LiveAssets): boolean => a.register === null && a.review_evidence.length > 0;

/** The commands the read offers. Tokens come from the read, else the work item; an unknown token stays null and holds the control. */
export function assetsCommands(a: LiveAssets, ctx: LineContext): CommandDescriptor[] {
  const expected = a.expected_revision ?? ctx.revision;
  const caseRevision = a.case_revision ?? ctx.caseRevision;
  const known = expected === null || caseRevision === null ? TEXT.noVersion : undefined;
  const out: CommandDescriptor[] = [];
  if (reviewForms(a).length > 0) {
    out.push(makeCommand({ id: IDS.review, label: 'Record the review', url: `/api/v1/work/${ctx.workId}/reviews`, tokens: { expected_revision: expected, case_revision: caseRevision }, action: null, disabledReason: known, successStatuses: [200] }));
  }
  if (canCapture(a)) {
    out.push(makeCommand({ id: IDS.capture, label: 'Capture the register', url: `/api/v1/projects/${ctx.caseId}/asset-registers`, tokens: { case_revision: caseRevision }, action: null, disabledReason: caseRevision === null ? TEXT.noVersion : undefined, successStatuses: [201] }));
  }
  if (a.register_id !== null && a.register_id !== undefined && unclearAssetIds(a).length > 0) {
    out.push(makeCommand({ id: IDS.dates, label: 'Record the dates', url: `/api/v1/projects/${ctx.caseId}/asset-registers/${a.register_id}/dates`, tokens: { case_revision: caseRevision }, action: null, contentType: 'multipart/form-data', disabledReason: caseRevision === null ? TEXT.noVersion : undefined, successStatuses: [201] }));
  }
  if (a.opening_return) {
    out.push(
      makeCommand({
        id: IDS.opening,
        label: 'Correct and resubmit',
        url: `/api/v1/work/${ctx.workId}/assets/opening-proof`,
        tokens: { expected_revision: expected, case_revision: caseRevision },
        action: null,
        fixed: { target_id: a.opening_return.target_id, review_id: a.opening_return.review_id },
        contentType: 'multipart/form-data',
        disabledReason: known,
        successStatuses: [201],
      }),
    );
  }
  return out;
}
