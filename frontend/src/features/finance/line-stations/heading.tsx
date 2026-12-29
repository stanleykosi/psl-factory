// 14 Dec 2026 (FL4, FL5 and FL8 boards): the work page's header on the three Finance lines, and where each line's station words come from.
// "Fixed assets" with FINANCE / FIXED ASSETS · NOVEMBER 2026 above it, the entity, period and people under it, and the one tag: DONE, YOUR TURN
// or WAITING (CHIDI IS WORKING while Chidi reads). The title and tag are the line's own; nothing here decides who may act.
import { Tag } from '@/components';

import type { InvoiceHeading } from '../invoice-stations/InvoiceHeader';

type Head = { entity: string | null; period: string | null; finance_lead: string | null; preparer: string | null };
type Read = { header: Head; investigated: boolean; texts: Record<string, string | null>; reviewers?: string[] };

/** The line's panel key, its page title and what the line is called in the breadcrumb. */
export const FINANCE_LINES: Record<string, { panel: string; title: string; what: string; crumb: string }> = {
  'finance-ppe/v1': { panel: 'ppe-stations', title: 'Fixed assets', what: 'Property, plant and equipment', crumb: 'FIXED ASSETS' },
  'finance-schedules/v1': { panel: 'schedules-stations', title: 'Schedules', what: 'Other workbook schedules', crumb: 'SCHEDULES' },
  'finance-forecast/v1': { panel: 'forecast-stations', title: 'Cash forecast', what: '13-week cash forecast', crumb: 'CASH FORECAST' },
};

export const isFinanceLine = (line: string) => Object.hasOwn(FINANCE_LINES, line);

/** 'Finance Lead Ada Obi'; an account whose own name already starts with the role is not given it twice. */
export const financeLead = (name: string | null | undefined) => (!name ? null : /^finance lead\b/i.test(name) ? name : `Finance Lead ${name}`);

export function financeHeading(line: string, r: Read, turn: boolean | null, finished: boolean): InvoiceHeading {
  const own = FINANCE_LINES[line];
  const h = r.header;
  const lead = line === 'finance-forecast/v1' ? null : financeLead(h.finance_lead);
  const subtitle = [h.entity, own.what, h.period, lead].filter(Boolean).join(' · ');
  const badge = !r.investigated ? (
    <Tag tone="agent" pulse className="work-state">
      CHIDI IS WORKING
    </Tag>
  ) : finished ? (
    <Tag tone="done" className="work-state">
      DONE
    </Tag>
  ) : turn === null ? null : (
    <Tag tone={turn ? 'person' : 'waiting'} className="work-state">
      {turn ? 'YOUR TURN' : 'WAITING'}
    </Tag>
  );
  return { title: own.title, subtitle, crumbs: [{ label: 'Finance', href: '/finance/reports' }], current: `${own.crumb}${h.period ? ` · ${h.period.toUpperCase()}` : ''}`, badge, tabs: true };
}
