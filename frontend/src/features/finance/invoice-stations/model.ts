// 14 Dec 2026 (F01 · Invoicing boards): the invoice line's work page as three stations, Prepare, Send and Paid, from one read
// (GET /work/{id}/invoice-stations). Presentation only: who may approve, send, record a payment or correct is what the read says
// (can_approve, can_email, can_record, correction.can_request) with its reason in words; the server checks again on every press.
// Money is the read's decimal string, written as the boards write it ("₦11,440,000"); an unknown amount is "Unknown", never 0.
import type { paths } from '@/api/live-schema';
import { formatDayMonth, UNKNOWN } from '@/components';
import { financeLead } from '@/features/finance/line-stations/heading';
import { money } from '@/features/finance/naira';
import { weekdayDate } from '@/features/projects/moneyModel';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

export type Readback = paths['/api/v1/work/{work_id}/invoice-stations']['get']['responses'][200]['content']['application/json'];
export type Invoice = NonNullable<Readback['invoice']>;
export type Payment = Readback['paid']['payments'][number];
export type SendRow = Readback['send']['sends'][number];
export type InvoiceState = NonNullable<Readback['paid']['state']>;
export type Station = 'prepare' | 'send' | 'paid';
export const STATIONS: Station[] = ['prepare', 'send', 'paid'];

export const PSL_TO_CONFIRM = 'PSL to confirm';
const NOT_NOW = 'This can’t be done on this invoice now.';

export const IDS = {
  approve: 'invoice.approve',
  refresh: 'invoice.refresh',
  email: 'invoice.email',
  sent: 'invoice.record_sent',
  payment: 'invoice.record_payment',
  request: 'invoice.correction_request',
  approveCorrection: 'invoice.correction_approve',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

export function invoiceCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/invoice-stations`;
  const fix = { case_revision: r.case_revision };
  const pending = r.paid.correction.pending;
  return [
    makeCommand({ id: IDS.approve, label: 'Approve invoice', url: `${url}/approve`, action: null, tokens: { expected_revision: r.revision, case_revision: r.case_revision }, disabledReason: r.prepare.can_approve ? undefined : (r.prepare.approve_reason ?? NOT_NOW), successStatuses: [200] }),
    makeCommand({ id: IDS.refresh, label: 'Put it together again', url: `${url}/refresh`, action: null, tokens: { expected_revision: r.revision }, disabledReason: r.prepare.can_refresh ? undefined : NOT_NOW, successStatuses: [200] }),
    makeCommand({ id: IDS.email, label: 'Send invoice', url: `${url}/email`, action: null, tokens: {}, fixed: { delivery_revision: r.send.delivery_revision, last_send_id: r.send.last_send_id }, disabledReason: !r.send.delivery_revision ? (r.send.record_reason ?? NOT_NOW) : r.send.can_email ? undefined : (r.send.email_reason ?? NOT_NOW), successStatuses: [201] }),
    makeCommand({ id: IDS.sent, label: 'Record as sent', url: `${url}/sent`, action: null, tokens: {}, fixed: { delivery_revision: r.send.delivery_revision, last_send_id: r.send.last_send_id }, disabledReason: !r.send.delivery_revision ? (r.send.record_reason ?? NOT_NOW) : r.send.can_record ? undefined : (r.send.record_reason ?? NOT_NOW), successStatuses: [201] }),
    makeCommand({ id: IDS.payment, label: 'Record payment', url: `${url}/payments`, action: null, tokens: {}, contentType: 'multipart/form-data', disabledReason: r.paid.can_record ? undefined : (r.paid.record_reason ?? NOT_NOW), successStatuses: [201] }),
    makeCommand({ id: IDS.request, label: 'Approve void and prepare replacement', url: `${url}/correction`, action: 'request', tokens: fix, disabledReason: r.paid.correction.can_request ? undefined : (r.paid.correction.request_reason ?? NOT_NOW), successStatuses: [200] }),
    makeCommand({ id: IDS.approveCorrection, label: 'Approve void and prepare replacement', url: `${url}/correction`, action: 'approve', tokens: fix, disabledReason: pending?.can_approve ? undefined : (pending?.approve_reason ?? 'No correction is waiting for approval.'), successStatuses: [200] }),
  ];
}

/** "₦11,440,000" (kobo kept when there are any); Unknown when the read has no amount. */
export const naira = (amount: string | null | undefined, currency = 'NGN') => money(amount, currency, UNKNOWN);
/** "Fri 16 Apr 2027". */
export const longDay = (value: string | null | undefined) => weekdayDate(value) ?? UNKNOWN;
/** "Fri 16 Apr". */
export const shortDay = (value: string | null | undefined) => (weekdayDate(value) ?? UNKNOWN).replace(/ \d{4}$/, '');
/** "16 Apr". */
export const dayMonth = (value: string | null | undefined) => formatDayMonth(value).replace(/^0/, '');
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
export const days = (n: number) => plural(n, 'day', 'days');

/** The station on screen when the reader has not picked one: the current, else (all done) the last. */
export const stationOf = (r: Readback): Station => r.station ?? 'paid';

/** The page header the boards draw: "Invoice", the project, client, stage, number (Draft before it has one) and the Finance Lead. */
export function headerOf(r: Readback, correcting: boolean) {
  const inv = r.invoice;
  const number = inv?.number ?? 'Draft';
  const stage = inv?.stage ? `${inv.stage.name}, ${inv.stage.percent}%` : null;
  const subtitle = [inv?.project, inv?.client, stage, number, financeLead(r.finance_lead)].filter(Boolean).join(' · ');
  const crumb = [number, inv?.project?.toUpperCase(), (correcting ? 'Correct' : inv?.stage?.name)?.toUpperCase()].filter(Boolean).join(' · ');
  return { title: correcting ? 'Correct an invoice' : 'Invoice', subtitle, crumb };
}

/** What the stage bills on, as the receipt writes it: "Pilot live · 40% of the fee". */
export const stageText = (inv: Invoice) => (inv.stage ? `${inv.stage.name} · ${inv.stage.percent}% of the fee` : inv.line);

/** The paid station's state in the board's words, from the read's plain invoice state. */
export function paidState(r: Readback): { kind: 'issued' | 'sent' | 'overdue' | 'part_paid' | 'paid' | 'voided' | 'unknown' | 'none'; overdue: boolean } {
  const s = r.paid.state;
  if (!s) return { kind: 'none', overdue: false };
  const paidSome = s.paid !== null && Number(s.paid) > 0;
  if (s.code === 'overdue') return { kind: paidSome ? 'part_paid' : 'overdue', overdue: true };
  if (s.code === 'issued' || s.code === 'part_paid' || s.code === 'paid' || s.code === 'voided' || s.code === 'unknown') return { kind: s.code, overdue: false };
  return { kind: 'sent', overdue: false };
}

/** The receipt's contract lines (the signed record's totals and which stages are invoiced, left and paid). */
export function contractLines(r: Readback) {
  const c = r.contract;
  if (!c?.record) return null;
  const stages = c.stages;
  const invoiced = stages.filter((s) => s.invoice_reference !== null);
  const left = stages.filter((s) => s.invoice_reference === null);
  const paid = stages.filter((s) => s.state.code === 'paid');
  const currency = c.record.currency;
  return {
    contract: { value: naira(c.record.contract, currency), sub: `Signed SOW ${c.record.reference}` },
    invoiced: { value: naira(c.record.invoiced, currency), sub: `${invoiced.length} of ${stages.length} stages${invoiced.length === 1 ? ` · ${invoiced[0].name}` : ''}` },
    left: { value: naira(c.record.left_to_invoice, currency), sub: left.length === 0 ? 'Every stage is invoiced' : left.map((s) => s.name).join(', ') },
    paid: { value: naira(c.record.paid, currency), sub: paid.length === 0 ? 'Nothing paid yet' : paid.map((s) => (s.paid_on ? `${s.name} · paid ${formatDayMonth(s.paid_on).replace(/^0/, '')}` : s.name)).join(', ') },
  };
}

/** When it is due, in words, from the read's due basis. */
export function dueWords(inv: Invoice): string {
  if (inv.due_basis === 'planned_end') return `${inv.planned_milestone ?? 'The milestone'}’s planned end. Sent after it, it is due the day it’s sent.`;
  if (inv.due_basis === 'signing') return 'Billed on signing: due on the signing date, or the day it’s sent if that is later.';
  if (inv.due_basis === 'sent') return 'Due the day it’s sent.';
  return inv.why.due || 'Due on the date recorded for this invoice.';
}

/** "Sent by email to Adaora Nwosu" / "Recorded as sent by hand to …". */
export function sendWords(s: SendRow): string {
  if (s.kind === 'email') return `${s.copy ? 'A copy sent' : 'Sent'} by email to ${s.sent_to}`;
  return `${s.copy ? 'A copy sent' : 'Sent'} ${s.how_label.toLowerCase()} to ${s.sent_to}`;
}

/** How it went, without "Sent": "By email to Adaora Nwosu", "By hand to the finance office". */
export const sendHow = (s: SendRow): string => (s.kind === 'email' ? `By email to ${s.sent_to}` : `${s.how_label} to ${s.sent_to}`);

/** The last send that went out (the newest first in the read). */
export const lastSent = (r: Readback) => r.send.sends.find((s) => s.status === 'sent') ?? null;

/** Initials for a person's round mark ("Ada Okafor" → "AO"). */
export const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');

/** Why a payment form cannot be sent yet, in words; null when it can. */
export function paymentHeld(f: { amount: string; receivedOn: string; how: string; reference: string }): string | null {
  if (f.amount.trim() === '' || !/^\d+(\.\d{1,2})?$/.test(f.amount.replace(/,/g, '').trim()) || Number(f.amount.replace(/,/g, '')) <= 0) return 'Enter the amount received';
  if (f.receivedOn === '') return 'Choose the date it was received';
  if (f.how.trim() === '') return 'Say how it was paid';
  if (f.reference.trim() === '') return 'Enter the bank reference';
  return null;
}

/** Why a hand-sent record cannot be saved yet. */
export function sentHeld(f: { to: string; on: string }): string | null {
  if (f.to.trim() === '') return 'Say who it was sent to';
  if (f.on === '') return 'Choose the day it was sent';
  return null;
}

export { today } from '../calendar';
