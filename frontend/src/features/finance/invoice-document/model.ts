// The printed invoice from one billing-invoice read. Nothing is invented: a value the record does not hold reads "—", never 0.
// The amount billed and the current unpaid balance are separate. Never infer tax from an example rate.
import type { LiveInvoice } from '@/api/types';

export const DASH = '—';
const SYMBOLS: Record<string, string> = { NGN: '₦' };
const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

/** "2750000.00" -> 275000000n. The server stores amounts to eight places ("2750000.00000000"): zeros past the kobo are fine; any other
 *  fraction, or anything that is not a plain non-negative decimal, is unknown (null). */
export function toMinor(value: string | null | undefined): bigint | null {
  const match = /^(\d+)(?:\.(\d{1,2})(0{0,6}))?$/.exec(value ?? '');
  return match ? BigInt(match[1]) * 100n + BigInt((match[2] ?? '').padEnd(2, '0') || '0') : null;
}

const grouped = (whole: bigint) => whole.toString().replace(/\B(?=(\d{3})+$)/g, ',');

export function money(minor: bigint | null, currency: string): string {
  if (minor === null) return DASH;
  const symbol = SYMBOLS[currency] ?? `${currency} `;
  return `${symbol}${grouped(minor / 100n)}.${(minor % 100n).toString().padStart(2, '0')}`;
}

/** The stage as a share of the whole contract ("27.5%"), only when both are known and the contract is above zero. */
export function tranche(stage: bigint | null, contract: bigint | null): string {
  if (stage === null || contract === null || contract === 0n) return DASH;
  const hundredths = (stage * 10000n + contract / 2n) / contract;
  const text = `${hundredths / 100n}.${(hundredths % 100n).toString().padStart(2, '0')}`.replace(/\.?0+$/, '');
  return `${text}%`;
}

export function dateIssued(iso: string | null): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Africa/Lagos' }).format(date).toUpperCase();
}

/** "2026-08" -> "AUG2026"; a range when the coverage spans months. */
export function billingPeriod(from: string | null, to: string | null): string {
  const one = (period: string | null) => {
    const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(period ?? '');
    return match ? `${MONTHS[Number(match[2]) - 1]}${match[1]}` : null;
  };
  const start = one(from);
  const end = one(to);
  if (!start || !end) return start ?? end ?? DASH;
  return start === end ? start : `${start} – ${end}`;
}

export type InvoiceDocumentModel = {
  reference: string;
  dateIssued: string;
  dueDate: string;
  billingPeriod: string;
  customer: string;
  address: string[];
  description: string;
  servicePeriod: string;
  contractTotal: string;
  tranche: string;
  lineTotal: string;
  subtotal: string;
  tax: string | null;
  taxExcluded: boolean;
  total: string;
  balanceDue: string;
};

export function documentModel(invoice: LiveInvoice): InvoiceDocumentModel {
  const { document: doc, currency } = invoice;
  const gross = toMinor(invoice.amount);
  const parts = invoice.printable?.amounts;
  const net = toMinor(parts?.net);
  const tax = toMinor(parts?.tax);
  const itemised = parts?.basis === 'itemised' && net !== null && tax !== null && net + tax === gross;
  const stage = doc.milestone ? `${doc.stage_label} (${doc.milestone})` : doc.stage_label;
  const usageMonths = invoice.printable?.periods?.map(month => billingPeriod(month, month)).join(', ') || DASH;
  return {
    reference: invoice.printable?.number ?? invoice.reference,
    dateIssued: dateIssued(invoice.issued_at),
    dueDate: dateIssued(doc.due_date),
    billingPeriod: doc.stage === 'usage' ? usageMonths : billingPeriod(doc.period_from, doc.period_to),
    customer: doc.customer_legal_name ?? doc.customer ?? DASH,
    address: doc.customer_address ? doc.customer_address.split('\n').filter(Boolean) : [DASH],
    description: doc.service ? `${doc.service} · ${stage}` : stage,
    // A milestone-stage invoice covers a stage, not a service month: the record holds no service period.
    servicePeriod: doc.stage === 'usage' ? usageMonths : DASH,
    contractTotal: money(toMinor(doc.contract_total), currency),
    tranche: tranche(gross, toMinor(doc.contract_total)),
    lineTotal: money(itemised ? net : gross, currency),
    subtotal: money(itemised ? net : null, currency),
    tax: itemised ? money(tax, currency) : null,
    taxExcluded: parts?.basis === 'not_applied',
    total: money(gross, currency),
    balanceDue: money(toMinor(invoice.owed), currency),
  };
}
