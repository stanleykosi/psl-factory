// 14 Dec 2026 (FL6 Payroll costs boards): the payroll line's station read and the writes that go with it. Nothing here decides who may act;
// the server answers that for this reader, and refuses any press that is not theirs. Unknown stays unknown (null), never 0.
import type { paths } from '@/api/live-schema';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

export type Read = paths['/api/v1/work/{work_id}/payroll-stations']['get']['responses'][200]['content']['application/json'];
export type Held = NonNullable<Read['combined']>['held_rows'][number];

export const STATION_KEYS = ['combine', 'match', 'match_review', 'totals_review', 'publish', 'bu_costs', 'other_costs'] as const;
export type StationKey = (typeof STATION_KEYS)[number];
export const isStation = (key: string | null): key is StationKey => STATION_KEYS.includes(key as StationKey);

export const IDS = { combine: 'payroll-stations.combine', match: 'payroll-stations.match', decide: 'payroll-stations.decide', publish: 'payroll-stations.publish', buCosts: 'payroll-stations.bu', otherCosts: 'payroll-stations.other', receive: 'payroll-stations.receive', remind: 'payroll-stations.remind' } as const;
const NO_TOKEN = 'This can’t be changed right now.';

export function payrollCommands(r: Read, ctx: Pick<LineContext, 'workId' | 'caseId' | 'revision'>): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/payroll-stations`;
  const tokens = { expected_revision: r.expected_revision, case_revision: r.case_revision };
  const held = ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const base = { url, tokens, successStatuses: [200 as const], ...held };
  return [
    makeCommand({ ...base, id: IDS.combine, label: 'Combine the files', action: 'hand_on', fixed: { station: 'combine' } }),
    makeCommand({ ...base, id: IDS.match, label: 'Send the match for review', action: 'hand_on', fixed: { station: 'match' } }),
    makeCommand({ ...base, id: IDS.remind, label: 'Let the reviewer know it is waiting', action: 'remind' }),
    makeCommand({ ...base, id: IDS.decide, label: 'Decide', action: 'decide' }),
    makeCommand({ ...base, id: IDS.publish, label: 'Publish the totals', action: 'publish' }),
    makeCommand({ ...base, id: IDS.buCosts, label: 'Add to the BU report draft', action: 'save', fixed: { station: 'bu_costs' } }),
    makeCommand({ ...base, id: IDS.otherCosts, label: 'Save as a draft', action: 'save', fixed: { station: 'other_costs' } }),
    // a recipient confirms the published totals through the report's own receipt route
    makeCommand({ id: IDS.receive, label: 'Confirm I received it', url: `/api/v1/projects/${ctx.caseId}/payroll/reports/${r.publish?.publication_id ?? 0}`, tokens: { revision: r.case_revision }, action: null, successStatuses: [200 as const], ...(r.publish?.publication_id ? held : { disabledReason: 'There is nothing to confirm yet.' }) }),
  ];
}

/** The station of the page that is the reader's to act on, or null; used for the summary words only. */
export const decisionWords: Record<string, { approve: string; ret: string; title: string }> = {
  input: { approve: 'Approve the files', ret: 'Return the files', title: 'Your decision is needed on the files.' },
  combine: { approve: 'Approve the combined sheet', ret: 'Return the combined sheet', title: 'Your decision is needed on the combined sheet.' },
  match: { approve: 'Approve the match', ret: 'Return to the preparer', title: 'Your decision is needed on the match.' },
  aggregate: { approve: 'Approve the totals', ret: 'Return to the preparer', title: 'Your decision is needed on the totals.' },
};

/** Headcount shares of a pool, in kobo, rounded down; the leftover is not given to anyone (the rounding rule is PSL to confirm). */
export function headcountShares(pool: string, staff: { unit: string; staff: number }[]): { shares: { unit: string; staff: number; kobo: bigint }[]; leftover: bigint } | null {
  const clean = pool.replace(/,/g, '').trim();
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
  const [whole, frac = ''] = clean.split('.');
  const kobo = BigInt(whole) * 100n + BigInt(frac.padEnd(2, '0'));
  const total = staff.reduce((n, s) => n + s.staff, 0);
  if (total === 0) return null;
  const shares = staff.map((s) => ({ ...s, kobo: (kobo * BigInt(s.staff)) / BigInt(total) }));
  return { shares, leftover: kobo - shares.reduce((n, s) => n + s.kobo, 0n) };
}

export function koboText(kobo: bigint): string {
  const whole = kobo / 100n;
  const cents = (kobo % 100n).toString().padStart(2, '0');
  return `₦${whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${cents === '00' ? '' : `.${cents}`}`;
}
