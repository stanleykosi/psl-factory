// 9 Dec 2026 (line 8): the minutes page on the live work item. Turns GET /work/{id}/minutes into the Section objects the workspace
// renderer draws and describes the writes. Presentation only: what is offered is what the read lists (can_confirm, review.can_review,
// sending.can_record_sent ...); the server decides who may act. Words are the server's; nothing here invents a status.
import type { paths } from '@/api/live-schema';
import { formatDate, formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

export type Readback = paths['/api/v1/work/{work_id}/minutes']['get']['responses'][200]['content']['application/json'];

export const IDS = {
  confirm: 'minutes.confirm',
  requestReview: 'minutes.request_review',
  review: 'review.document',
  sent: 'minutes.sent',
  answer: 'minutes.client_answer',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

export const KINDS: { value: string; label: string }[] = [
  { value: 'status', label: 'Status meeting' },
  { value: 'kickoff', label: 'Kick-off' },
  { value: 'alignment', label: 'Alignment' },
  { value: 'other', label: 'Other' },
];
export const HOW: { value: string; label: string }[] = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];
/** What Tola's reading of the notes means for the PM, in plain words (9 Dec 2026). The server's message is shown when she could not read them. */
export const tolaLine = (tola: Readback['tola']): string =>
  tola.state === 'ready'
    ? 'Tola read the notes and suggests the summary, decisions and actions below. Check each one: keep it, change it or remove it, and add anything she missed. Nothing is recorded until you confirm.'
    : (tola.message ?? '');
export const CLIENT_OWNER = 'client';
export const CLIENT_OWNER_LABEL = 'Someone at the client';

export type DecisionRow = { text: string; quote?: string };
export type ActionRow = { description: string; owner: string; client: string; due: string; quote?: string };

/** The rows the confirm form opens with: Tola's suggestions (each keeps the words in the notes it came from), else the earlier version's decisions. */
export function openingRows(r: Readback): { decisions: DecisionRow[]; actions: ActionRow[] } {
  const asked = r.suggestions.filter((s) => s.kind === 'decision').map((s) => ({ text: s.proposed_title, quote: s.quote }));
  const decisions = asked.length > 0 ? asked : r.earlier && r.earlier.decisions.length > 0 ? r.earlier.decisions.map((text) => ({ text })) : [{ text: '' }];
  const actions = r.suggestions
    .filter((s) => s.kind === 'action')
    .map((s) => ({
      description: s.proposed_title,
      owner: s.proposed_owner_id != null ? String(s.proposed_owner_id) : s.proposed_client_owner ? CLIENT_OWNER : '',
      client: s.proposed_client_owner ?? '',
      due: s.proposed_due_on ?? '',
      quote: s.quote,
    }));
  return { decisions, actions };
}

/** The first thing a PM must still say before confirming, or null. */
export function heldReason(f: { when: string; purpose: string; summary: string; decisions: DecisionRow[]; actions: ActionRow[] }): string | null {
  const decisions = f.decisions.filter((d) => d.text.trim() !== '');
  const actions = f.actions.filter((a) => a.description.trim() !== '');
  const unnamed = f.actions.findIndex((a) => a.description.trim() !== '' && a.owner === CLIENT_OWNER && a.client.trim() === '');
  if (f.when === '') return 'Say when the meeting was held';
  if (f.purpose.trim() === '') return 'Say what the meeting was about';
  if (f.summary.trim() === '') return 'Add a short summary';
  if (decisions.length === 0 && actions.length === 0) return 'Add at least one decision or action';
  if (unnamed >= 0) return `Name the client attendee who owns action ${unnamed + 1}`;
  return null;
}
export const NOTE_LIMIT = 4000;
const NO_TOKEN = 'This can’t be changed right now.';

const text = (id: string, value: string, extra: Partial<Item> = {}): Item => ({ id, text: value, ...extra });
const day = (iso: string | null) => (iso ? formatDate(iso) : 'No date');

/** A date field's "2026-12-09T14:30" as the instant the server wants; '' stays ''. */
export const instant = (local: string) => (local ? new Date(local).toISOString() : '');
/** A due day as the end of that working day. */
export const dueInstant = (iso: string) => (iso ? new Date(`${iso}T17:00:00`).toISOString() : null);

export function minutesSections(r: Readback, ctx: Pick<LineContext, 'state'>): Section[] {
  const out: Section[] = [];
  const head: Item[] = [text('ref', `${r.reference} · ${r.audience === 'client' ? 'For the client' : 'Internal'}`)];
  if (r.next_step.trim() !== '' && ctx.state !== 'verified') head.push(text('next', r.next_step));
  out.push({ key: 'meeting', kind: 'text', title: 'The meeting', items: head });
  if (r.returned) {
    out.push({ key: 'returned', kind: 'text', items: [text('returned', `${r.returned.by} returned the minutes on ${formatDate(r.returned.at)}: “${r.returned.note}”. Confirm them again; the earlier versions stay in the history.`)] });
  }
  if (r.document) {
    out.push({ key: 'draft', kind: 'text', title: 'Draft minutes', items: r.document.preview.map((s, i) => ({ id: `s${i}`, label: s.heading.replace(/_/g, ' '), text: s.text })) });
  }
  if (r.actions.length > 0) {
    out.push({
      key: 'actions',
      kind: 'text',
      title: 'Actions in the project’s action list',
      items: r.actions.map((a) => text(`a${a.id}`, `${a.reference} · ${a.description}`, { detail: `${a.owner ?? 'No owner'} · due ${day(a.due_at)} · ${a.status}` })),
    });
  }
  if (r.review.history.length > 0) {
    out.push({
      key: 'review',
      kind: 'text',
      title: 'Review',
      items: [...r.review.history].reverse().map((h) => text(`r${h.id}`, `${h.by} · ${h.verdict === 'return' ? 'Returned' : h.verdict === 'approve' ? 'Approved' : h.verdict} · ${formatDayTime(h.at)}`, { detail: `“${h.note}”` })),
    });
  }
  if (r.sending.sent) {
    const s = r.sending.sent;
    out.push({ key: 'sent', kind: 'text', title: 'Sent to the client', items: [text('sent', `Sent to ${s.to} by ${s.how}${s.where ? ` (${s.where})` : ''} on ${formatDate(s.sent_on)}`, { detail: `Recorded by ${s.by}` })] });
  }
  if (r.sending.answers.length > 0) {
    out.push({ key: 'answers', kind: 'text', title: 'The client’s answer', items: r.sending.answers.map((a) => text(`n${a.id}`, `“${a.text}”`, { detail: `${formatDate(a.answered_on)} · recorded by ${a.by}` })) });
  }
  if (r.delivery) {
    out.push({ key: 'delivery', kind: 'text', title: 'Delivery', items: r.delivery.recipients.map((x, i) => text(`d${i}`, `${x.name} · ${x.status}`)) });
  }
  return out;
}

export function minutesCommands(r: Readback, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const route = `/api/v1/work/${ctx.workId}`;
  const tokens = { expected_revision: r.expected_revision ?? null, case_revision: r.case_revision ?? null };
  const noToken = r.expected_revision == null || r.case_revision == null || ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const version = r.document?.version_id ?? null;
  const noVersion = version === null ? { disabledReason: 'There are no draft minutes yet.' } : {};
  return [
    makeCommand({ id: IDS.confirm, label: 'Confirm the minutes', url: `${route}/minutes/confirmation`, tokens, action: null, fixed: { extraction_id: r.extraction_id }, successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.requestReview, label: 'Send for review', url: `${route}/minutes/review-request`, tokens, action: null, fixed: { version_id: version }, successStatuses: [200], ...noVersion, ...noToken }),
    makeCommand({ id: IDS.review, label: 'Review the minutes', url: `${route}/reviews`, tokens, action: null, fixed: { kind: 'document', version_id: version }, successStatuses: [200], ...noVersion, ...noToken }),
    makeCommand({ id: IDS.sent, label: 'Record that it was sent', url: `${route}/minutes/sent`, tokens, action: null, keyField: 'operation_key', successStatuses: [200], ...noToken }),
    makeCommand({ id: IDS.answer, label: 'Record the client’s answer', url: `${route}/minutes/client-answer`, tokens, action: null, successStatuses: [200], ...noToken }),
  ];
}
