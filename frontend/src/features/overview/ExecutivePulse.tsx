'use client';

// Executive Pulse & Scheduled Briefings strip on /overview.
// Derived strictly from current authorised records (revenue, work counts, user positions).
// Unknown figures always display "Not available", never ₦0 or 0%.
import { Link, Tag } from '@/components';
import { naira, NOT_AVAILABLE } from '@/features/finance/naira';
import type { useMe } from '@/shell/AppShell';
import { hasDestination } from '@/shell/destinations';

import type { Revenue } from './revenue';
import type { WorkCounts } from './types';

type Me = ReturnType<typeof useMe>;

function queueCount(counts: WorkCounts | null, key: WorkCounts['queues'][number]['key']): number | null {
  const row = counts?.queues.find((item) => item.key === key);
  if (!row) return null;
  return row.total ?? row.observed;
}

function numeric(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function unbilledGap(revenue: Revenue): string | null {
  const signed = numeric(revenue.totals.signed?.value);
  const invoiced = numeric(revenue.totals.invoiced?.value);
  if (signed === null || invoiced === null || signed <= invoiced) return null;
  return (signed - invoiced).toFixed(2);
}

function collectionRate(revenue: Revenue): string | null {
  const received = numeric(revenue.totals.received?.value);
  const invoiced = numeric(revenue.totals.invoiced?.value);
  if (received === null || invoiced === null || invoiced <= 0) return null;
  return `${Math.round((received / invoiced) * 100)}%`;
}

function briefingSummary(me: Me): { cadence: string; scope: string; hasMonthEnd: boolean } {
  const roles = new Set(me.positions.map((p) => p.role));
  const leadRoles = new Set(
    me.positions.filter((p) => p.mode === 'lead' || p.mode === 'administrator').map((p) => p.role),
  );
  const items: string[] = [];
  if (roles.has('ceo') || leadRoles.has('admin')) items.push('Executive Weekly Pulse');
  if (leadRoles.has('pmo-lead')) items.push('PMO Risk Digest');
  if (leadRoles.has('finance-lead')) items.push('Finance Close & Collections Pulse');
  const hasMonthEnd = leadRoles.has('finance-lead');
  if (items.length === 0) {
    return {
      cadence: 'Daily inbox',
      scope: 'Assigned tasks, review requests, and assistant replies appear in your alerts inbox.',
      hasMonthEnd: false,
    };
  }
  return {
    cadence: 'Mondays · 08:00 WAT',
    scope: items.join(' · '),
    hasMonthEnd,
  };
}

export function ExecutivePulse({
  me,
  revenue,
  counts,
}: {
  me: Me;
  revenue: Revenue | null;
  counts: WorkCounts | null;
}) {
  const stillOwed = revenue?.totals.still_owed?.value ?? null;
  const gap = revenue ? unbilledGap(revenue) : null;
  const rate = revenue ? collectionRate(revenue) : null;
  const briefing = briefingSummary(me);
  const hasTola = me.assistant_agents.includes('tola');
  const hasChidi = me.assistant_agents.includes('chidi');
  const hasFinanceReports = hasDestination(me, 'finance_reports');

  const decisions = queueCount(counts, 'decisions');
  const waiting = queueCount(counts, 'waiting');
  const active = queueCount(counts, 'active');
  const attention = decisions !== null && waiting !== null ? decisions + waiting : decisions ?? waiting;

  return (
    <section className="ov-pulse" aria-label="Executive pulse and scheduled briefings">
      <div className="ov-pulse__head">
        <div className="ov-pulse__titlewrap">
          <h2 className="overview__section">Executive pulse</h2>
          <Tag tone="neutral">Live · Authorised records</Tag>
        </div>
        <div className="ov-pulse__quick">
          {hasChidi && (
            <Link href="/assistant?agent=chidi" prefetch={false} className="ov-pulse__qlink">
              Ask Chidi about month-end
            </Link>
          )}
          {hasTola && (
            <Link href="/assistant?agent=tola" prefetch={false} className="ov-pulse__qlink">
              Ask Tola for the portfolio digest
            </Link>
          )}
          {hasFinanceReports && (
            <Link href="/finance/reports" prefetch={false} className="ov-pulse__qlink">
              Finance reports
            </Link>
          )}
        </div>
      </div>

      <div className="ov-pulse__grid">
        {revenue && (
          <article className="ov-pulse__card">
            <div className="ov-pulse__kicker">
              <span>Money on the table</span>
              <Tag tone={stillOwed && Number(stillOwed) > 0 ? 'waiting' : 'neutral'}>
                {revenue.coverage.connected}/{revenue.coverage.total} sources
              </Tag>
            </div>
            <p className="ov-pulse__value">
              {stillOwed !== null ? naira(stillOwed) : <span className="ov-na">{NOT_AVAILABLE}</span>}
            </p>
            <p className="ov-pulse__meta">
              Still owed across connected sources
              {gap !== null ? ` · ${naira(gap)} signed not yet invoiced` : ''}
            </p>
            <div className="ov-pulse__foot">
              <Link href={hasChidi ? '/assistant?agent=chidi' : '/finance/revenue'} prefetch={false}>
                {hasChidi ? 'Review collections with Chidi' : 'Open revenue breakdown'}
              </Link>
            </div>
          </article>
        )}

        {revenue && (
          <article className="ov-pulse__card">
            <div className="ov-pulse__kicker">
              <span>Collection rate</span>
              <Tag tone={rate !== null ? 'done' : 'neutral'}>Period</Tag>
            </div>
            <p className="ov-pulse__value">
              {rate !== null ? rate : <span className="ov-na">{NOT_AVAILABLE}</span>}
            </p>
            <p className="ov-pulse__meta">
              {revenue.totals.received?.value !== null && revenue.totals.invoiced?.value !== null
                ? `${naira(revenue.totals.received.value)} received of ${naira(revenue.totals.invoiced.value)} invoiced`
                : 'Needs both received and invoiced totals for this period'}
            </p>
            <div className="ov-pulse__foot">
              <Link href={hasFinanceReports ? '/finance/reports' : '/overview'} prefetch={false}>
                {hasFinanceReports ? 'Open Finance reports' : 'Check connected sources below'}
              </Link>
            </div>
          </article>
        )}

        <article className="ov-pulse__card">
          <div className="ov-pulse__kicker">
            <span>Delivery &amp; decisions</span>
            <Tag tone={attention && attention > 0 ? 'person' : 'done'}>
              {attention === null ? 'Pending' : attention > 0 ? 'Needs attention' : 'Clear'}
            </Tag>
          </div>
          <p className="ov-pulse__value">
            {attention !== null ? attention : <span className="ov-na">{NOT_AVAILABLE}</span>}
          </p>
          <p className="ov-pulse__meta">
            {decisions !== null || waiting !== null || active !== null
              ? `${decisions ?? 0} decision${decisions === 1 ? '' : 's'} · ${waiting ?? 0} waiting · ${active ?? 0} open work`
              : 'Live queue counts are loading'}
          </p>
          <div className="ov-pulse__foot">
            <Link href={hasTola ? '/assistant?agent=tola' : '/my-work'} prefetch={false}>
              {hasTola ? 'Run portfolio digest in Tola' : 'Open My work'}
            </Link>
          </div>
        </article>

        <article className="ov-pulse__card">
          <div className="ov-pulse__kicker">
            <span>Scheduled briefings</span>
            {briefing.hasMonthEnd && <Tag tone="agent">25th close nudge</Tag>}
          </div>
          <p className="ov-pulse__value ov-pulse__value--compact">{briefing.cadence}</p>
          <p className="ov-pulse__meta">{briefing.scope}</p>
          <div className="ov-pulse__foot">
            <Link href="/notifications" prefetch={false}>
              Open briefings &amp; delivery settings
            </Link>
          </div>
        </article>
      </div>
    </section>
  );
}
