// F-121: the escalation line (SCR-51) on the live work item. Turns GET /work/{id}/escalation into the Section objects the workspace
// renderer draws and describes the writes. Presentation only: which verdicts, reviews and recoveries are offered is only what the read
// lists; nothing here is a rule about who may act. Words come from the read's own values; a value with no words is shown raw. A
// delivery is said only from `receipts[]`, never from a job or an approval. "Verified" is said only from the item's own state.
import type { paths } from '@/api/live-schema';
import { formatDate, formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

export type Readback = paths['/api/v1/work/{work_id}/escalation']['get']['responses'][200]['content']['application/json'];
export type Decision = Readback['history'][number];
export type Job = Readback['jobs'][number];
export type Problem = NonNullable<Readback['problem']>;
export type Station = 'problem' | 'decide' | 'draft' | 'review' | 'send';

export const NOTE_LIMIT = 4000;
export const NOTE_HELD = 'Add a note to return or refuse';
export const RECIPIENTS_HIDDEN = 'Recipients not available to you.';
export const RECIPIENTS_NONE = 'No recipients are set up for this project yet.';
export const RECEIPT_SENTENCE = 'This records that the message was received; it doesn’t resolve the issue.';
const NO_TOKEN = 'This can’t be changed right now.';

/** The button words for a client decision verdict (D-31: approve escalates, reject declines, return sends back for rework). */
export const VERDICT_BUTTON = { approve: 'Escalate to the client', reject: 'Don’t escalate', return: 'Return for rework' } as const;
export type ClientVerdict = keyof typeof VERDICT_BUTTON;
const CLIENT_VERDICTS = Object.keys(VERDICT_BUTTON) as ClientVerdict[];
/** The history word for a verdict; a verdict with no words is shown as it came. */
export const verdictWord = (verdict: string) => (Object.hasOwn(VERDICT_BUTTON, verdict) ? { approve: 'Escalate', reject: 'Don’t escalate', return: 'Return for rework' }[verdict as ClientVerdict] : verdict);

export const IDS = {
  decide: 'escalation.decide_client_action',
  requestReview: 'escalation.request_communication_review',
  check: 'escalation.check_original_delivery',
  recover: 'escalation.recover_delivery',
  review: 'review.document',
  recordSent: 'escalation.record_sent',
  recordAnswer: 'escalation.record_answer',
  writeAgain: 'escalation.write_again',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

const at = (row: { created_at: string }) => Date.parse(row.created_at);
/** The newest decision (by time, then id), or null. */
export function latestDecision(history: Decision[]): Decision | null {
  let best: Decision | null = null;
  for (const r of history) if (best === null || at(r) > at(best) || (at(r) === at(best) && r.id > best.id)) best = r;
  return best;
}
const newestFirst = (history: Decision[]) => [...history].sort((a, b) => at(b) - at(a) || b.id - a.id);

/** "Escalate to the client" for escalate/Client; otherwise the read's own values with a verb for the two directions it names. */
export function askedFor(direction: string, target: string): string {
  if (direction === 'escalate' && target === 'Client') return 'Escalate to the client';
  if (direction === 'escalate') return `Escalate to ${target}`;
  if (direction === 'de-escalate' || direction === 'deescalate') return `De-escalate to ${target}`;
  return `${direction} · ${target}`;
}
export const isClientEscalation = (r: Pick<Readback, 'direction' | 'target'>) => r.direction === 'escalate' && r.target === 'Client';

const text = (id: string, value: string, extra: Partial<Item> = {}): Item => ({ id, text: value, ...extra });
const quoted = (note: string | null) => (note !== null && note.trim() !== '' ? `: “${note}”` : '');

export const canReview = (r: Readback) => r.review_verdicts.some((v) => v === 'approve' || v === 'return');
export const checkable = (state: string | undefined) => state === 'awaiting_reconciliation' || state === 'effect_uncertain';
/** The verdicts of one decision entry this page knows how to draw. */
export const offeredVerdicts = (verdicts: readonly string[]): ClientVerdict[] => CLIENT_VERDICTS.filter((v) => verdicts.includes(v));

/** Why a decision or review verdict may not be pressed yet, or null. The note is sent trimmed; return and refuse need one. */
export function noteHeld(verdict: string, note: string): string | null {
  if (verdict !== 'approve' && note.trim() === '') return NOTE_HELD;
  return note.trim().length > NOTE_LIMIT ? `Keep the note to ${NOTE_LIMIT} characters.` : null;
}
export function reasonHeld(reason: string): string | null {
  if (reason.trim() === '') return 'Add a reason';
  return reason.trim().length > NOTE_LIMIT ? `Keep the reason to ${NOTE_LIMIT} characters.` : null;
}

/** Who the note goes to: the names, "none set up" when the read says nobody is configured, otherwise "not available to you". */
export function recipientsText(who: readonly string[] | null | undefined): string {
  if (!who) return RECIPIENTS_HIDDEN;
  return who.length > 0 ? who.join(', ') : RECIPIENTS_NONE;
}
function recipientsLine(r: Readback): string {
  const who = r.communication?.recipients;
  return who && who.length > 0 ? `Recipients: ${who.join(', ')}` : recipientsText(who);
}

/** The plain words for where a send stands, for the send station's footer and receipt note; never the work's technical next step. */
export function sendingWords(r: Pick<Readback, 'jobs'>, recording: boolean): string {
  if (recording) return 'Waiting for the project’s PM to send the approved note and record it.';
  if (r.jobs.length > 0) return 'The factory is sending the approved note. This page updates when it has gone.';
  return 'The note is approved and waiting for the factory to send it. Nothing is needed from you now; this page updates when it has gone.';
}

/** What the page draws from the read, in order: asked for, the latest refusal or return, the message, the receipts, the decisions. */
export function escalationSections(r: Readback, ctx: Pick<LineContext, 'state'>): Section[] {
  const out: Section[] = [];
  const asked: Item[] = [text('asked', askedFor(r.direction, r.target))];
  if (r.next_action.trim() !== '') asked.push(text('next', `Next: ${r.next_action}`));
  out.push({ key: 'asked', kind: 'text', title: 'Asked for', items: asked });

  const latest = latestDecision(r.history);
  if (latest && latest.verdict === 'return') out.push({ key: 'outcome', kind: 'text', items: [text('outcome', `${latest.role} returned this for rework on ${formatDate(latest.created_at)}${quoted(latest.note)}`)] });
  else if (latest && latest.verdict === 'reject' && r.communication === null) out.push({ key: 'outcome', kind: 'text', items: [text('outcome', `${latest.role} decided not to escalate on ${formatDate(latest.created_at)}${quoted(latest.note)}`)] });

  if (r.communication) {
    const c = r.communication;
    const reviewing = canReview(r) && c.recipients !== null;
    const items: Item[] = c.sections.map((s, i) => ({ id: `section-${i}`, label: s.heading, text: s.text }));
    if (!reviewing) items.push(text('recipients', recipientsLine(r)));
    out.push({ key: 'message', kind: 'text', title: reviewing ? `Message v${c.version} · to ${c.recipients?.join(', ')}` : `Message v${c.version}`, items });
  }

  if (r.rework && !r.rework.asked) {
    out.push({ key: 'rework', kind: 'text', title: 'Returned for rework', items: [text('rework', `${r.rework.by} returned the note${quoted(r.rework.note)}`)] });
  }

  if (r.sending?.sent) {
    const sent = r.sending.sent;
    out.push({ key: 'sent', kind: 'text', title: 'Sent', items: [text('sent', `Sent to ${sent.to} by ${sent.how}${sent.where ? ` (${sent.where})` : ''} on ${formatDate(sent.sent_on)}`, { detail: `Recorded by ${sent.by}`, ...(ctx.state === 'verified' ? { tag: { label: 'Verified', tone: 'verified' as const } } : {}) })] });
  }
  if (r.sending && r.sending.answers.length > 0) {
    out.push({ key: 'answers', kind: 'text', title: 'The client’s answer', items: r.sending.answers.map((a) => text(`answer-${a.id}`, a.text, { detail: `${formatDate(a.answered_on)} · recorded by ${a.by}` })) });
  }

  if (r.receipts.length > 0) {
    const items = r.receipts.map((x) => text(`receipt-${x.id}`, `Delivery recorded ${formatDayTime(x.recorded_at)}`, { detail: `Receipt ${x.id}` }));
    items.push(text('receipt-note', RECEIPT_SENTENCE, ctx.state === 'verified' ? { tag: { label: 'Verified', tone: 'verified' } } : {}));
    out.push({ key: 'receipts', kind: 'text', title: 'Delivery', items });
  }

  if (r.history.length > 0) {
    out.push({
      key: 'history',
      kind: 'text',
      title: 'Decisions',
      items: newestFirst(r.history).map((d) => text(`decision-${d.id}`, `${d.role} · ${verdictWord(d.verdict)} · ${formatDayTime(d.created_at)}`, d.note !== null && d.note.trim() !== '' ? { detail: `“${d.note}”` } : {})),
    });
  }
  return out;
}

/** The write descriptors from the read, each carrying the read's own revisions. A null token is unknown and disables the write. */
export function escalationCommands(r: Readback, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const route = `/api/v1/work/${ctx.workId}`;
  const tokens = { expected_revision: r.expected_revision ?? null, case_revision: r.case_revision ?? null };
  const noToken = r.expected_revision == null || r.case_revision == null || ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const noVersion = r.document_version_id === null ? { disabledReason: 'There is no message version to send yet.' } : {};
  const own = `${route}/escalation`;
  return [
    makeCommand({ id: IDS.decide, label: 'Decide', url: own, tokens, action: 'decide_client_action', fixed: { request_id: r.id, delegated: false }, successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.requestReview, label: 'Send for review', url: own, tokens, action: 'request_communication_review', fixed: { version_id: r.document_version_id }, successStatuses: [200], ...noVersion, ...noToken }),
    makeCommand({ id: IDS.check, label: 'Check original delivery', url: own, tokens, action: 'check_original_delivery', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.recover, label: 'Recover delivery', url: own, tokens, action: 'recover_delivery', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.recordSent, label: 'Record that it was sent', url: own, tokens, action: 'record_sent', keyField: 'operation_key', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.recordAnswer, label: 'Record the client’s answer', url: own, tokens, action: 'record_answer', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.writeAgain, label: 'Ask Tola to write it again', url: own, tokens, action: 'write_again', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.review, label: 'Review the message', url: `${route}/reviews`, tokens, action: null, fixed: { kind: 'document', version_id: r.document_version_id }, successStatuses: [200], ...noVersion, ...noToken }),
  ];
}

// --- 10 Dec 2026 (L09 boards): the five stations ------------------------------------------------------------------------------

export const PSL_TO_CONFIRM = 'PSL to confirm';
/** The button words of the decide station: the boards say "Escalate and let Tola draft" for the escalate verdict. */
export const DECIDE_BUTTON = { approve: 'Escalate and let Tola draft', reject: 'Don’t escalate', return: 'Return for rework' } as const;
export const REVIEW_BUTTON = { approve: 'Approve', return: 'Return' } as const;
export const SEND_HOW = [
  { value: 'email', label: 'Email' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'other', label: 'Other' },
];
export const howWords = (how: string) => SEND_HOW.find((h) => h.value === how)?.label ?? how;
export const wordCount = (value: string) => value.trim().split(/\s+/).filter(Boolean).length;
export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
export const goesTo = (r: Pick<Readback, 'target'>) => (r.target === 'Client' ? 'The client' : r.target === 'PMO' ? 'Inside PSL (the PMO)' : r.target);

/** The station on screen when the work page has no tracking read to say: follow the escalation's own records. */
export function stationOf(r: Readback): Station {
  if (r.sending?.sent || r.receipts.length > 0 || r.jobs.length > 0) return 'send';
  if (r.document_version_id !== null) {
    if (r.trail?.decision?.verdict === 'approve') return 'send';
    if (canReview(r)) return 'review';
    return r.can_request_communication_review || (r.rework && !r.rework.asked) ? 'draft' : 'review';
  }
  return r.client_decisions.length > 0 || r.stage === 'decision' ? 'decide' : 'problem';
}
