// @vitest-environment jsdom
// The printed invoice (PSL sample layout). The fixture has the shape of GET /projects/{case}/billing-invoices/{id}; nothing
// here proves a real ledger, only that the page shows what it is given, derives the VAT split exactly and reads "—" for the rest.
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { LiveInvoice } from '@/api/types';
import { InvoiceDocument } from '@/features/finance/invoice-document/InvoiceDocument';
import { billingPeriod, dateIssued, documentModel, money, splitGross, toMinor, tranche } from '@/features/finance/invoice-document/model';
import { INVOICE_SETTINGS } from '@/features/finance/invoice-document/settings';
import { documentHref } from '@/features/projects/moneyModel';

const lagoon = (over: Partial<LiveInvoice['document']> = {}, top: Partial<LiveInvoice> = {}): LiveInvoice => ({
  id: 41,
  reference: 'PSL-LAGOON-DEC2026-0001',
  version: 1,
  issued_at: '2026-12-03T09:30:00+01:00',
  delivered_at: null,
  currency: 'NGN',
  amount: '2750000.00',
  paid: null,
  owed: null,
  preparation_id: 7,
  issue_id: 5,
  delivery_id: null,
  payments_url: null,
  corrections_url: '/api/v1/projects/c/financial-corrections',
  document: {
    stage: 'completion',
    stage_label: 'Completion',
    service: 'patient app',
    milestone: 'Go-live',
    customer: 'Lagoon Health',
    customer_legal_name: 'Lagoon Health Limited',
    customer_address: '12 Marina Road\nLagos Island, Lagos',
    contract_total: '10000000.00',
    due_date: '2026-12-12',
    period_from: '2026-10',
    period_to: '2026-12',
    ...over,
  },
  ...top,
});

afterEach(() => vi.restoreAllMocks());

describe('invoice document model', () => {
  it('splits the Lagoon gross exactly and keeps balance due equal to the gross', () => {
    const m = documentModel(lagoon());
    expect(m.balanceDue).toBe('₦2,750,000.00');
    expect(m.subtotal).toBe('₦2,558,139.53');
    expect(m.vat).toBe('₦191,860.47');
    expect(m.vatLabel).toBe('VAT @ 7.5%');
    expect(m.tranche).toBe('27.5%');
    expect(m.contractTotal).toBe('₦10,000,000.00');
    expect(splitGross(toMinor('2750000.00')!)).toEqual({ net: 255813953n, vat: 19186047n });
  });

  it('never adds to the gross: net plus VAT is the gross for awkward amounts', () => {
    for (const gross of ['0.01', '1.00', '999.99', '123456789.12']) {
      const g = toMinor(gross)!;
      const { net, vat } = splitGross(g);
      expect(net + vat).toBe(g);
    }
  });

  it('reads the eight-place amount the server stores', () => {
    const m = documentModel(lagoon({}, { amount: '2750000.00000000' }));
    expect([m.balanceDue, m.subtotal, m.vat, m.tranche]).toEqual(['₦2,750,000.00', '₦2,558,139.53', '₦191,860.47', '27.5%']);
  });

  it('reads — for everything the record does not hold, never 0', () => {
    const m = documentModel(lagoon({ customer_legal_name: null, customer_address: null, contract_total: null, milestone: null, period_from: '', period_to: '' }, { issued_at: null }));
    expect(m.dateIssued).toBe('—');
    expect(m.billingPeriod).toBe('—');
    expect(m.address).toEqual(['—']);
    expect(m.contractTotal).toBe('—');
    expect(m.tranche).toBe('—');
    expect(m.servicePeriod).toBe('—');
    expect(m.customer).toBe('Lagoon Health');
    expect(m.description).toBe('patient app · Completion');
  });

  it('shows — for amounts it cannot read and a zero contract total', () => {
    expect(money(null, 'NGN')).toBe('—');
    expect(tranche(275000000n, 0n)).toBe('—');
    expect(tranche(null, 100n)).toBe('—');
    expect(toMinor('1e3')).toBeNull();
    expect(toMinor('12.345')).toBeNull();
    expect(toMinor('12.30000001')).toBeNull();
    expect(toMinor('2750000.00000000')).toBe(275000000n);
    expect(toMinor('32.25000000')).toBe(3225n);
    expect(toMinor('-5')).toBeNull();
    const m = documentModel(lagoon({}, { amount: 'abc' }));
    expect([m.subtotal, m.vat, m.balanceDue, m.tranche]).toEqual(['—', '—', '—', '—']);
  });

  it('formats dates and periods the way the PSL sample does', () => {
    expect(dateIssued('2026-08-22T10:00:00+01:00')).toBe('22 AUGUST 2026');
    expect(dateIssued('not a date')).toBe('—');
    expect(billingPeriod('2026-08', '2026-08')).toBe('AUG2026');
    expect(billingPeriod('2026-10', '2026-12')).toBe('OCT2026 – DEC2026');
    expect(tranche(70000000n, 3500000000n)).toBe('2%');
    expect(tranche(700000000n, 3500000000n)).toBe('20%');
  });

  it('links the Money tab to the document only from an invoice read url', () => {
    expect(documentHref('/api/v1/projects/abc-1/billing-invoices/41')).toBe('/finance/invoices/abc-1/41');
    expect(documentHref('/api/v1/projects/abc-1/billing-invoices/41/../x')).toBeUndefined();
    expect(documentHref('https://evil.test/api/v1/projects/a/billing-invoices/1')).toBeUndefined();
  });
});

describe('invoice document view', () => {
  it('lays out the PSL sample page from the record', () => {
    const { container } = render(<InvoiceDocument invoice={lagoon()} />);
    const page = within(screen.getByRole('article', { name: 'Invoice PSL-LAGOON-DEC2026-0001' }));
    expect(page.getByRole('heading', { name: 'INVOICE' })).toBeTruthy();
    expect(page.getByText('Invoice No: PSL-LAGOON-DEC2026-0001')).toBeTruthy();
    expect(page.getByText('3 DECEMBER 2026')).toBeTruthy();
    expect(page.getByText('OCT2026 – DEC2026')).toBeTruthy();
    expect(page.getByText('Lagoon Health Limited')).toBeTruthy();
    expect(page.getByText('Lagos Island, Lagos')).toBeTruthy();
    for (const header of ['S/N', 'DESCRIPTION', 'SERVICE PERIOD', 'TOTAL PROJECT AMOUNT', 'TRANCHE', 'TOTAL COST (₦)']) expect(page.getByRole('columnheader', { name: header })).toBeTruthy();
    expect(page.getByText('patient app · Completion (Go-live)')).toBeTruthy();
    expect(page.getByText('27.5%')).toBeTruthy();
    expect(page.getByText('SUBTOTAL').nextSibling?.textContent).toBe('₦2,558,139.53');
    expect(page.getByText('VAT @ 7.5%').nextSibling?.textContent).toBe('₦191,860.47');
    expect(page.getByText('BALANCE DUE').nextSibling?.textContent).toBe('₦2,750,000.00');
    expect(page.getByText('Bank Name: Sandbox Bank')).toBeTruthy();
    expect(page.getByText('Account Name: Invoicr Test Account')).toBeTruthy();
    expect(page.getByText('Number: 0000000000')).toBeTruthy();
    expect(page.getByText('For clarifications, contact: finance@theproductstudiohq.com')).toBeTruthy();
    expect(page.getByText('PRODUCT STUDIO LIMITED')).toBeTruthy();
    expect(page.getByText('Registered Number — RC 7258064')).toBeTruthy();
    expect(page.getByText('Tax ID — 2522549558394')).toBeTruthy();
    expect(container.querySelector('article')?.getAttribute('data-template')).toBe(INVOICE_SETTINGS.templateLabel);
  });

  it('shows — in the unknown places and prints from the button', () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
    render(<InvoiceDocument invoice={lagoon({ customer_address: null, contract_total: null }, { issued_at: null })} />);
    const page = within(screen.getByRole('article'));
    expect(page.getAllByText('—').length).toBeGreaterThanOrEqual(5);
    expect(page.queryByText('₦0.00')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Download PDF' }));
    expect(print).toHaveBeenCalledOnce();
  });
});
