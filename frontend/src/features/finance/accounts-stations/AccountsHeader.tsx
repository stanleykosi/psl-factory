// 14 Dec 2026 (FL3 Management accounts boards): the work page's header on the accounts line. "Management accounts", the entity and the
// month's accounts under it, FINANCE / MANAGEMENT ACCOUNTS · NOVEMBER 2026 above it, and the one tag (YOUR TURN, WAITING or DONE). The entity
// and month are the mapping's own; before there is a mapping the page keeps its ordinary header. The Finance Lead's name is the stations read's own (the person named on the
// workspace); when there is none it is left out.
import { Tag } from '@/components';
import type { InvoiceHeading } from '@/features/finance/invoice-stations/InvoiceHeader';
import { financeLead } from '@/features/finance/line-stations/heading';

import type { Back } from './model';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** "2026-11" as "November 2026"; anything else is left as given. */
export function monthWord(period: string): string {
  const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(period);
  return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : period;
}

export function accountsHeading(r: Back | undefined, turn: boolean | null, finished: boolean): InvoiceHeading | null {
  const mapping = r?.mapping;
  if (!mapping) return null;
  const month = monthWord(mapping.period);
  const badge = finished ? (
    <Tag tone="done" className="work-state">
      DONE
    </Tag>
  ) : turn === null ? null : (
    <Tag tone={turn ? 'person' : 'waiting'} className="work-state">
      {turn ? 'YOUR TURN' : 'WAITING'}
    </Tag>
  );
  return { title: 'Management accounts', subtitle: [`${mapping.entity}`, `${month} accounts`, financeLead(r?.stations?.finance_lead)].filter(Boolean).join(' · '), crumbs: [{ label: 'Finance', href: '/finance/reports' }], current: `Management accounts · ${month}`, badge, tabs: true };
}
