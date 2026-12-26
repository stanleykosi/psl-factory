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
  notes: 'minutes.notes_again',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

/** What the page says when the notes on file are too old for Tola to draft from (finding 67). */
export const NOTES_TOO_OLD = 'These notes exceed the age limit for this work, so Tola can’t draft from them. Upload them again to continue.';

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
export const CLIENT_OWNER_LABEL = 'Someone else at the client';
/** An owner chosen from the project's client contacts is `c:<key>` in the owner choice; the row keeps CLIENT_OWNER and the contact's name. */
export const CONTACT_PREFIX = 'c:';

export type Station = 'meeting' | 'actions' | 'draft' | 'review' | 'send';
export const STATIONS: Station[] = ['meeting', 'actions', 'draft', 'review', 'send'];
export type Contact = { key: string; name: string; role: string };

/** What was suggested, kept so a changed row can say what it was. */
export type ActionWas = { description: string; owner: string; client: string; due: string };
export type DecisionRow = { text: string; quote?: string; was?: string; removed?: boolean };
export type ActionRow = { description: string; owner: string; client: string; due: string; quote?: string; was?: ActionWas; removed?: boolean };

/** The rows the confirm form opens with: Tola's suggestions (each keeps the words in the notes it came from), else the earlier version's decisions. */
export function openingRows(r: Readback): { decisions: DecisionRow[]; actions: ActionRow[] } {
  const asked = r.suggestions.filter((s) => s.kind === 'decision').map((s) => ({ text: s.proposed_title, quote: s.quote, was: s.proposed_title }));
  const decisions = asked.length > 0 ? asked : r.earlier && r.earlier.decisions.length > 0 ? r.earlier.decisions.map((text) => ({ text })) : [{ text: '' }];
  const actions = r.suggestions
    .filter((s) => s.kind === 'action')
    .map((s) => {
      const row = {
        description: s.proposed_title,
        owner: s.proposed_owner_id != null ? String(s.proposed_owner_id) : s.proposed_client_owner ? CLIENT_OWNER : '',
        client: s.proposed_client_owner ?? '',
        due: s.proposed_due_on ?? '',
      };
      return { ...row, quote: s.quote, was: row };
    });
  return { decisions, actions };
}

const kept = <T extends { removed?: boolean }>(rows: T[]) => rows.filter((row) => !row.removed);
export { kept };

/** The station on screen when the page is not told which (no tracking read): where the minutes stand. */
export function stationOf(r: Readback): Station {
  if (r.stage === 'confirmation') return r.can_confirm ? 'actions' : 'meeting';
  if (r.stage === 'draft') return 'draft';
  if (r.audience !== 'client') return 'draft';
  const approved = r.review.history.length > 0 && r.review.history[r.review.history.length - 1].verdict === 'approve';
  if (approved) return 'send';
  return r.document?.can_request_review ? 'draft' : 'review';
}

/** Sections of the client minutes that only repeat the Actions list. */
export const REPEATS = new Set(['owners', 'deadlines']);
export const wordCount = (text: string) => (text.trim() === '' ? 0 : text.trim().split(/\s+/).length);
/** A section's heading as the draft names it: "executive_summary" reads "Executive summary". */
export const sectionName = (heading: string) => {
  const words = heading.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};
export const dayWords = (iso: string) => (iso ? new Date(`${iso}T12:00:00`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) : 'No date');
const shorten = (text: string) => `“${text.length > 40 ? `${text.slice(0, 39)}…` : text}”`;

/** The row's change from what Tola suggested, in one line for its floating tag; null when it is as suggested. A row the PM added is new. */
export function actionChange(row: ActionRow, ownerName: (row: Pick<ActionRow, 'owner' | 'client'>) => string): { was: string } | 'new' | null {
  if (!row.was) return row.description.trim() === '' ? null : 'new';
  if (row.due !== row.was.due) return { was: dayWords(row.was.due) };
  if (row.owner !== row.was.owner || row.client !== row.was.client) return { was: row.was.owner === '' ? 'no owner' : ownerName(row.was) };
  if (row.description !== row.was.description) return { was: shorten(row.was.description) };
  return null;
}
export function decisionChange(row: DecisionRow): { was: string } | 'new' | null {
  if (row.was === undefined) return row.text.trim() === '' ? null : 'new';
  return row.text !== row.was ? { was: shorten(row.was) } : null;
}

/** The figures of the confirm receipt: what is kept, who owns it, and what is due next. */
export function actionFigures(decisions: DecisionRow[], actions: ActionRow[]) {
  const keptDecisions = kept(decisions).filter((d) => d.text.trim() !== '');
  const keptActions = kept(actions).filter((a) => a.description.trim() !== '');
  const psl = keptActions.filter((a) => a.owner !== '' && a.owner !== CLIENT_OWNER).length;
  const client = keptActions.filter((a) => a.owner === CLIENT_OWNER).length;
  const none = keptActions.filter((a) => a.owner === '').length;
  const dated = keptActions.filter((a) => a.due !== '').sort((a, b) => a.due.localeCompare(b.due));
  return { decisions: keptDecisions.length, actions: keptActions.length, psl, client, none, next: dated[0] ?? null };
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

const WAT_MS = 3600000;

/** A date field's "2026-12-09T14:30" read as Lagos time (WAT, UTC+1 all year), as the instant the server wants; '' stays ''. */
export const instant = (local: string) => (local ? new Date(`${local}:00+01:00`).toISOString() : '');

/** The saved instant as the date field's Lagos-time minute, whatever the browser's own zone. */
export function meetingMinute(saved: string): string {
  const date = new Date(saved);
  if (!Number.isFinite(date.getTime())) return '';
  return new Date(date.getTime() + WAT_MS).toISOString().slice(0, 16);
}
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
    makeCommand({ id: IDS.notes, label: 'Add the notes again', url: `${route}/minutes/notes`, tokens, action: null, successStatuses: [200], contentType: 'multipart/form-data', ...noToken }),
    makeCommand({ id: IDS.answer, label: 'Record the client’s answer', url: `${route}/minutes/client-answer`, tokens, action: null, successStatuses: [200], ...noToken }),
  ];
}
