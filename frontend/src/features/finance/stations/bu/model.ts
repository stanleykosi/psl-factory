// 14 Dec 2026 (FL7 Business-unit report boards): the BU line's station read and its writes. The server decides what each reader may see and
// do; whatever PSL has not set arrives as null and is drawn as "PSL to confirm". Unknown stays unknown, never 0.
import type { paths } from '@/api/live-schema';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

export type Read = paths['/api/v1/work/{work_id}/bu-stations']['get']['responses'][200]['content']['application/json'];

export const STATION_KEYS = ['revenue', 'costs', 'totals', 'ytd', 'chart', 'review', 'publish', 'scope'] as const;
export type StationKey = (typeof STATION_KEYS)[number];
export const isStation = (key: string | null): key is StationKey => STATION_KEYS.includes(key as StationKey);

export const IDS = { sources: 'bu-stations.sources', calculate: 'bu-stations.calculate', decide: 'bu-stations.decide', sendBack: 'bu-stations.sendback', ytd: 'bu-stations.ytd', chart: 'bu-stations.chart', scope: 'bu-stations.scope', review: 'bu-stations.review', publish: 'bu-stations.publish', receive: 'bu-stations.receive' } as const;
const NO_TOKEN = 'This can’t be changed right now.';

export function buCommands(r: Read, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/bu-stations`;
  const tokens = { expected_revision: r.expected_revision, case_revision: r.case_revision };
  const held = ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const base = { url, tokens, successStatuses: [200 as const], ...held };
  return [
    makeCommand({ ...base, id: IDS.sources, label: 'Save the revenue split', action: 'approve_sources' }),
    makeCommand({ ...base, id: IDS.calculate, label: 'Calculate the totals', action: 'calculate' }),
    makeCommand({ ...base, id: IDS.decide, label: 'Decide the totals', action: 'decide' }),
    makeCommand({ ...base, id: IDS.sendBack, label: 'Send back for review', action: 'send_back' }),
    makeCommand({ ...base, id: IDS.ytd, label: 'Save as a draft', action: 'save', fixed: { station: 'ytd' } }),
    makeCommand({ ...base, id: IDS.chart, label: 'Save the draft', action: 'save', fixed: { station: 'chart' } }),
    makeCommand({ ...base, id: IDS.scope, label: 'Send for decision', action: 'save', fixed: { station: 'scope' } }),
    makeCommand({ ...base, id: IDS.review, label: 'Review the report', action: 'review_report' }),
    makeCommand({ ...base, id: IDS.publish, label: 'Publish the business unit report', action: 'publish' }),
    makeCommand({ ...base, id: IDS.receive, label: 'Confirm I received it', action: 'receive' }),
  ];
}

/** Chidi's points for the chart, each tied to a figure and giving no cause the figures cannot prove. */
export function chidiPoints(units: Read['result'] extends infer R ? (R extends { units: infer U } ? U : never) : never, money: (v: string | null) => string | null): string[] {
  const known = units.filter((u) => u.amount !== null && Number.isFinite(Number(u.amount)));
  if (known.length === 0) return [];
  const largest = [...known].sort((a, b) => Number(b.amount) - Number(a.amount))[0];
  const out = [`${largest.unit} is the largest unit at ${money(largest.amount)}.`];
  const unknown = units.filter((u) => u.amount === null);
  if (unknown.length > 0) out.push(`${unknown.map((u) => u.unit).join(', ')} ${unknown.length === 1 ? 'has' : 'have'} no figure yet and ${unknown.length === 1 ? 'is' : 'are'} not drawn.`);
  return out;
}

/** What the chart draws: each unit's share of the largest, never from an unknown figure. */
export function barShares(units: { unit: string; amount: string | null }[]): { unit: string; amount: string; pct: number }[] {
  const known = units.filter((u): u is { unit: string; amount: string } => u.amount !== null && Number.isFinite(Number(u.amount)) && Number(u.amount) >= 0);
  const top = Math.max(0, ...known.map((u) => Number(u.amount)));
  return known.map((u) => ({ ...u, pct: top === 0 ? 0 : Math.round((Number(u.amount) / top) * 100) }));
}
