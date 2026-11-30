// F-104B: what the resolutions read means for this source, and the two bodies a press sends. Pure functions of the reads; the page
// draws only what they return. Ids are never drawn as text. A claim that is not served is simply not drawn.
import type { LiveIncumbentReference, LiveResolutions, ResolutionEvidenceBody, ResolutionProposeBody, ResolutionReviewBody } from '@/api/types';

import { EVIDENCE_LIMIT, MODES, REASON_LIMIT, TEXT, type Mode, type Verdict } from './labels';

export type Resolutions = LiveResolutions;
export type Claim = Resolutions['claims'][number];
export type Packet = Resolutions['resolutions'][number];
type Readback = LiveIncumbentReference;

/** "New · no predecessor", or "Continues an earlier capture" with its reference when that claim is served; null with no lineage. */
export function lineageRow(r: Pick<Readback, 'lineage_id' | 'predecessor_id'>, claims: Claim[]): string | null {
  if (r.lineage_id === null) return null;
  if (r.predecessor_id === null) return TEXT.newLineage;
  const earlier = claims.find((c) => c.id === r.predecessor_id);
  return earlier ? `${TEXT.continues} · ${earlier.source_reference}` : TEXT.continues;
}

/** A capture in one line; an unknown target reads "Not recorded", never blank. */
export const captureText = (source: string | null | undefined, target: string | null | undefined): string =>
  `${source && source.trim() !== '' ? source : TEXT.notRecorded} · target ${target && target.trim() !== '' ? target : TEXT.notRecorded}`;

/** The two rows of the duplicate card; `other` is null when the other capture is not served to this person. */
export function compareRows(r: Pick<Readback, 'source' | 'conflict_id'>, claims: Claim[]): { mine: string; other: string | null } {
  const other = claims.find((c) => c.id === r.conflict_id);
  return { mine: captureText(r.source.source_reference, r.source.target_reference), other: other ? captureText(other.source_reference, other.target_reference) : null };
}

/** The packets that include this source (its lineage or the one it conflicts with), newest version first. */
export function packetsFor(data: Resolutions, r: Pick<Readback, 'lineage_id' | 'conflict_id'>): Packet[] {
  const mine = [r.lineage_id, r.conflict_id].filter((id): id is number => id !== null);
  return data.resolutions.filter((p) => p.members.some((m) => mine.includes(m.lineage_id))).sort((a, b) => b.version - a.version || b.id - a.id);
}

/** The id of the highest-version packet with this reference, or null: the server needs the exact latest one, so it is read, never typed. */
export function predecessorFor(data: Resolutions, reference: string): number | null {
  const same = data.resolutions.filter((p) => p.reference === reference);
  if (same.length === 0) return null;
  return same.reduce((best, p) => (p.version > best.version || (p.version === best.version && p.id > best.id) ? p : best)).id;
}

export function stateLine(p: Packet): string {
  switch (p.last_verdict) {
    case null:
      return 'Waiting for review';
    case 'confirm':
      return p.current_reviewed ? 'Confirmed' : 'Confirmed earlier; needs review again';
    case 'return':
      return 'Returned';
    case 'withdraw':
      return 'Withdrawn';
  }
}

/** Never reviewed: all three. Confirmed: only Withdraw. Returned or withdrawn: none. The server decides who may. */
export function verdictsFor(p: Packet): Verdict[] {
  if (p.last_verdict === null) return ['confirm', 'return', 'withdraw'];
  return p.last_verdict === 'confirm' ? ['withdraw'] : [];
}

/** A change to who is in the claim list, so evidence made before it is not reused after it. */
export const claimsKey = (data: Resolutions): string => data.claims.map((c) => `${c.id}:${c.source_reference}:${c.target_reference ?? ''}`).join('|');

// ---- the propose form ----

export type ProposeForm = { ticked: number[]; keep: number | null; mode: Mode | ''; reference: string; checked: string; reason: string };
export const emptyPropose = (): ProposeForm => ({ ticked: [], keep: null, mode: '', reference: '', checked: '', reason: '' });

/** The ticked claims, in the order the read serves them. */
export const tickedClaims = (data: Resolutions, form: ProposeForm): Claim[] => data.claims.filter((c) => form.ticked.includes(c.id));

/** The distinct non-null references of the ticked captures: the only choices for "Reference". */
export function referenceChoices(claims: Claim[]): string[] {
  const out: string[] = [];
  for (const c of claims) for (const v of [c.source_reference, c.target_reference]) if (v !== null && v.trim() !== '' && !out.includes(v)) out.push(v);
  return out;
}

/** Why "Propose resolution" is off, or null. */
export function proposeHeld(data: Resolutions, form: ProposeForm): string | null {
  const ticked = tickedClaims(data, form);
  if (ticked.length < 2) return TEXT.needTwo;
  if (form.keep === null || !ticked.some((c) => c.id === form.keep)) return TEXT.needKeep;
  if (!MODES.includes(form.mode as Mode)) return TEXT.needMode;
  if (!referenceChoices(ticked).includes(form.reference)) return TEXT.needReference;
  if (form.checked.trim() === '') return TEXT.needChecked;
  if (form.checked.length > EVIDENCE_LIMIT) return `Use ${EVIDENCE_LIMIT} characters or fewer for what you checked.`;
  if (form.reason.trim() === '') return TEXT.needReason;
  if (form.reason.length > REASON_LIMIT) return `Use ${REASON_LIMIT} characters or fewer for the reason.`;
  return null;
}

/** The propose body from the form and a fresh read. `retired_ids` is every member except the one kept; `predecessor_id` is the read's. */
export function proposeBody(data: Resolutions, form: ProposeForm, evidenceId: number): ResolutionProposeBody {
  const members = tickedClaims(data, form).map((c) => c.id);
  const selected = form.keep as number;
  return {
    action: 'propose',
    case_revision: data.case_revision,
    selected_id: selected,
    retired_ids: members.filter((id) => id !== selected),
    member_ids: members,
    mode: form.mode as Mode,
    reference: form.reference,
    predecessor_id: predecessorFor(data, form.reference),
    evidence_id: evidenceId,
    reason: form.reason,
  };
}

export const reviewBody = (data: Resolutions, resolutionId: number, evidenceId: number, verdict: Verdict): ResolutionReviewBody => ({
  action: 'review',
  case_revision: data.case_revision,
  resolution_id: resolutionId,
  evidence_id: evidenceId,
  verdict,
});

export const evidenceBody = (kind: ResolutionEvidenceBody['kind'], caseRevision: number, value: string): ResolutionEvidenceBody => ({ kind, case_revision: caseRevision, value });

/** The note's rule: 1 to 4000 characters. Null when fine. */
export function noteHeld(note: string): string | null {
  if (note.trim() === '') return TEXT.needNote;
  return note.length > EVIDENCE_LIMIT ? `Use ${EVIDENCE_LIMIT} characters or fewer.` : null;
}
