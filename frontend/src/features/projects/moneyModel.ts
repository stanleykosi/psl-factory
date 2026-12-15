// SCR-12 Money tab: the live GET /projects/{case_id}/money body, its guard and the words shown. Pure functions only.
// Amounts are decimal strings formatted as text (formatAmount); nothing here adds, totals, rounds or converts an amount,
// and nothing is inferred: invoice status, paid and owed come from their own fields, a value the backend does not know
// is Unknown, never 0 (INV-UNKNOWN, INV-FACTS).
import type { operations } from '@/api/live-schema';
import { formatAmount, formatDayMonth, UNKNOWN } from '@/components';

import type { Journey } from './model';

export type Money = operations['workspaces_money']['responses'][200]['content']['application/json'];
export type MoneyItem = Money['items'][number];
export type MoneyInvoice = MoneyItem['invoices'][number];
export type MoneySource = MoneyItem['sources'][number];
export type MoneyChange = MoneyItem['changes'][number];

export const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);

const textOrNull = (value: unknown) => value === null || typeof value === 'string';

function isInvoice(value: unknown): boolean {
  return isObject(value) && Number.isInteger(value.id) && typeof value.currency === 'string' && typeof value.reference === 'string' && typeof value.status === 'string' && textOrNull(value.paid) && textOrNull(value.owed);
}

function isSource(value: unknown): boolean {
  return isObject(value) && typeof value.label === 'string' && textOrNull(value.kind) && textOrNull(value.reference) && textOrNull(value.at);
}

function isChange(value: unknown): boolean {
  return isObject(value) && Number.isInteger(value.link_id) && typeof value.reference === 'string' && typeof value.note === 'string' && value.additional_amount === null;
}

function isItem(value: unknown): value is MoneyItem {
  return (
    isObject(value) &&
    typeof value.key === 'string' &&
    typeof value.label === 'string' &&
    textOrNull(value.amount) &&
    typeof value.currency === 'string' &&
    textOrNull(value.due_date) &&
    textOrNull(value.completed_at) &&
    textOrNull(value.missing_reason) &&
    (value.milestone_id === null || Number.isInteger(value.milestone_id)) &&
    (value.stage_position === null || Number.isInteger(value.stage_position)) &&
    typeof value.contract_stage === 'boolean' &&
    Array.isArray(value.invoices) &&
    value.invoices.every(isInvoice) &&
    Array.isArray(value.sources) &&
    value.sources.every(isSource) &&
    Array.isArray(value.changes) &&
    value.changes.every(isChange)
  );
}

/** A body the tab can draw: every item has the shape it is drawn with; anything else is a bad body, not a crash. */
export function isMoney(body: unknown): body is Money {
  return isObject(body) && Array.isArray(body.items) && body.items.every(isItem) && typeof body.limited === 'boolean' && typeof body.as_of === 'string';
}

/** "NGN 4,250,000.00", "USD 1,000.00": the item's own currency code before the grouped amount, never converted. Undefined
 *  when the amount is null or not a decimal string; the caller shows Unknown. */
export function amountText(amount: string | null, currency: string): string | undefined {
  if (amount === null) return undefined;
  const digits = formatAmount(amount, { sign: false });
  return digits === UNKNOWN ? undefined : `${currency} ${digits}`;
}

/** The printable invoice for an invoice's read url (/api/v1/projects/<case>/billing-invoices/<id>); undefined for any other url. */
export function documentHref(apiUrl: string): string | undefined {
  const match = /^\/api\/v1\/projects\/([A-Za-z0-9_~-][A-Za-z0-9._~-]*)\/billing-invoices\/(\d+)$/.exec(apiUrl);
  return match ? `/finance/invoices/${match[1]}/${match[2]}` : undefined;
}

/** The invoices of an item as sent, in order: reference and status text, paid and owed as text (undefined = Unknown). */
export function invoiceLines(item: MoneyItem) {
  return item.invoices.map((invoice) => ({
    id: invoice.id,
    document: documentHref(invoice.api_url),
    reference: invoice.reference,
    status: invoice.status,
    paid: amountText(invoice.paid, invoice.currency),
    owed: amountText(invoice.owed, invoice.currency),
  }));
}

/** The number before a stage's label; nothing for a row with no stage position. */
export const stageLabel = (item: Pick<MoneyItem, 'label' | 'stage_position'>) => (item.stage_position === null ? item.label : `${item.stage_position} · ${item.label}`);

// F01 billing record (the PM's Money tab): the signed SOW's stages as the project read and the money read send them.
// Nothing here adds or totals an amount; each figure is the one a stage's own record carries.
export type InvoiceState = NonNullable<MoneyItem['state']>;
type BillingFacts = NonNullable<Journey['facts']['finance']>;
export type BillingStage = NonNullable<BillingFacts['billing']>[number];
/** The signed record's own facts and totals, when the project read sends them (null amounts stay Unknown, never 0). */
export type BillingRecord = NonNullable<BillingFacts['record']>;

export type StageRow = {
  position: number;
  name: string;
  percent: string;
  onSigning: boolean;
  milestone: string | null;
  amount: string | null;
  currency: string;
  reference: string | null;
  document: string | undefined;
  state: InvoiceState;
  due: string | null;
  completedAt: string | null;
  sentOn: string | null;
  paidOn: string | null;
};

/** The project read's billing stages, each with the planned due date, completion and printable invoice the money read adds. */
export function stageRows(billing: readonly BillingStage[], items: readonly MoneyItem[]): StageRow[] {
  return billing.map((stage) => {
    const item = items.find((i) => i.contract_stage && i.stage_position === stage.position);
    const invoice = stage.invoice_reference === null ? undefined : item?.invoices.find((i) => i.reference === stage.invoice_reference);
    return {
      position: stage.position,
      name: stage.name,
      percent: stage.percent,
      onSigning: stage.on_signing,
      milestone: stage.milestone,
      amount: stage.amount,
      currency: stage.currency,
      reference: stage.invoice_reference,
      document: invoice ? documentHref(invoice.api_url) : undefined,
      state: stage.state,
      due: item?.due_date ?? stage.state.due_date,
      completedAt: item?.completed_at ?? null,
      sentOn: stage.sent_on ?? null,
      paidOn: stage.paid_on ?? null,
    };
  });
}

export type StateTone = 'ready' | 'draft' | 'sent' | 'overdue' | 'paid' | 'waiting';

const TONES: Record<InvoiceState['code'], StateTone> = { waiting: 'waiting', ready: 'ready', draft: 'draft', issued: 'waiting', sent: 'sent', overdue: 'overdue', part_paid: 'sent', paid: 'paid', voided: 'waiting', unknown: 'waiting' };

/** The tag for an invoice state: the API's own label, with the due date on a sent invoice and the days on an overdue one. */
export function stateTag(state: InvoiceState, paidOn?: string | null): { tone: StateTone; text: string } {
  const tone = TONES[state.code];
  const days = state.days_overdue;
  if (state.code === 'paid' && paidOn) return { tone, text: `${state.label} · ${formatDayMonth(paidOn)}` };
  if (state.code === 'overdue' && days !== null) return { tone, text: `${state.label} · ${days} ${days === 1 ? 'day' : 'days'}` };
  if ((state.code === 'issued' || state.code === 'sent' || state.code === 'part_paid') && state.due_date) return { tone, text: `${state.label} · due ${formatDayMonth(state.due_date)}` };
  return { tone, text: state.label };
}

const WEEKDAY_DATE = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });

/** "Fri 16 Apr 2027" for a calendar date or a timestamp (read in WAT); undefined when missing or unreadable. */
export function weekdayDate(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const at = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00Z` : value);
  return Number.isNaN(at.getTime()) ? undefined : WEEKDAY_DATE.format(at).replace(',', '');
}

/** "₦8,580,000": naira written with its sign and no decimals, as the board draws it; another currency keeps its code. Undefined when unknown. */
export function stageAmount(amount: string | null, currency: string): string | undefined {
  if (amount === null) return undefined;
  const digits = formatAmount(amount, { sign: false });
  if (digits === UNKNOWN) return undefined;
  const whole = digits.endsWith('.00') ? digits.slice(0, -3) : digits;
  return currency === 'NGN' ? `₦${whole}` : `${currency} ${whole}`;
}

const CURRENCY_NAMES: Record<string, string> = { NGN: 'Naira', USD: 'US dollars', EUR: 'Euro', GBP: 'Pounds' };

/** "Naira · fixed price, billed by milestone": the currency's name (its code when unnamed) and the API's basis. */
export const contractBasis = (record: Pick<BillingRecord, 'currency' | 'basis'>) => `${CURRENCY_NAMES[record.currency] ?? record.currency} · ${record.basis}`;

/** "the PM, PMO Lead, Finance Lead and CEO": the approvers in the order sent. */
export function approverList(approvers: readonly string[]): string {
  const named = approvers.map((a, i) => (i === 0 ? `the ${a}` : a));
  return named.length < 2 ? named.join('') : `${named.slice(0, -1).join(', ')} and ${named[named.length - 1]}`;
}

/** The signed SOW's source on any stage row: when the billing record was made from it. */
export function signedSource(items: readonly MoneyItem[]): MoneySource | undefined {
  for (const item of items) {
    const source = item.sources.find((s) => s.kind === 'agreement');
    if (source) return source;
  }
  return undefined;
}
