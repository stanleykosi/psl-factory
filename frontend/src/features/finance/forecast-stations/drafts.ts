// What the person has typed and not saved yet, kept beside what was saved when they typed it. The page is read again after any save (their
// own of another station, a colleague's, a background refresh): what they typed stays, what they did not touch follows the record, and where
// both changed the same value theirs is kept and the page says so. A value that reads as they typed it is their own save, not a colleague's.
import { sameAmount, units, type AddedRow } from './model';

export type Saved = { label: string; amount: string | null; expected_on: string | null; why: string | null };
export type Edit = { amount?: string; expected_on?: string; why?: string; base: Saved };

export type Theirs = { amount: 'mine' | 'reason' | null; date: 'mine' | 'reason' | null; why: boolean };

/** Two amounts as typed or saved; '' and null are both "no amount". */
const sameTyped = (a: string | null, b: string | null) => (a ?? '') === (b ?? '') || (units(a) !== null && sameAmount(a, b));

export function laidOver(edit: Edit | undefined, now: { amount: string | null; expected_on: string | null; why: string | null }) {
  const amountMine = edit?.amount !== undefined && !sameTyped(edit.amount, edit.base.amount);
  const dateMine = edit?.expected_on !== undefined && edit.expected_on !== (edit.base.expected_on ?? '');
  const whyMine = edit?.why !== undefined && edit.why !== (edit.base.why ?? '');
  const amount = amountMine ? edit!.amount! : (now.amount ?? '');
  const date = dateMine ? edit!.expected_on! : (now.expected_on ?? '');
  const mine = amountMine || dateMine || whyMine;
  const amountMoved = !!edit && mine && !sameTyped(now.amount, edit.base.amount);
  const dateMoved = !!edit && mine && (now.expected_on ?? '') !== (edit.base.expected_on ?? '');
  const words = (text: string | null | undefined) => (text ?? '').trim(); // (the server saves words trimmed)
  // 'mine': the value typed is kept over the one saved since. 'reason': the saved value shows, and only the reason typed for it is kept.
  const theirs: Theirs = {
    amount: amountMoved ? (amountMine ? (sameTyped(now.amount, amount) ? null : 'mine') : whyMine ? 'reason' : null) : null,
    date: dateMoved ? (dateMine ? ((now.expected_on ?? '') === date ? null : 'mine') : whyMine ? 'reason' : null) : null,
    why: !!edit && mine && words(now.why) !== words(edit.base.why) && (edit.why === undefined || words(now.why) !== words(edit.why)),
  };
  // Their reason belongs to their value: where theirs was set aside, a reason of one's own is asked for.
  const why = edit?.why ?? (theirs.amount || theirs.date || theirs.why ? '' : (now.why ?? ''));
  return { amount, date, why, theirs, typed: mine };
}

/** Takes out the entries a save has just sent; what was typed since stays. */
export function withoutSent<T>(now: Record<string, T>, sent: Record<string, T>): Record<string, T> {
  return Object.fromEntries(Object.entries(now).filter(([key, value]) => sent[key] !== value));
}

// --- the rows Finance adds: the whole list is saved, so a list typed against an older one is brought up to date before it is sent ----

export type AddedDraft = { base: AddedRow[]; rows: AddedRow[]; notes: Record<string, string>; /** The list as the last save sent it. */ sent?: AddedRow[] };

const ROW_FIELDS = ['direction', 'what', 'amount', 'expected_on', 'why'] as const;
const field = (row: AddedRow, name: (typeof ROW_FIELDS)[number]) =>
  name === 'amount' ? (row.unknown ? 'unknown' : String(units(row.amount) ?? row.amount)) : row[name].trim(); // (the server saves words trimmed)
const sameRow = (a: AddedRow, b: AddedRow) => ROW_FIELDS.every((name) => field(a, name) === field(b, name));

export function rebaseAdded(draft: AddedDraft, server: AddedRow[]): { rows: AddedRow[]; notes: Record<string, string> } {
  const base = new Map(draft.base.map((row) => [row.key, row]));
  // A new row that was sent and now reads as saved is that row from here on: what was typed over it since is an edit, not a second row.
  const keys = new Map<string, string | null>();
  for (const sent of draft.sent ?? []) {
    if (sent.key) continue;
    const saved = server.find((row) => !base.has(row.key) && sameRow(row, sent));
    if (!saved) continue;
    base.set(saved.key, { ...sent, key: saved.key });
    keys.set(sent.id, saved.key);
  }
  const typedRows = draft.rows.map((row) => (!row.key && keys.has(row.id) ? { ...row, key: keys.get(row.id)! } : row));
  const mine = new Map(typedRows.filter((row) => row.key).map((row) => [row.key, row]));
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
    const moved = (name: (typeof ROW_FIELDS)[number]) => field(theirs, name) !== field(before, name) && field(theirs, name) !== field(typed, name);
    const mineAt = ROW_FIELDS.filter((name) => field(typed, name) !== field(before, name));
    for (const name of mineAt) row = name === 'amount' ? { ...row, amount: typed.amount, unknown: typed.unknown } : { ...row, [name]: typed[name] };
    // Both changed one value; or theirs changed the reason under what was typed, or the figure that a typed reason explains.
    const clash = mineAt.some(moved) || (mineAt.length > 0 && moved('why')) || (mineAt.includes('why') && (moved('amount') || moved('expected_on')));
    if (clash) {
      notes[row.id] = 'Someone else changed this row while you were typing. Yours is kept.';
      if (!mineAt.includes('why')) row.why = '';
    }
    rows.push(row);
  }
  const saved = new Set(server.map((row) => row.key));
  for (const typed of typedRows) {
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
