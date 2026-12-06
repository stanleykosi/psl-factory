// What the costing-rule screen works out from the server's read: each step's state and who it waits on, and the few
// conversions between what a person types (percent, days) and what the server holds. Nothing here decides a business rule.
import type { CostingRuleRead } from './api';

export type StepState = { tone: 'done' | 'waiting' | 'person'; label: string; waiting: string };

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

const personWord = (p: { name: string }) => p.name;

export function stepStates(read: CostingRuleRead): [StepState, StepState, StepState, StepState] {
  const { rule, examples, publication } = read;
  // 5 Dec 2026: a rate card without contingency is never confirmed; one confirmed before contingency stays confirmed.
  const card: StepState = !rule
    ? { tone: 'person', label: 'Needs entering', waiting: 'Waiting for someone who may enter the rate card.' }
    : !rule.has_contingency && rule.status !== 'confirmed'
      ? { tone: 'person', label: 'Needs contingency', waiting: 'Waiting for someone who may enter the rate card to add PSL’s contingency percentage.' }
      : { tone: 'done', label: 'Entered', waiting: '' };
  const checkOwner = rule ? personWord(rule.price_check_owner) : '';
  const check: StepState = !rule
    ? { tone: 'waiting', label: 'After step 1', waiting: 'Needs the rate card first.' }
    : examples
      ? { tone: 'done', label: 'Entered', waiting: '' }
      : { tone: 'person', label: 'Needs entering', waiting: `Waiting for ${checkOwner}, the price-check owner, to enter the examples.` };
  const ruleWord = rule?.status ?? 'waiting';
  const checkWord = examples?.status ?? 'waiting';
  const confirmed = ruleWord === 'confirmed' && checkWord === 'confirmed';
  const waits: string[] = [];
  if (!rule || !examples) waits.push('Needs steps 1 and 2 first.');
  else {
    if (ruleWord !== 'confirmed') waits.push(`${rule.owner.name} confirms the rule${ruleWord === 'waiting' ? '' : ` (it was ${ruleWord})`}.`);
    if (checkWord !== 'confirmed') waits.push(`${checkOwner} confirms the examples${checkWord === 'waiting' ? '' : ` (they were ${checkWord})`}.`);
  }
  const confirmations: StepState = confirmed
    ? { tone: 'done', label: 'Both confirmed', waiting: '' }
    : { tone: rule && examples ? 'person' : 'waiting', label: rule && examples ? 'Waiting' : 'After step 2', waiting: waits.join(' ') };
  const use: StepState =
    publication.state === 'current'
      ? { tone: 'done', label: 'In use', waiting: '' }
      : confirmed
        ? { tone: 'person', label: 'Ready', waiting: publication.state === 'older' ? 'The organisation still uses an earlier rate card.' : 'Ready to use for the organisation.' }
        : { tone: 'waiting', label: 'After step 3', waiting: 'Needs both confirmations first.' };
  return [card, check, confirmations, use];
}
