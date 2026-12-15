'use client';

// 14 Dec 2026 (F01 · Invoicing boards): the work page's header on the invoice line. "Invoice" (or "Correct an invoice"), the project,
// client, stage, number and Finance Lead under it, INVOICES / number · project · stage above it, and the one tag: the invoice's own
// (OVERDUE · 3 DAYS, PART-PAID · BALANCE OVERDUE, VOIDED) when the read gives one, else DONE, YOUR TURN or WAITING. The More menu's
// "Correct this invoice" is offered once the invoice is issued, off with its reason when the read says it can't be corrected.
import type { ReactNode } from 'react';

import { Tag, type MenuItem } from '@/components';
import { PAYMENTS_PATH } from '../payments/model';

import { headerOf, type Readback } from './model';

export type InvoiceHeading = { title: string; subtitle: string; crumbs: { label: string; href?: string }[]; current: string; badge: ReactNode; tabs: boolean };

export function invoiceHeading(r: Readback, correcting: boolean, turn: boolean | null, finished: boolean): InvoiceHeading {
  const head = headerOf(r, correcting);
  const badge = r.tag ? (
    <span className={`inv-tag work-state ${r.tag.tone === 'overdue' ? 'inv-tag--overdue' : 'inv-tag--quiet'}`}>{r.tag.text}</span>
  ) : finished ? (
    <Tag tone="done" className="work-state">
      DONE
    </Tag>
  ) : turn === null ? null : (
    <Tag tone={turn ? 'person' : 'waiting'} className="work-state">
      {turn ? 'YOUR TURN' : 'WAITING'}
    </Tag>
  );
  return { title: head.title, subtitle: head.subtitle, crumbs: [{ label: 'Invoices', href: PAYMENTS_PATH }], current: head.crumb, badge, tabs: !correcting };
}

/** "Correct this invoice" in the More menu on every invoice (the boards draw "…" on each); off, with why, until it is sent. */
export function correctItem(r: Readback, open: () => void): MenuItem | null {
  if (!r.invoice) return null;
  const c = r.paid.correction;
  const ready = c.can_request || (c.pending !== null && c.pending.can_approve);
  return { key: 'invoice.correct', label: 'Correct this invoice', onSelect: open, disabledReason: ready ? undefined : (c.request_reason ?? c.pending?.approve_reason ?? undefined) };
}
