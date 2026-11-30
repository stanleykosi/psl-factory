// F-110B: the inputs of the payroll run's writes (the descriptors in payrollRunModel add the action, the tokens and the fixed members),
// the keys the contract asks the client to make, and the form gates. Nothing here sends; one press sends one request.
export const REASON_LIMIT = 2000;
export const NOTE_LIMIT = 4000;
export const INSTRUCTION_KEY = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/;

export const reviewKey = () => `review-${crypto.randomUUID()}`;
export const restartKey = () => `restart-${crypto.randomUUID()}`;

/** The request, the two inputs and the optional HR snapshot a successor or a correction names. */
export type InputSet = { requestId: number | null; inputIds: number[]; hrSnapshotId: number | null };
const setInputs = (set: InputSet) => ({ input_ids: set.inputIds, hr_snapshot_id: set.hrSnapshotId });

/** Why the reason may not be sent, or null: required, 1 to 2000 characters. */
export const reasonHeld = (reason: string): string | null => (reason.trim() === '' ? 'Say why.' : reason.length > REASON_LIMIT ? `Keep it to ${REASON_LIMIT} characters.` : null);

/** Why a set may not be sent, or null: a request, and exactly two different inputs. */
export function setHeld(set: InputSet): string | null {
  if (set.requestId === null) return 'Choose a request first.';
  if (set.inputIds.length !== 2 || set.inputIds[0] === set.inputIds[1]) return 'Two different inputs are needed.';
  return null;
}

export const reviewInputs = (a: { subject: 'input' | 'run'; subjectId: number; verdict: 'approve' | 'return' | 'revoke' | 'approve_draft_match'; evidenceId: number; note: string }) => ({
  subject: a.subject,
  subject_id: a.subjectId,
  verdict: a.verdict,
  evidence_id: a.evidenceId,
  note: a.note,
});
export const withdrawInputs = (evidenceId: number, reason: string) => ({ evidence_id: evidenceId, reason });
export const successorInputs = (set: InputSet, reason: string) => ({ request_id: set.requestId, inputs: setInputs(set), reason });
export const restartInputs = (reason: string) => ({ reason });
export const correctionInputs = (set: InputSet, reason: string) => ({ reason, source: { request_id: set.requestId, inputs: setInputs(set) } });
