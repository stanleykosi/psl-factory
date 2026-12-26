// 14 Dec 2026 (FL2 Trial balance, Business units and Review unit totals boards): the ledger line's three later stations, pure. The work read
// lists the panel `ledger-stations` (GET /api/v1/work/{id}/ledger-stations). The server decides what each reader may see and do; whatever PSL
// has not set arrives as null and is drawn as "PSL to confirm". An unknown value is "Not recorded", never 0.
import type { paths } from '@/api/live-schema';
import { naira } from '@/features/finance/naira';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

export type Read = paths['/api/v1/work/{work_id}/ledger-stations']['get']['responses'][200]['content']['application/json'];
export type Trial = NonNullable<Read['trial']>;
export type Units = NonNullable<Read['units']>;

export const LATER = ['trial', 'units', 'unitreview'] as const;
export type Later = (typeof LATER)[number];
export const isLater = (key: string | null): key is Later => LATER.includes(key as Later);

export const IDS = {
  add: 'ledger-stations.add_trial_balance',
  keep: 'ledger-stations.keep_both',
  leaveOut: 'ledger-stations.leave_out',
  newExport: 'ledger-stations.new_export',
  accept: 'ledger-stations.accept',
  transactions: 'ledger-stations.add_transactions',
  send: 'ledger-stations.send_units',
  approve: 'ledger-stations.approve_units',
  sendBack: 'ledger-stations.return_units',
} as const;
const NO_TOKEN = 'This can’t be changed right now.';

export function laterCommands(r: Read, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/ledger-stations`;
  const tokens = { expected_revision: r.expected_revision, case_revision: r.case_revision };
  const held = ctx.revision === null ? { disabledReason: NO_TOKEN } : {};
  const base = { url, tokens, successStatuses: [201 as const], ...held };
  return [
    makeCommand({ ...base, id: IDS.add, label: 'Add the trial balance', action: 'add_trial_balance' }),
    makeCommand({ ...base, id: IDS.keep, label: 'Keep both rows', action: 'decide', fixed: { kind: 'keep_both' } }),
    makeCommand({ ...base, id: IDS.leaveOut, label: 'Leave out the repeated row', action: 'decide', fixed: { kind: 'leave_out' } }),
    makeCommand({ ...base, id: IDS.newExport, label: 'Ask for a new export', action: 'decide', fixed: { kind: 'new_export', row: null } }),
    makeCommand({ ...base, id: IDS.accept, label: 'Accept this extract', action: 'accept' }),
    makeCommand({ ...base, id: IDS.transactions, label: 'Add the transactions', action: 'add_transactions' }),
    makeCommand({ ...base, id: IDS.send, label: 'Send the proposals for review', action: 'send_units' }),
    makeCommand({ ...base, id: IDS.approve, label: 'Approve the unit totals', action: 'review_units', fixed: { verdict: 'approve', note: '' } }),
    makeCommand({ ...base, id: IDS.sendBack, label: 'Send the unit totals back', action: 'review_units', fixed: { verdict: 'return' } }),
  ];
}

/** Which station is on screen: the one the bar picked, else the first not yet done. */
export function laterStation(viewed: string | null, r: Read): Later {
  if (isLater(viewed)) return viewed;
  if (r.units?.sent && !r.units.review) return 'unitreview';
  return r.trial?.accepted ? 'units' : 'trial';
}

// --- amounts: exact, in whole kobo, so a total is never a rounding of floats ----------------------------------------------------

export const toKobo = (value: string | null | undefined): bigint | null => {
  if (typeof value !== 'string' || !/^-?\d+(\.\d{1,2})?$/.test(value)) return null;
  const [whole, frac = ''] = value.split('.');
  const kobo = BigInt(whole.replace('-', '')) * 100n + BigInt(frac.padEnd(2, '0'));
  return value.startsWith('-') ? -kobo : kobo;
};

/** "None" when two figures agree, the difference when they don't, "Not recorded" when the file gave no figure to compare. */
export function differenceWords(diff: string | null): string {
  const kobo = toKobo(diff);
  if (kobo === null) return 'Not recorded';
  return kobo === 0n ? 'None' : naira(diff, 'Not recorded');
}

export type Choices = { suppliers: Record<string, string>; rows: Record<string, string> };

/** What the unit totals say after the person's changes, from the read's own figures (the read is built with Chidi's suggestions applied). */
export function liveUnits(u: Units, c: Choices) {
  const placed: Record<string, bigint | null> = Object.fromEntries(Object.entries(u.placed).map(([k, v]) => [k, toKobo(v)]));
  const adjust = (unit: string, amount: bigint | null) => {
    const prior = Object.hasOwn(placed, unit) ? placed[unit] : 0n;
    placed[unit] = prior === null || amount === null ? null : prior + amount;
  };
  for (const g of u.groups) {
    const now = c.suppliers[g.supplier] ?? g.suggested;
    const amount = toKobo(g.amount);
    if (now === g.suggested && amount !== null) continue;
    adjust(g.suggested, amount === null ? null : -amount);
    adjust(now, amount);
  }
  let gap = toKobo(u.gap);
  for (const n of u.no_unit) {
    const now = c.rows[String(n.row)];
    const amount = toKobo(n.amount);
    if (amount === null) gap = null;
    if (now === undefined) continue;
    adjust(now, amount);
    if (gap !== null && amount !== null) gap -= amount;
  }
  const inUnits = toKobo(u.in_units) === null ? null : Object.values(placed).reduce<bigint | null>(
    (a, b) => a === null || b === null ? null : a + b, 0n);
  const open = u.no_unit.filter((n) => c.rows[String(n.row)] === undefined);
  return { placed, inUnits, gap, open, ledger: toKobo(u.ledger), shared: toKobo(u.shared), complete: open.length === 0 && gap === 0n && inUnits !== null };
}
export const kobo = (v: bigint | null): string | null => (v === null ? null : `${v < 0n ? '-' : ''}${(v < 0n ? -v : v) / 100n}.${((v < 0n ? -v : v) % 100n).toString().padStart(2, '0')}`);

/** Suggestions changed from Chidi's, as the server will record them. */
export function changedSuppliers(u: Units, c: Choices): { supplier: string; was: string; now: string }[] {
  return u.groups.filter((g) => c.suppliers[g.supplier] !== undefined && c.suppliers[g.supplier] !== g.suggested).map((g) => ({ supplier: g.supplier, was: g.suggested, now: c.suppliers[g.supplier] }));
}

export const BASIS_WHY = 'The file doesn’t say which basis it uses, and Chidi won’t guess.';

/** The first rows of a large list, with how many follow. */
export const firstOf = <T,>(rows: T[], shown: boolean, n = 5): T[] => (shown ? rows : rows.slice(0, n));
