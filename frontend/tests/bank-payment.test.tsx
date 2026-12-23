// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components/Toast';
import { PaymentRecord } from '@/features/finance/bank-payment/PaymentRecord';
import { availableStage, proofLink, type Detail, type Options } from '@/features/finance/bank-payment/service';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));

const caseId = '00000000-0000-4000-8000-000000000032';
const path = { case_id: caseId, issue_id: 6 };
const base = `/api/v1/projects/${caseId}/invoices/6/payments`;
const facts = {
  customer: 'Training', source: 'BANK-1', transaction_ref: 'TEST-99', amount: '125.50', currency: 'NGN',
  amount_basis: 'gross_including_tax' as const, received_at: '2026-05-11T11:25:00+01:00',
};
const initial: Options = {
  revision: 7, issue_id: 6, reference: 'INV-17', issue_amount: '400.00', remaining_due: '400.00',
  customer: facts.customer, currency: 'NGN', basis: facts.amount_basis, can_report: true,
  bank_source: facts.source, reporting_hold: null, recent: [],
};
const reported: Detail = {
  id: 31, revision: 7, reported: facts, verified_lot_id: null, remaining_cash: null, reversed: false,
  can_supply_amount: false, amount_update_id: null, verification_roles: ['Finance'], independent_file_required: false,
  allocation_roles: [], report_url: `${base}/31/proof/report`, verification_url: null, verification_hold: null, allocation_hold: null,
};
const verified: Detail = { ...reported, verification_roles: [], verified_lot_id: 91, remaining_cash: '125.50',
  allocation_roles: ['Finance'], verification_url: `${base}/31/proof/verification` };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let invoice: Options;
let receipt: Detail | null;
let writes: Request[];
let failWrite: boolean;

beforeEach(() => {
  invoice = initial;
  receipt = null;
  failWrite = false;
  writes = [];
  setCsrfToken('test-csrf');
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    const address = new URL(request.url).pathname;
    if (request.method === 'GET') {
      if (address === base) return json(invoice);
      if (address === `${base}/31` && receipt) return json(receipt);
      return json({}, 404);
    }
    writes.push(request);
    if (failWrite) throw new Error('Lost connection');
    const revision = invoice.revision + 1;
    invoice = { ...invoice, revision, recent: [{ id: 31, facts }] };
    if (address === base) receipt = { ...reported, revision };
    else if (address === `${base}/31/verification`) receipt = { ...verified, revision };
    else if (address === `${base}/31/allocations`) {
      receipt = { ...verified, revision, remaining_cash: '0.00', allocation_hold: 'All of this payment has been applied.' };
      invoice = { ...invoice, remaining_due: '274.50' };
    } else return json({}, 404);
    return json({ id: 17, receipt_id: 31, revision }, 201);
  }));
});
afterEach(() => { setCsrfToken(null); vi.unstubAllGlobals(); });

const open = () => render(<ToastProvider><PaymentRecord caseId={caseId} issueId="6" /></ToastProvider>);
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const button = (name: string) => screen.findByRole('button', { name });
const submit = (action: HTMLElement) => fireEvent.submit(action.closest('form')!);
function withReceipt(value: Detail) {
  receipt = value;
  invoice = { ...initial, recent: [{ id: 31, facts }] };
}

describe('invoice payment record', () => {
  it('reads the invoice, records original proof, verifies, then applies the exact amount in separate presses', async () => {
    open();
    const record = await button('Record payment');
    expect(writes).toHaveLength(0);
    change('Bank transaction reference', 'TEST-99');
    change('Bank date and time (Lagos)', '2026-05-11T11:25');
    change('Amount received', '125.50');
    change('Statement reference', 'MAY-2');
    fireEvent.change(screen.getByLabelText('Bank statement (PDF)', { selector: 'input[type=file]' }), { target: { files: [new File(['%PDF-1.4 test'], 'test.pdf', { type: 'application/pdf' })] } });
    fireEvent.click(screen.getByRole('checkbox'));
    submit(record);
    const verify = await button('Verify payment');
    expect(writes).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Open bank statement' }).getAttribute('href')).toBe(`${base}/31/proof/report`);
    fireEvent.click(screen.getByRole('checkbox'));
    submit(verify);
    const allocate = await button('Apply to invoice');
    expect(writes).toHaveLength(2);
    change('Amount to apply', '125.50000000');
    change('Why does this payment belong to this invoice?', 'Customer identified INV-17.');
    fireEvent.click(screen.getByRole('checkbox'));
    submit(allocate);
    await screen.findByText('Still owed · NGN 274.50');
    expect(screen.queryByRole('button', { name: 'Apply to invoice' })).toBeNull();
    expect(writes.map(request => new URL(request.url).pathname)).toEqual([base, `${base}/31/verification`, `${base}/31/allocations`]);
    expect(writes.every(request => request.headers.get('X-CSRFToken') === 'test-csrf')).toBe(true);
    expect(writes[0].headers.get('content-type')).toMatch(/^multipart\/form-data/);
    expect(await writes[2].json()).toEqual({ revision: 9, role: 'Finance', amount: '125.50000000', reason: 'Customer identified INV-17.', key: expect.any(String) });
  });

  it('preserves the server’s separate review controls and keeps unrelated statement links out', async () => {
    withReceipt({ ...reported, report_url: `${base}/12/proof/report`, verification_roles: [], verification_hold: 'A different reviewer is required.' });
    open();
    fireEvent.click(await button('TEST-99'));
    expect(await screen.findByText('A different reviewer is required.')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Open bank statement' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Verify payment' })).toBeNull();
    expect(writes).toHaveLength(0);
  });

  it('holds an uncertain allocation and checks again without repeating the write', async () => {
    withReceipt(verified);
    failWrite = true;
    open();
    fireEvent.click(await button('TEST-99'));
    const allocate = await button('Apply to invoice');
    change('Amount to apply', '100.00');
    change('Why does this payment belong to this invoice?', 'Part payment');
    fireEvent.click(screen.getByRole('checkbox'));
    submit(allocate);
    const retry = await button('Check current records');
    expect(screen.queryByRole('button', { name: 'Apply to invoice' })).toBeNull();
    fireEvent.click(retry);
    await button('Apply to invoice');
    expect(writes).toHaveLength(1);
  });

  it('refuses mismatched invoice revisions and invalid issue ids', async () => {
    const invalid = render(<PaymentRecord caseId={caseId} issueId="6x" />);
    expect(globalThis.fetch).not.toHaveBeenCalled();
    invalid.unmount();
    withReceipt({ ...verified, revision: 9 });
    open();
    fireEvent.click(await button('TEST-99'));
    await waitFor(() => expect(screen.getByText(/changed while you were checking/)).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Apply to invoice' })).toBeNull();
    expect(writes).toHaveLength(0);
  });

  it('limits unknown amounts to a supplement, blocks reversals and open corrections, and checks exact proof paths', () => {
    expect(availableStage(initial, { ...reported, reported: { ...facts, amount: null }, can_supply_amount: true })).toBe('supply');
    expect(availableStage(initial, { ...verified, reversed: true })).toBeNull();
    expect(availableStage({ ...initial, remaining_due: null }, verified)).toBeNull();
    expect(availableStage(initial, { ...verified, allocation_hold: 'Check receipt.' })).toBeNull();
    expect(proofLink(path, { ...reported, report_url: 'https://outside.test/fake' }, 'report')).toBeNull();
    expect(proofLink(path, verified, 'verification')).toBe(`${base}/31/proof/verification`);
  });
});

it('uses the actual invoice currency for the editable amount', async () => {
  invoice = { ...initial, currency: 'USD' };
  open();
  const control = await screen.findByLabelText('Amount received');
  expect(control.closest('.psl-input')?.querySelector('.psl-affix')?.textContent).toBe('USD');
});
