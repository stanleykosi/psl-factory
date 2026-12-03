// F-142: steps staff record for people with no login (the client, the Engineering Lead, the Security Manager, Support; from
// 3 Dec 2026 also the planning department owners, recorded by the PM, and the leadership monthly review, by the PMO Lead). Turns
// GET /work/{id}/staff-records into what the work pages draw: who may record each step, why a step is held, the history
// ("Recorded by Tunde for Engineering Lead · 1 Dec, by email") and, for a change decision, the form's checks and body.
// Presentation only: who may record comes from each step's `can_record`, `recorders` and `held_reason`; nothing here decides it.
import { call, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';
import { formatDate } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';

export type StaffRecords = operations['staff_records_detail']['responses'][200]['content']['application/json'];
export type StaffStep = StaffRecords['steps'][number];
export type StaffRecord = StaffRecords['records'][number];
export type Verdict = StaffStep['verdicts'][number];

export const NOTE_LIMIT = 4000;
export const NAME_LIMIT = 160;

export const TEXT = {
  noToken: 'We don’t have this item’s current version yet. Reload and try again.',
  noProof: 'No proof file is recorded for this case yet.',
  noRecorder: 'No one is set up to record this yet.',
} as const;

const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve', return: 'Return', reject: 'Reject' };
export const verdictWord = (verdict: Verdict) => VERDICT_WORDS[verdict];
export const CHANNEL_WORDS: Record<string, string> = { email: 'Email', meeting: 'Meeting', phone: 'Phone', document: 'Document' };
export const channelWord = (channel: string) => CHANNEL_WORDS[channel] ?? channel;

/** The read of the steps; null when it could not be read (the page then draws nothing about them, and nothing is guessed). */
export async function readStaffRecords(workId: number): Promise<StaffRecords | null> {
  try {
    return await call(liveApi.GET('/api/v1/work/{work_id}/staff-records', { params: { path: { work_id: workId } } }));
  } catch {
    return null;
  }
}

/** "Record Engineering Lead’s decision" / "Record Support/Operations’s receipt" from the step's own words. */
export const recordWords = (step: StaffStep) => (step.action ? `Record ${step.for_role}’s decision` : `Record ${step.for_role}’s receipt`);

/** Who may record a step, or why it is held, in words; null when the person may record it. */
export function whoMayRecord(step: StaffStep): string | null {
  if (step.can_record) return null;
  if (step.held_reason) return step.held_reason;
  return step.recorders.length > 0 ? `Only ${step.recorders.join(', ')} can record this.` : TEXT.noRecorder;
}

/** "1 Dec": the day and month, as the line reads. */
function dayOf(value: string | null): string | null {
  if (value === null) return null;
  const [day, month] = formatDate(value).split(' ');
  return month ? `${day} ${month}` : null;
}

/** "Recorded by Tunde for Engineering Lead · 1 Dec, by email"; a part the record does not give is left out, never guessed. */
export function recordedLine(record: StaffRecord): string {
  const when = dayOf(record.reported_at) ?? dayOf(record.recorded_at);
  const how = record.received_via ? `by ${record.received_via}` : null;
  const tail = [when, how].filter((x): x is string => x !== null).join(', ');
  return tail ? `${record.label} · ${tail}` : record.label;
}

// ---- the change decision form ----

export type Draft = { verdict: Verdict | undefined; reportedBy: string; reportedAt: string; channel: string | undefined; proof: string | undefined; note: string };
export const EMPTY_DRAFT: Draft = { verdict: undefined, reportedBy: '', reportedAt: '', channel: undefined, proof: undefined, note: '' };

/** A local `datetime-local` value as an ISO time, or null. */
export function isoOf(local: string): string | null {
  const at = new Date(local);
  return local && !Number.isNaN(at.getTime()) ? at.toISOString() : null;
}

/** What is missing or not allowed before anything is sent, in words, or null. `proofs` are the ids the change read lists; `now` is injected for tests. */
export function recordHeld(step: StaffStep, d: Draft, proofs: readonly number[], now: Date = new Date()): string | null {
  if (!step.can_record) return whoMayRecord(step);
  if (d.verdict === undefined || !step.verdicts.includes(d.verdict)) return 'Choose the decision that was reported.';
  const name = d.reportedBy.trim();
  if (name === '') return 'Name the person who reported it.';
  if (name.length > NAME_LIMIT) return `Use ${NAME_LIMIT} characters or fewer for the name.`;
  const at = isoOf(d.reportedAt);
  if (at === null) return 'Say when they reported it.';
  if (new Date(at).getTime() > now.getTime()) return 'The time they reported it can’t be in the future.';
  if (d.channel === undefined || !step.channels.includes(d.channel)) return 'Say how it reached you.';
  if (proofs.length === 0) return TEXT.noProof;
  if (d.proof === undefined || !proofs.includes(Number(d.proof))) return 'Choose the proof of the decision.';
  if (d.note.trim() === '') return 'Add a note.';
  if (d.note.length > NOTE_LIMIT) return `Use ${NOTE_LIMIT} characters or fewer in the note.`;
  return null;
}

/** The body beyond the tokens, `action` and the subject (the command fixes those). Call only when `recordHeld` is null. Only a
 *  change decision names its role: a department decision and a monthly review take theirs from the subject. */
export const recordInputs = (step: StaffStep, d: Draft): Record<string, unknown> => ({
  ...(step.action === 'record_change_decision' ? { role: step.for_role } : {}),
  verdict: d.verdict,
  reported_by: d.reportedBy.trim().replace(/\s+/g, ' '),
  reported_at: isoOf(d.reportedAt),
  received_via: d.channel,
  evidence_id: Number(d.proof),
  note: d.note.trim(),
});

export const RECORD_ID = 'change.record_decision';

/** The subject field each recording action fixes from its step (`subject_id`); the change decision's comes from the change read. */
const SUBJECT_FIELD: Record<string, string> = { record_department_decision: 'request_id', record_leadership_review: 'version_id' };

/** The command id for a step recorded through its own subject (planning department decisions, the monthly review). */
export const stepCommandId = (step: StaffStep) => `staff.record:${step.key}`;

/** One write per step whose subject comes with the step: a planning department decision or the leadership monthly review. */
export function stepCommands(workId: number, staff: StaffRecords | null | undefined): CommandDescriptor[] {
  if (!staff) return [];
  return staff.steps.flatMap((step) => {
    const field = step.action ? SUBJECT_FIELD[step.action] : undefined;
    if (!step.action || !field) return [];
    return [
      makeCommand({
        id: stepCommandId(step),
        label: 'Record decision',
        url: step.url || `/api/v1/work/${workId}/staff-records`,
        action: step.action,
        tokens: { expected_revision: staff.expected_revision, case_revision: staff.case_revision },
        fixed: { [field]: step.subject_id },
        successStatuses: [201],
        ...(step.subject_id === null ? { disabledReason: TEXT.noToken } : {}),
      }),
    ];
  });
}

/** The change decision write, from the read's tokens: the route and action are the step's own. A null revision is unknown: disabled. */
export function recordCommand(workId: number, staff: StaffRecords | null | undefined, changeVersionId: number | null): CommandDescriptor | null {
  const step = staff?.steps.find((s) => s.action === 'record_change_decision');
  if (!staff || !step) return null;
  const unknown = changeVersionId === null ? TEXT.noToken : undefined;
  return makeCommand({
    id: RECORD_ID,
    label: 'Record decision',
    url: step.url || `/api/v1/work/${workId}/staff-records`,
    action: 'record_change_decision',
    tokens: { expected_revision: staff.expected_revision, case_revision: staff.case_revision },
    fixed: { change_version_id: changeVersionId },
    successStatuses: [201],
    ...(unknown ? { disabledReason: unknown } : {}),
  });
}
