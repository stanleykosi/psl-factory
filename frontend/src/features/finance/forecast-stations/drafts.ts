// What the person has typed and not saved yet, kept beside what was saved when they typed it. The page is read again after any save (their
// own of another station, a colleague's, a background refresh): what they typed stays, what they did not touch follows the record, and where
// both changed the same value theirs is kept and the page says so.
import { sameAmount, units, type AddedRow } from './model';

export type Saved = { label: string; amount: string | null; expected_on: string | null };
export type Edit = { amount?: string; expected_on?: string; why?: string; base: Saved };

/** Two amounts as typed or saved; '' and null are both "no amount". */
const sameTyped = (a: string | null, b: string | null) => (a ?? '') === (b ?? '') || (units(a) !== null && sameAmount(a, b));

export function laidOver(edit: Edit | undefined, now: { amount: string | null; expected_on: string | null; why: string | null }) {
  const amountMine = edit?.amount !== undefined && !sameTyped(edit.amount, edit.base.amount);
  const dateMine = edit?.expected_on !== undefined && edit.expected_on !== (edit.base.expected_on ?? '');
  const amount = amountMine ? edit!.amount! : (now.amount ?? '');
  const date = dateMine ? edit!.expected_on! : (now.expected_on ?? '');
  const theirs = {
    amount: amountMine && !sameTyped(now.amount, edit!.base.amount) && !sameTyped(now.amount, amount),
    date: dateMine && (now.expected_on ?? '') !== (edit!.base.expected_on ?? '') && (now.expected_on ?? '') !== date,
  };
  // Their reason belongs to their value: where theirs was set aside, a reason of one's own is asked for.
  const why = edit?.why ?? (theirs.amount || theirs.date ? '' : (now.why ?? ''));
  return { amount, date, why, theirs, typed: amountMine || dateMine || edit?.why !== undefined };
}

/** Takes out the entries a save has just sent; what was typed since stays. */
export function withoutSent<T>(now: Record<string, T>, sent: Record<string, T>): Record<string, T> {
  return Object.fromEntries(Object.entries(now).filter(([key, value]) => sent[key] !== value));
}

// --- the rows Finance adds: the whole list is saved, so a list typed against an older one is brought up to date before it is sent ----

export type AddedDraft = { base: AddedRow[]; rows: AddedRow[]; notes: Record<string, string> };

const ROW_FIELDS = ['direction', 'what', 'amount', 'expected_on', 'why'] as const;
const field = (row: AddedRow, name: (typeof ROW_FIELDS)[number]) =>
  name === 'amount' ? (row.unknown ? 'unknown' : String(units(row.amount) ?? row.amount)) : row[name];
const sameRow = (a: AddedRow, b: AddedRow) => ROW_FIELDS.every((name) => field(a, name) === field(b, name));

export function rebaseAdded(draft: AddedDraft, server: AddedRow[]): { rows: AddedRow[]; notes: Record<string, string> } {
  const base = new Map(draft.base.map((row) => [row.key, row]));
  const mine = new Map(draft.rows.filter((row) => row.key).map((row) => [row.key, row]));
  const notes = { ...draft.notes };
  const rows: AddedRow[] = [];
  for (const theirs of server) {
    const before = base.get(theirs.key);
    const typed = mine.get(theirs.key);
    if (!before) {
      rows.push(typed ?? theirs);
      continue;
    }
    if (!typed) {
      if (!sameRow(theirs, before)) notes[`removed:${theirs.key}`] = `Someone else changed ${theirs.what} while you were typing. You took it out, and it stays out when you save.`;
      continue;
    }
    let row = { ...theirs };
    let clash = false;
    for (const name of ROW_FIELDS) {
      if (field(typed, name) === field(before, name)) continue;
      row = name === 'amount' ? { ...row, amount: typed.amount, unknown: typed.unknown } : { ...row, [name]: typed[name] };
      if (field(theirs, name) !== field(before, name) && field(theirs, name) !== field(typed, name)) clash = true;
    }
    if (clash) {
      notes[row.id] = 'Someone else changed this row while you were typing. Yours is kept.';
      if (typed.why === before.why) row.why = '';
    }
    rows.push(row);
  }
  const saved = new Set(server.map((row) => row.key));
  for (const typed of draft.rows) {
    if (typed.key && !saved.has(typed.key)) {
      const before = base.get(typed.key);
      if (before && sameRow(typed, before)) continue;
      const id = `kept-${typed.key}`;
      notes[id] = 'Someone else removed this row. Yours is kept and is added again when you save.';
      rows.push({ ...typed, id, key: null });
    } else if (!typed.key && !server.some((row) => !base.has(row.key) && sameRow(row, typed))) {
      // (a new row that has since appeared as saved is not sent twice)
      rows.push(typed);
    }
  }
  return { rows, notes };
}
