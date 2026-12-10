// 5 Dec 2026: the commercial approvals of a costing work (GET /work/{id}/commercial-decisions): PM, then PMO Lead, then Finance,
// then CEO last (a proposal the CEO approved before Finance joined reads three rows),
// and the PMO Lead's review of the SOW that follows. Presentation only: who may decide is each row's `can_decide`, never a rule here.
import type { paths } from '@/api/live-schema';
import { formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type Decisions = Get<'/api/v1/work/{work_id}/commercial-decisions'>;
export type Approval = Decisions['approvals'][number];
export type Verdict = 'approve' | 'return' | 'reject';

export const NOTE_LIMIT = 4000;
export const IDS = { decide: 'commercial.decide', review: 'commercial.review_document' } as const;
export const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve', return: 'Return with a note', reject: 'Refuse' };
export const DONE_WORDS: Record<Verdict, string> = { approve: 'Your approval is recorded.', return: 'Your return is recorded.', reject: 'Your refusal is recorded.' };
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';

/** "Approved by Kemi Adebayo · 3 Dec, 10:12", "Waiting for this approval", "After the PMO Lead", "After Finance". */
export function approvalLine(row: Approval, rows: readonly Approval[]): string {
  if (row.status === 'approved') return `Approved by ${row.by ?? 'someone'}${row.at ? ` · ${formatDayTime(row.at)}` : ''}`;
  if (row.status === 'closed') return 'Closed: the proposal was returned, refused or withdrawn';
  if (row.status === 'waiting') return row.can_decide ? 'Waiting for your approval' : 'Waiting for this approval';
  const before = rows[rows.indexOf(row) - 1];
  if (!before) return 'Not yet';
  return before.role === 'Finance' ? 'After Finance' : `After the ${before.role}`;
}

export function decisionSections(d: Decisions): Section[] {
  if (d.approvals.length === 0) {
    return [{ key: 'approvals', kind: 'text', title: 'Commercial approvals', items: [{ id: 'none', text: 'No proposal is ready for approval yet.' }] }];
  }
  return [
    {
      key: 'approvals',
      kind: 'text',
      title: `Commercial approvals${d.proposal_number ? ` · proposal ${d.proposal_number}` : ''}`,
      items: d.approvals.map((row) => ({ id: row.role, text: `${row.role}: ${approvalLine(row, d.approvals)}` })),
    },
  ];
}

/** The approval the reader may give now, or none. */
export const myTurn = (d: Decisions): Approval | undefined => d.approvals.find((row) => row.can_decide);

export function decisionCommands(d: Decisions, ctx: { workId: number }): CommandDescriptor[] {
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const url = `/api/v1/work/${ctx.workId}/commercial-decisions`;
  const turn = myTurn(d);
  const out: CommandDescriptor[] = [];
  if (turn) out.push(makeCommand({ id: IDS.decide, label: 'Record your approval', url, action: 'decide', tokens, fixed: { role: turn.role }, successStatuses: [201] }));
  if (d.can_review_document && d.document_version_id !== null) {
    out.push(makeCommand({ id: IDS.review, label: 'Review the SOW', url, action: 'review_document', tokens, fixed: { version_id: d.document_version_id }, successStatuses: [201] }));
  }
  return out.map((c) => (tokens.expected_revision == null || tokens.case_revision == null ? { ...c, disabledReason: NO_TOKEN } : c));
}

/** Why a decision cannot be sent yet, in words, or null. The server needs a note on every verdict; the page sends a plain line for an approval with none, and tells an empty note for return or refuse only after a press. */
export function noteHeld(note: string): string | null {
  if (note.trim() === '') return 'Write a note first.';
  return note.length > NOTE_LIMIT ? `Use ${NOTE_LIMIT} characters or fewer in the note.` : null;
}
