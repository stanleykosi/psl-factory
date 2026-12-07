// What the costing-rule page works out from the server's read: the words for where the rule stands, the draft a person is
// typing and the card it turns into, and the few conversions between what a person types (percent, "100,000") and what the
// server holds. Every amount shown is the server's; nothing here calculates a cost or decides a business rule.
import { groupDigits, type TagTone } from '@/components';

import type { Card, CostingRuleRead } from './api';

/** A margin held as a fraction ("0.2") shown as a percentage ("20"). Exact: the decimal point moves, nothing is rounded. */
export function fractionToPercent(fraction: string): string {
  const [whole, frac = ''] = fraction.split('.');
  const padded = frac.padEnd(2, '0');
  const left = `${whole}${padded.slice(0, 2)}`.replace(/^0+(?=\d)/, '');
  const rest = padded.slice(2).replace(/0+$/, '');
  return rest ? `${left}.${rest}` : left;
}

/** A percentage typed ("20", "17.5") as the fraction the server holds ("0.2", "0.175"); null when it is not a percentage. */
export function percentToFraction(percent: string): string | null {
  const text = percent.trim().replace(/%$/, '');
  if (!/^\d{1,2}(\.\d+)?$/.test(text)) return null;
  const [whole, frac = ''] = text.split('.');
  const digits = `${whole.padStart(2, '0')}${frac}`;
  const fraction = `0.${digits}`.replace(/0+$/, '');
  return fraction === '0.' ? '0' : fraction;
}

/** A short key for a role name, unique among the keys already taken ("QA Tester" -> "qa_tester"). */
export function roleKey(name: string, taken: string[]): string {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40) || 'role';
  let key = base;
  for (let n = 2; taken.includes(key); n += 1) key = `${base}_${n}`;
  return key;
}

/** "1000000.00" → "₦1,000,000" as the board writes whole naira; kobo stay when there are any ("₦47,619.19"). Strings only. */
export function naira(value: string | null | undefined): string {
  if (value === null || value === undefined || !/^\d+(\.\d+)?$/.test(value)) return 'Unknown';
  const [whole, frac = ''] = value.split('.');
  const kobo = frac.replace(/0+$/, '');
  return `₦${groupDigits(kobo ? `${whole}.${frac.padEnd(2, '0')}` : whole)}`;
}

/** A rate as typed, grouped for reading ("100000" → "100,000"); anything else stays as typed. */
export function groupRate(raw: string): string {
  const text = raw.replace(/,/g, '').trim();
  return /^\d+(\.\d+)?$/.test(text) ? groupDigits(text) : raw;
}

export type DraftRole = { key: string; name: string; rate: string; fresh: boolean };
export type Draft = { roles: DraftRole[]; standard: string; baseline: string; floor: string; contingency: string };

export function draftFrom(card: Card | null, defaultContingency: string): Draft {
  return {
    roles: (card?.roles ?? []).map((r) => ({ key: r.key, name: r.name, rate: groupRate(r.daily_rate), fresh: false })),
    standard: card ? fractionToPercent(card.margins.standard) : '',
    baseline: card ? fractionToPercent(card.margins.baseline) : '',
    floor: card ? fractionToPercent(card.margins.floor) : '',
    contingency: fractionToPercent(card?.contingency?.rate ?? defaultContingency),
  };
}

const MARGIN_WORDS = { standard: 'Standard margin', baseline: 'Baseline margin', floor: 'Floor margin', contingency: 'Contingency' } as const;

/**
 * The card a draft sends, or why it is not sent yet. A new role waits until it has a name and a rate; a rate a person cleared
 * or set to zero is sent, so the server says why it is refused (an unknown rate is never zero). Percentages must read as one.
 */
export function cardFrom(draft: Draft, saved: Card | null, defaultBase: string): { card: Card } | { wait: string } {
  if (draft.roles.some((r) => r.fresh && (r.name.trim() === '' || r.rate.trim() === ''))) return { wait: 'Enter the new role’s name and daily rate to save it.' };
  const margins: Record<string, string> = {};
  for (const key of ['standard', 'baseline', 'floor', 'contingency'] as const) {
    const fraction = percentToFraction(draft[key]);
    if (fraction === null) return { wait: `Enter the ${MARGIN_WORDS[key].toLowerCase()} as a percentage, such as 10.` };
    margins[key] = fraction;
  }
  const taken = draft.roles.filter((r) => !r.fresh).map((r) => r.key);
  const roles = draft.roles.map((r) => {
    const key = r.fresh ? roleKey(r.name, taken) : r.key;
    if (r.fresh) taken.push(key);
    return { key, name: r.name.trim(), daily_rate: r.rate.replace(/,/g, '').trim() };
  });
  return {
    card: {
      roles,
      margins: { standard: margins.standard, baseline: margins.baseline, floor: margins.floor },
      currency: saved?.currency ?? 'NGN',
      contingency: { rate: margins.contingency, base: saved?.contingency?.base ?? (defaultBase as NonNullable<Card['contingency']>['base']) },
    },
  };
}

/** Whether two cards hold the same values (a rate "100,000.00" and "100000" are the same). */
export function sameCard(a: Card | null, b: Card | null): boolean {
  if (!a || !b) return a === b;
  const num = (v: string) => v.replace(/,/g, '').trim().replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  return (
    a.currency === b.currency &&
    a.roles.length === b.roles.length &&
    a.roles.every((r, i) => r.key === b.roles[i].key && r.name === b.roles[i].name && num(r.daily_rate) === num(b.roles[i].daily_rate)) &&
    (['standard', 'baseline', 'floor'] as const).every((k) => num(a.margins[k]) === num(b.margins[k])) &&
    num(a.contingency?.rate ?? '') === num(b.contingency?.rate ?? '') &&
    (a.contingency?.base ?? '') === (b.contingency?.base ?? '')
  );
}

export type RuleStatus = { tag: string; tone: TagTone; panel: string; panelTone: TagTone; sentence: string; phone: string };

/** Where the rule stands, in the board's words: the header tag, the panel tag and the sentence under the title. */
export function ruleStatus(read: CostingRuleRead): RuleStatus {
  const { rule, in_use: inUse, confirmations } = read;
  if (!rule) return { tag: 'NOT SET UP', tone: 'person', panel: 'NOT SET UP', panelTone: 'waiting', sentence: 'No rule yet: enter the daily rates.', phone: 'not set up yet' };
  if (rule.state === 'in_use') return { tag: 'IN USE', tone: 'done', panel: 'IN USE', panelTone: 'done', sentence: 'In use for PSL.', phone: 'in use' };
  const waiting = confirmations.find((c) => c.status !== 'confirmed');
  const keeps = inUse ? ` Version ${inUse.version} stays in use until then.` : '';
  const who = waiting ? (waiting.key === 'pmo_lead' ? 'the PMO Lead' : 'Finance') : null;
  return {
    tag: who ? `WAITING FOR ${who.replace(/^the /, '').toUpperCase()}` : 'READY TO USE',
    tone: 'person',
    panel: 'DRAFT · NOT IN USE YET',
    panelTone: 'waiting',
    sentence: `Draft: not in use yet, ${who ? `waiting for ${who}` : 'confirmed and ready to use'}.${keeps}`,
    phone: 'draft, not in use yet',
  };
}
