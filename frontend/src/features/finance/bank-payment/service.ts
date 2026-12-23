import { expectResponse, positiveId, revision as validRevision } from '@/api/validate';
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

export type InvoicePath = { case_id: string; issue_id: number };
const base = '/api/v1/projects/{case_id}/invoices/{issue_id}/payments';
const payment = `${base}/{receipt_id}` as const;

export const options = (path: InvoicePath) => call(liveApi.GET(base, { params: { path } }));
export const details = (path: InvoicePath, receipt_id: number) =>
  call(liveApi.GET(payment, { params: { path: { ...path, receipt_id } } }));
export type Options = Awaited<ReturnType<typeof options>>;
export type Detail = Awaited<ReturnType<typeof details>>;
export type Stage = 'record' | 'supply' | 'verify' | 'allocate';

// Files are only accessible from the actor's current invoice and receipt.
export function proofLink(path: InvoicePath, row: Detail, kind: 'report' | 'verification') {
  const url = kind === 'report' ? row.report_url : row.verification_url;
  const key = kind === 'report' && row.amount_update_id !== null ? 'reported-amount' : kind;
  return url === `/api/v1/projects/${path.case_id}/invoices/${path.issue_id}/payments/${row.id}/proof/${key}` ? url : null;
}

export function availableStage(invoice: Options, receipt: Detail | null): Stage | null {
  if (!receipt) return invoice.can_report ? 'record' : null;
  if (receipt.reversed || receipt.revision !== invoice.revision) return null;
  if (receipt.verified_lot_id === null) {
    if (receipt.can_supply_amount && receipt.reported.amount === null) return 'supply';
    return !receipt.verification_hold && receipt.verification_roles.length ? 'verify' : null;
  }
  return !receipt.allocation_hold && receipt.allocation_roles.length && invoice.remaining_due != null && receipt.remaining_cash != null
    ? 'allocate' : null;
}

function upload(body: Record<string, string | number | boolean | undefined>, file?: File) {
  const data = new FormData();
  for (const [name, value] of Object.entries(body)) {
    if (name !== 'file' && value !== undefined) data.append(name, String(value));
  }
  if (file) data.append('file', file);
  return data;
}

function checkedReceipt<T extends { id: number; receipt_id: number; revision: number }>(value: T) {
  expectResponse(positiveId(value.id) && positiveId(value.receipt_id) && validRevision(value.revision));
  return value;
}

/** Preserve decimal strings and the exact selected record. The server checks money and roles. */
export async function save(path: InvoicePath, invoice: Options, receipt: Detail | null, form: HTMLFormElement, role?: string, file?: File) {
  const stage = availableStage(invoice, receipt);
  const data = new FormData(form);
  const text = (name: string) => String(data.get(name) ?? '').trim();
  const revision = invoice.revision;
  if (stage === 'record' && file && data.has('confirmed')) {
    const amount_basis = text('amount_basis') || invoice.basis;
    if (amount_basis !== 'gross_including_tax' && amount_basis !== 'net_excluding_tax') throw new Error('Confirm the tax basis before recording this payment.');
    const body: operations['bank_payments_report']['requestBody']['content']['multipart/form-data'] = {
      revision, customer: invoice.customer, currency: invoice.currency, amount_basis,
      source: invoice.bank_source || text('source'), amount: text('amount'), transaction_ref: text('transaction_ref'),
      received_at: `${text('received_at')}+01:00`, locator: text('locator'), file: file.name,
    };
    return call(liveApi.POST(base, { params: { path, ...csrfHeader }, body, bodySerializer: () => upload(body, file) })).then(checkedReceipt);
  }
  if (receipt) {
    const params = { path: { ...path, receipt_id: receipt.id }, ...csrfHeader };
    if (stage === 'supply' && file) {
      const body = { revision, amount: text('amount'), locator: text('locator'), file: file.name, reason: text('reason') };
      return call(liveApi.POST(`${payment}/reported-amount`, { params, body, bodySerializer: () => upload(body, file) })).then(checkedReceipt);
    }
    if (stage === 'verify' && role && receipt.verification_roles.includes(role) && data.has('confirmed') &&
        (!receipt.independent_file_required || file)) {
      const body = {
        revision, role, confirmed: true,
        ...(receipt.amount_update_id === null ? {} : { reported_amount_id: receipt.amount_update_id }),
        ...(file ? { locator: text('locator'), file: file.name } : {}),
      };
      return call(liveApi.POST(`${payment}/verification`, { params, body, bodySerializer: () => upload(body, file) })).then(checkedReceipt);
    }
    if (stage === 'allocate' && role && receipt.allocation_roles.includes(role) && data.has('confirmed')) {
      const body = { revision, role, amount: text('amount'), reason: text('reason'), key: crypto.randomUUID() };
      return call(liveApi.POST(`${payment}/allocations`, { params, body })).then(checkedReceipt);
    }
  }
  throw new Error('Check the payment fields and required proof before continuing.');
}
