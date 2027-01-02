'use client';

// 14 Dec 2026 (FL2 Ledger boards): the work page's header on the ledger line. FINANCE / LEDGER · NOVEMBER 2026 above "Ledger", the company, the month
// and what the work covers under it, and the one tag: DONE, YOUR TURN or WAITING. The boards also name the Finance Lead: the person assigned
// when they hold that role (the read's `finance_lead`), else it is left out rather than guessed.
import { Tag } from '@/components';
import type { InvoiceHeading } from '@/features/finance/invoice-stations/InvoiceHeader';
import { financeLead } from '@/features/finance/line-stations/heading';
import type { Readback } from '@/features/ledger-source/labels';

import { working } from './model';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** "2026-11" as "November 2026"; anything else as it was written, never invented. */
export function monthWords(period: string | null | undefined): string | null {
  const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(period ?? '');
  return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : (period ?? null) || null;
}

export function ledgerHeading(r: Readback | undefined, turn: boolean | null, finished: boolean, cancelled = false): InvoiceHeading {
  const month = monthWords(r?.source.accounting_period);
  // For Chidi's reading of a month the company is the organisation's name; a QuickBooks id is never shown as a name.
  const entity = r?.month_reading ? r.month_reading.company : r?.source.entity?.trim() ? r.source.entity : null;
  return {
    title: 'Ledger',
    subtitle: [entity, month, 'Ledger checks and trial balance', financeLead(r?.finance_lead)].filter(Boolean).join(' · '),
    crumbs: [{ label: 'Finance', href: '/finance/payments' }],
    current: month ? `Ledger · ${month}` : 'Ledger',
    badge: finished ? <Tag tone="done" className="work-state">DONE</Tag> : r?.month_reading && working(r) && !r.check_again && cancelled ? <Tag tone="neutral" className="work-state">STOPPED</Tag> : r?.month_reading && working(r) && !r.check_again && r.finding === '' ? <Tag tone="agent" className="work-state">CHIDI IS WORKING</Tag> : turn === null ? null : <Tag tone={turn ? 'person' : 'waiting'} className="work-state">{turn ? 'YOUR TURN' : 'WAITING'}</Tag>,
    tabs: true,
  };
}
