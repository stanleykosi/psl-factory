// 14 Dec 2026 (FL2 Ledger boards): the ledger line's two stations, pure. Which station is on screen, what each says, and the rules the
// boards add to the existing writes. Nothing here says who may act (the read's flags do) and nothing is invented: a value the read does
// not carry is not drawn, and an unknown value reads "Not recorded", never 0.
import { type Readback, type State } from '@/features/ledger-source/labels';

export type Station = 'observe' | 'review';
export const STATIONS: Station[] = ['observe', 'review'];
export const PSL_TO_CONFIRM = 'PSL to confirm';
export const NOT_RECORDED = 'Not recorded';

/** The stage the read says; a station past its work is read only. */
export function stationOf(r: Readback): Station {
  return r.stage === 'review' || r.stage === 'complete' ? 'review' : 'observe';
}

/** Chidi has not captured the supplied reference yet: station 1 is Chidi's working state. */
export const working = (r: Readback): boolean => r.lineage_id === null;

/** What the person found, in the board's words. */
export const FOUND_WORDS: Record<State, string> = { found: 'Found', not_found: 'Not found', unknown: 'Unknown', multiple: 'More than one' };
export const FOUND_CHOICES = (Object.keys(FOUND_WORDS) as State[]).map((value) => ({ value, label: FOUND_WORDS[value] }));

export const OUTCOME_WORDS: Record<string, string> = { reported_posted: 'Reported as posted', uncertain: 'Uncertain' };

/** Why "Confirm what I saw" is off, or null. */
export function confirmHeld(r: Readback, found: State | '', file: File | null): string | null {
  if (r.lineage_id === null) return 'Chidi is still reading the supplied reference.';
  if (found === '') return 'Say what you saw in QuickBooks.';
  if (file === null && r.proof_required) return 'Attach a PNG or PDF of what you saw.';
  return null;
}

/** Why Approve / Send back is off, or null. Approving needs no reason; sending back does (board: "needed only if you send it back"). */
export function decideHeld(r: Readback, verdict: 'approve' | 'reject', evidence: string, reason: string): string | null {
  if (r.check_id === null) return 'There is no confirmed check to review yet.';
  if (r.review_evidence.length === 0) return 'No review evidence is available yet.';
  if (evidence === '') return 'Choose the evidence you reviewed against.';
  if (verdict === 'reject' && reason.trim() === '') return 'Write a reason to send it back.';
  if (reason.length > 2000) return 'Use 2000 characters or fewer.';
  return null;
}

/** The review evidence chosen for the person: the owner decision behind the current ledger reviewer rule when the read lists it
 *  (20 Dec 2026, P26), else the only one listed; otherwise nothing is chosen. */
export function onlyEvidence(r: Readback): string {
  const suggested = r.suggested_evidence_id;
  if (suggested !== null && r.review_evidence.some((e) => e.id === suggested)) return String(suggested);
  return r.review_evidence.length === 1 ? String(r.review_evidence[0].id) : '';
}

/** A check with a verified result is finished: nothing is left to decide on it, whatever else the read lists (20 Dec 2026, P28). */
export const finished = (r: Readback): boolean => r.verified !== null;
