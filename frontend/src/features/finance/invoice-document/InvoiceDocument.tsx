'use client';

// The invoice as a printed page in PSL's own layout (PSL sample, project tranche version). The page is A4; "Download PDF"
// is the browser's print dialog with a print stylesheet that leaves only this page. Display only: every value comes from
// documentModel, which reads the invoice record and shows "—" for what the record does not hold.
import { Button } from '@/components';
import type { LiveInvoice } from '@/api/types';

import { documentModel } from './model';
import { INVOICE_SETTINGS } from './settings';

import './invoice-document.css';

export function InvoiceDocument({ invoice }: { invoice: LiveInvoice }) {
  const m = documentModel(invoice);
  const { company } = INVOICE_SETTINGS;
  const draft = !invoice.issue_id;
  const copy = invoice.printable?.delivery?.copy;
  return (
    <div className="invdoc-wrap">
      <div className="invdoc-toolbar">
        <Button kind="secondary" onClick={() => window.print()}>{draft ? 'Print draft' : 'Print this view'}</Button>
        {invoice.printable?.hold && <span className="invdoc-hint">{invoice.printable.hold}</span>}
      </div>
      <article className="invdoc" data-template={INVOICE_SETTINGS.templateLabel} aria-label={`Invoice ${m.reference}`}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img className="invdoc__logo" src="/psl-product-studio-logo.png" alt="Product Studio" />
        <h1 className="invdoc__title">{draft ? 'DRAFT INVOICE' : copy ? 'INVOICE · COPY' : 'INVOICE'}</h1>
        <div className="invdoc__head">
          <div>
            <p className="invdoc__ref">{draft ? 'Draft reference' : 'Invoice No'}: {m.reference}</p>
            {invoice.printable?.replaces && <p>Replaces {invoice.printable.replaces}</p>}
            <dl className="invdoc__meta">
              <dt>DATE ISSUED:</dt>
              <dd>{m.dateIssued}</dd>
              <dt>DUE DATE</dt>
              <dd>{invoice.document.due_date ?? '—'}</dd>
              <dt>BILLING PERIOD:</dt>
              <dd>{m.billingPeriod}</dd>
            </dl>
          </div>
          <div>
            <p className="invdoc__label">BILL TO:</p>
            <p className="invdoc__customer">{m.customer}</p>
            {m.address.map((line, i) => (
              <p key={i} className="invdoc__address">
                {line}
              </p>
            ))}
          </div>
        </div>
        {/* eslint-disable-next-line no-restricted-syntax -- a printed page: a fixed-layout table with the sample's own header, not an app data table */}
        <table className="invdoc__table">
          <thead>
            <tr>
              <th>S/N</th>
              <th>DESCRIPTION</th>
              <th>SERVICE PERIOD</th>
              <th>TOTAL PROJECT AMOUNT</th>
              <th>TRANCHE</th>
              <th>TOTAL COST ({invoice.currency === 'NGN' ? '₦' : invoice.currency})</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="invdoc__c">1</td>
              <td>{m.description}</td>
              <td>{m.servicePeriod}</td>
              <td className="invdoc__r">{m.contractTotal}</td>
              <td>{m.tranche}</td>
              <td className="invdoc__r">{m.lineTotal}</td>
            </tr>
          </tbody>
        </table>
        <div className="invdoc__totals">
          {m.tax !== null && <><div>
            <span>SUBTOTAL</span>
            <span>{m.subtotal}</span>
          </div>
          <div>
            <span>TAX</span>
            <span>{m.tax}</span>
          </div></>}
          {m.taxExcluded && <div><span>Tax: not applied</span></div>}
          <div className="invdoc__due"><span>INVOICE TOTAL</span><span>{m.total}</span></div>
          {!draft && <div>
            <span>BALANCE DUE</span>
            <span>{m.balanceDue}</span>
          </div>}
        </div>
        <footer className="invdoc__foot">
          <div>
            <p className="invdoc__strong">Contact Finance</p>
            <p>For clarifications, contact: {INVOICE_SETTINGS.contactEmail}</p>
          </div>
          <div>
            <p className="invdoc__strong">{company.name}</p>
            <p>{company.address}</p>
            <p>Registered Number — {company.registeredNumber}</p>
            <p>Tax ID — {company.taxId}</p>
          </div>
          {draft && <p className="invdoc__version">For review only. This invoice has not been issued.</p>}
        </footer>
      </article>
    </div>
  );
}
