'use client';

// 14 Dec 2026 (FL3 Management accounts boards 2, 4, 5, 6 and 7): the stations a person works after Line up: Adjustments, Notes, Balance
// sheet, Budget and Income breakdown. Each shows what Chidi (or the mapping) worked out, lets the person change what is theirs to change
// and records it with their name and the time. An unknown figure stays blank, never 0; a rule PSL has not set is named under "PSL to
// confirm" and nothing is guessed; nothing is posted to QuickBooks. Sums on the page only update it; the server keeps its own.
import { useRef, useState, type ReactNode } from 'react';

import { Callout, FileUpload, formatDayTime, TextArea } from '@/components';
import { AddLineRow, ChoiceGroup, ColHead, FieldRow, MoneyBox, RowInput, RowText } from '@/features/stations/rows';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import { Receipt, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { usePersonName } from '../who';
import { monthWord } from './AccountsHeader';
import { IDS } from './commands';
import { minus, naira, NOT_YET, sumOf, units, type AdjustmentRow, type BalanceLine, type IncomeMove, type IncomeRow, type Movement, type StationsRead } from './model';
import { action, AttachedFile, chidi, Held, NOT_POSTED, type Send } from './parts';

type Props = { s: StationsRead; commands: CommandDescriptor[]; send: Send; phone: boolean; references: ReactNode; problem: ReactNode };
const find = (commands: CommandDescriptor[], id: string) => commands.find((c) => c.id === id);
const saved = (rec: { by: string; at: string } | null) => (rec ? `Saved by ${rec.by}, ${formatDayTime(rec.at)}` : 'Not saved yet');

// ---- 2 Adjustments ----
type NewLine = { account: string; amount: string };
type NewAdjustment = { reference: string; kind: 'additive' | 'reclassification'; why: string; lines: NewLine[] };
const blankAdjustment = (): NewAdjustment => ({ reference: '', kind: 'additive', why: '', lines: [{ account: '', amount: '' }, { account: '', amount: '' }] });

export function Adjustments({ s, commands, send, phone, references, problem }: Props) {
  const name = usePersonName();
  const rec = s.records.adjustments;
  const [picked, setPicked] = useState<number[]>(() => (rec ? rec.data.adjustment_ids : s.adjustments.filter((a) => a.selected).map((a) => a.id)));
  const [added, setAdded] = useState<NewAdjustment[]>([]);
  const [moves, setMoves] = useState<Movement[]>(() => rec?.data.movements ?? []);
  const command = find(commands, IDS.adjustments);
  const used = s.adjustments.filter((a) => picked.includes(a.id));
  const nets = [...used.map((a) => a.net), ...added.map((a) => sumOf(a.lines.map((l) => l.amount)))];
  const unbalanced = used.filter((a) => !a.balances).length + added.filter((a) => sumOf(a.lines.map((l) => l.amount)) !== '0').length;
  const incomplete = added.some((a) => !a.reference.trim() || !a.why.trim() || a.lines.some((l) => !l.account.trim() || units(l.amount) === null));
  const lines: ReceiptLine[] = [
    { key: 'count', label: 'Adjustments', value: String(used.length + added.length), sub: 'Reporting adjustments only' },
    { key: 'after', label: 'Trial balance after', value: unbalanced === 0 ? 'Still balances' : `${unbalanced} do not balance`, sub: 'Each entry adds up to nothing' },
    { key: 'moves', label: 'Unexplained movement', value: String(moves.filter((m) => !m.reason.trim()).length), sub: 'No reason found yet, flagged' },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'Never from here' },
  ];
  void nets;
  const press = () => void send.run(command!, { adjustment_ids: picked, new: added.map((a) => ({ reference: a.reference.trim(), kind: a.kind, why: a.why.trim(), lines: a.lines.map((l) => ({ account: l.account.trim(), amount: l.amount.trim() })) })), movements: moves.map((m) => ({ label: m.label.trim(), change: m.change && m.change.trim() ? m.change.trim() : null, reason: m.reason.trim() })) });
  const setLine = (i: number, j: number, patch: Partial<NewLine>) => setAdded(added.map((a, k) => (k === i ? { ...a, lines: a.lines.map((l, m) => (m === j ? { ...l, ...patch } : l)) } : a)));
  return (
    <StationLayout
      id="station-accounting"
      label="Adjustments"
      title={chidi(phone ? <span><strong>Chidi’s adjustments.</strong> Change anything</span> : 'Chidi’s adjustments · change anything')}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            These are reporting adjustments only: nothing is posted to QuickBooks. Whether an adjustment is valid is Finance’s decision. Chidi adds up and explains. Check it, change anything, then save.
          </p>
          <ColHead title="The adjustments" note={`Reporting adjustments only · ${saved(rec)}`} />
          {s.adjustments.length === 0 && added.length === 0 && (
            <FieldRow label="None" bare>
              <RowText label="Adjustments">No reporting adjustment is on this source yet.</RowText>
            </FieldRow>
          )}
          {s.adjustments.map((a: AdjustmentRow) => (
            <FieldRow key={a.id} label={a.reference} removed={!picked.includes(a.id)} onRemove={() => setPicked(picked.filter((x) => x !== a.id))} onPutBack={() => setPicked([...picked, a.id])} why={a.note ? <p>{a.note}</p> : undefined}>
              <RowText label={a.reference}>
                {a.kind === 'reclassification' ? 'Reclassification' : 'Addition'} · {a.balances ? 'Balances' : `Does not balance (${naira(a.net)})`} · {a.lines.map((l) => `${l.account} ${naira(l.amount)}`).join(', ')}
              </RowText>
            </FieldRow>
          ))}
          {added.map((a, i) => (
            <div key={i} className="ac-block">
              <FieldRow label="New adjustment" changed="new" onRemove={() => setAdded(added.filter((_, k) => k !== i))} removeLabel="Remove this new adjustment">
                <span className="ac-pair">
                  <RowInput label="Adjustment name" value={a.reference} onChange={(v) => setAdded(added.map((x, k) => (k === i ? { ...x, reference: v } : x)))} maxLength={100} />
                  <ChoiceGroup label="Kind" choices={[{ value: 'additive', label: 'Addition' }, { value: 'reclassification', label: 'Reclassification' }]} value={a.kind} onChange={(v) => setAdded(added.map((x, k) => (k === i ? { ...x, kind: v as NewAdjustment['kind'] } : x)))} />
                </span>
              </FieldRow>
              <FieldRow label="What is behind it" bare>
                <RowInput label="What is behind it (the schedule or invoice)" value={a.why} onChange={(v) => setAdded(added.map((x, k) => (k === i ? { ...x, why: v } : x)))} maxLength={2000} />
              </FieldRow>
              {a.lines.map((l, j) => (
                <FieldRow key={j} label={`Line ${j + 1}`} bare>
                  <span className="ac-pair">
                    <RowInput label={`Account, line ${j + 1}`} value={l.account} onChange={(v) => setLine(i, j, { account: v })} maxLength={100} />
                    <RowInput label={`Amount, line ${j + 1} (a minus is a credit)`} value={l.amount} onChange={(v) => setLine(i, j, { amount: v })} inputMode="decimal" maxLength={32} />
                  </span>
                </FieldRow>
              ))}
              <AddLineRow group="this adjustment" onAdd={() => setAdded(added.map((x, k) => (k === i ? { ...x, lines: [...x.lines, { account: '', amount: '' }] } : x)))} />
            </div>
          ))}
          <AddLineRow group="the adjustments" onAdd={() => setAdded([...added, blankAdjustment()])} />
          <ColHead title="Against last month" note="Movements Chidi could and couldn’t explain" />
          {moves.map((m, i) => (
            <FieldRow key={i} label={m.label || 'Movement'} onRemove={() => setMoves(moves.filter((_, k) => k !== i))} why={<p>Whether a movement is explained is Finance’s decision. Without a reason it stays flagged on the accounts and doesn’t stop the calculation.</p>}>
              <span className="ac-pair">
                <RowInput label={`Movement ${i + 1}`} value={m.label} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, label: v } : x)))} />
                <RowInput label={`Change ${i + 1} in naira`} value={m.change ?? ''} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, change: v } : x)))} inputMode="decimal" maxLength={32} />
                <RowInput label={`Reason ${i + 1}`} value={m.reason} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, reason: v } : x)))} maxLength={2000} />
              </span>
            </FieldRow>
          ))}
          <AddLineRow group="the movements" onAdd={() => setMoves([...moves, { label: '', change: null, reason: '' }])} />
          <p className="st-foot">Whether an adjustment is valid, and how large a difference matters, is Finance’s decision. Chidi adds up and explains.</p>
        </>
      }
      receipt={
        <Receipt
          title="Adjustments · updates as you change"
          lines={lines}
          card={phone}
          action={action(send, command, 'Save the adjustments', press, incomplete ? 'Give every new adjustment a name, what is behind it, and an account and amount on each line.' : moves.some((m) => !m.label.trim()) ? 'Name each movement.' : null)}
          problem={problem}
          note={`Records ${name} and the time. Saved as reporting adjustments only. Nothing is posted to QuickBooks. The schedule or invoice behind each one is kept.`}
          reference={references}
        >
          <Held items={s.held.adjustments ?? []} />
        </Receipt>
      }
    />
  );
}

// ---- 4 Notes ----
export function Notes({ s, commands, send, phone, references, problem }: Props) {
  const name = usePersonName();
  const rec = s.records.notes;
  const [remark, setRemark] = useState(rec?.data.remark ?? '');
  const command = find(commands, IDS.notes);
  const known = sumOf(s.notes.map((n) => n.total));
  const dated = s.notes.some((n) => n.month !== undefined);
  const monthName = s.period ? monthWord(s.period) : 'The month';
  const lines: ReceiptLine[] = [
    { key: 'count', label: 'Notes', value: String(s.notes.length), sub: 'One per report line' },
    { key: 'sum', label: dated ? 'Total of the notes, year to date' : 'Total of the notes', value: naira(known), sub: known === null ? 'At least one account has no amount yet' : 'Every account used once' },
    { key: 'open', label: 'Accounts with no report line', value: String(s.unmatched.length), sub: 'Shown “not matched”, never 0' },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'Nothing is posted' },
  ];
  return (
    <StationLayout
      id="station-accounting"
      label="Notes"
      title={chidi(phone ? <span><strong>Chidi’s notes.</strong> Change anything</span> : 'Chidi’s notes · change anything')}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Chidi added up the notes from the approved mapping: one note for each report line, every account used once. How the notes are grouped (income, assets, liabilities) and how a debit balance shows are Finance’s decisions. Chidi does not flip any sign. Check it, then save the notes for review.
          </p>
          <ColHead title="The notes" note={`${s.notes.length} notes · ${saved(rec)}`} />
          {s.notes.length === 0 && (
            <FieldRow label="None" bare>
              <RowText label="Notes">The mapping has no report lines yet.</RowText>
            </FieldRow>
          )}
          {s.notes.map((n) => (
            <FieldRow key={n.name} label={n.name} why={<p>The total of the {n.accounts} {n.accounts === 1 ? 'account' : 'accounts'} the approved mapping puts in this report line. Chidi added them up and changed no sign.</p>}>
              <RowText label={n.name}>
                {n.month === undefined ? <span className="ac-amount">{naira(n.total)}</span> : (
                  <>
                    Year to date <span className="ac-amount">{n.total === null ? 'Not known' : naira(n.total)}</span> · {monthName}{' '}
                    <span className="ac-amount">{n.month === null ? 'Not known' : naira(n.month)}</span>
                  </>
                )} · {n.unknown > 0 ? `${n.unknown} of ${n.accounts} accounts have no amount yet` : `${n.accounts} ${n.accounts === 1 ? 'account' : 'accounts'}, every one used once`}
              </RowText>
            </FieldRow>
          ))}
          {s.unmatched.length > 0 && <ColHead title="Accounts with no report line" note="Not put anywhere" />}
          {s.unmatched.map((x) => (
            <FieldRow key={x.account} label={x.account}>
              <RowText label={x.account}>
                <span className="ac-amount">{naira(x.amount)}</span> · Not matched
              </RowText>
            </FieldRow>
          ))}
          <div className="ac-block">
            <TextArea label="A note for the reviewer (optional)" limit={2000} value={remark} onChange={(ev) => setRemark(ev.target.value)} />
          </div>
          <p className="st-foot">Rounding, millions and how a debit balance shows are Finance’s decisions. Chidi adds up and flags.</p>
        </>
      }
      receipt={
        <Receipt
          title="Notes · updates as you change"
          lines={lines}
          card={phone}
          action={action(send, command, 'Save the notes for review', () => void send.run(command!, { remark: remark.trim() }), s.notes.length === 0 ? 'There are no notes to save yet.' : null)}
          problem={problem}
          note={`Records ${name} and the time. The notes saved are the ones worked out from the approved mapping, not typed figures. Nothing is posted.`}
          reference={references}
        >
          <Held items={s.held.notes ?? []} />
        </Receipt>
      }
    />
  );
}

// ---- 5 Balance sheet ----
type Group = 'assets' | 'liabilities' | 'equity';
const GROUPS: { key: Group; title: string; note: string }[] = [
  { key: 'assets', title: 'Assets', note: 'From the reviewed notes and the asset schedule' },
  { key: 'liabilities', title: 'Liabilities', note: 'From the liability notes' },
  { key: 'equity', title: 'Equity', note: 'From the equity schedule' },
];

export function BalanceSheet({ s, commands, send, phone, references, problem }: Props) {
  const name = usePersonName();
  const rec = s.records.balance;
  const [rows, setRows] = useState<Record<Group, BalanceLine[]>>(() => ({ assets: rec?.data.assets ?? [], liabilities: rec?.data.liabilities ?? [], equity: rec?.data.equity ?? [] }));
  const command = find(commands, IDS.balance);
  const sums = { assets: sumOf(rows.assets.map((r) => r.amount)), liabilities: sumOf(rows.liabilities.map((r) => r.amount)), equity: sumOf(rows.equity.map((r) => r.amount)) };
  const other = sumOf([sums.liabilities, sums.equity]);
  const gap = minus(sums.assets, other);
  const set = (g: Group, i: number, patch: Partial<BalanceLine>) => setRows({ ...rows, [g]: rows[g].map((r, k) => (k === i ? { ...r, ...patch } : r)) });
  const lines: ReceiptLine[] = [
    { key: 'assets', label: 'Total assets', value: naira(sums.assets) },
    { key: 'liab', label: 'Liabilities', value: naira(sums.liabilities) },
    { key: 'eq', label: 'Equity', value: naira(sums.equity) },
    { key: 'other', label: 'Liabilities plus equity', value: naira(other) },
    { key: 'gap', label: 'Difference', value: gap === null ? NOT_YET : gap === '0' ? 'Balances' : naira(gap), sub: gap === null ? 'A line has no amount yet' : gap === '0' ? undefined : 'Not forced, not zero' },
    { key: 'changed', label: 'Figures changed', value: 'None', sub: 'By Chidi or by you, to make it balance' },
  ];
  const empty = rows.assets.length + rows.liabilities.length + rows.equity.length === 0 || [...rows.assets, ...rows.liabilities, ...rows.equity].some((r) => !r.label.trim());
  const press = () => void send.run(command!, { assets: rows.assets, liabilities: rows.liabilities, equity: rows.equity });
  return (
    <StationLayout
      id="station-accounting"
      label="Balance sheet"
      title={chidi(phone ? <span><strong>The balance sheet.</strong> {gap !== null && gap !== '0' ? 'Not balanced' : 'Change anything'}</span> : `The balance sheet · ${gap !== null && gap !== '0' ? 'not balanced' : 'change anything'}`)}
      work={
        <>
          {gap !== null && gap !== '0' && <Callout kind="warning">The balance sheet does not balance, and nothing has been forced. Assets differ from liabilities plus equity by {naira(gap.replace('-', ''))}. Equity is Finance’s to check.</Callout>}
          <p className="st-line" style={{ minHeight: 0 }}>
            Enter each line from the reviewed notes and its schedule. A line you do not know yet stays blank: it is never counted as 0. The difference is shown as it is. Nothing is adjusted to make it balance.
          </p>
          {GROUPS.map((g) => (
            <div key={g.key}>
              <ColHead title={g.title} note={`${g.note} · ${naira(sums[g.key])}`} />
              {rows[g.key].map((r, i) => (
                <FieldRow key={i} label={r.label || 'Line'} onRemove={() => setRows({ ...rows, [g.key]: rows[g.key].filter((_, k) => k !== i) })} why={<p>Where this figure comes from is Finance’s to say. Leave the amount blank if it is not known yet.</p>}>
                  <span className="ac-pair">
                    <RowInput label={`${g.title} line ${i + 1}`} value={r.label} onChange={(v) => set(g.key, i, { label: v })} />
                    <MoneyBox label={`${g.title} amount ${i + 1}`} value={r.amount ?? ''} onChange={(v) => set(g.key, i, { amount: v === '' ? null : v })} placeholder="Not known yet" />
                  </span>
                </FieldRow>
              ))}
              <AddLineRow group={g.title.toLowerCase()} onAdd={() => setRows({ ...rows, [g.key]: [...rows[g.key], { label: '', amount: null }] })} />
            </div>
          ))}
          <p className="st-foot">{saved(rec)}. The statement layout and how equity is treated are Finance’s decisions.</p>
        </>
      }
      receipt={
        <Receipt
          title="Balance sheet · updates as you change"
          lines={lines}
          card={phone}
          action={action(send, command, 'Save the draft and flag it', press, empty ? 'Add at least one line, and name every line.' : null)}
          problem={problem}
          note={`Records ${name} and the time. The draft keeps the difference showing. Nothing is posted.`}
          reference={references}
        >
          <Held items={s.held.balance ?? []} />
        </Receipt>
      }
    />
  );
}

// ---- 6 Budget ----
type BudgetSelection = { file: File; generation: number } & (
  | { status: 'reading' }
  | { status: 'ready'; text: string }
  | { status: 'error'; message: string }
);

export function useBudgetFile() {
  const generation = useRef(0);
  const [selection, setSelection] = useState<BudgetSelection | null>(null);
  function remove() {
    generation.current++;
    setSelection(null);
  }
  async function select(file: File) {
    const current = { file, generation: ++generation.current };
    setSelection({ ...current, status: 'reading' });
    try {
      const text = await file.text();
      if (generation.current !== current.generation) return;
      // JSON Schema maxLength counts Unicode code points, as Python does.
      if (!text.trim() || Array.from(text).length > 100_000) {
        setSelection({ ...current, status: 'error', message: 'Choose a non-empty CSV of at most 100,000 characters.' });
      } else setSelection({ ...current, status: 'ready', text });
    } catch {
      if (generation.current === current.generation) setSelection({ ...current, status: 'error', message: 'Could not read this CSV. Choose it again.' });
    }
  }
  function currentText() {
    return selection?.status === 'ready' && generation.current === selection.generation ? selection.text : null;
  }
  return { selection, select, remove, currentText };
}

export function Budget({ s, commands, send, phone, references, problem }: Props) {
  const name = usePersonName();
  const rec = s.records.budget;
  const [reference, setReference] = useState('');
  const [completeness, setCompleteness] = useState('complete');
  const { selection, select, remove, currentText } = useBudgetFile();
  const [approval, setApproval] = useState('');
  const command = find(commands, IDS.budget);
  const b = s.budget;
  const profit = (key: 'actual' | 'budget') => (b === null ? null : sumOf(b.rows.map((r) => r[key])));
  const lines: ReceiptLine[] = [
    { key: 'version', label: 'Budget version', value: b ? `${b.reference} · version ${b.version}` : reference.trim() || NOT_YET, sub: b ? 'Approval attached' : approval.trim() ? 'Approval attached' : 'No approval yet' },
    { key: 'rows', label: 'Lines compared', value: b ? String(b.rows.length) : NOT_YET, sub: s.period ? `Period ${s.period}` : undefined },
    { key: 'actual', label: 'Total, actual', value: naira(profit('actual')) },
    { key: 'budget', label: 'Total, budget', value: naira(profit('budget')) },
    { key: 'unit', label: 'Rows left out of unit views', value: b ? String(b.rows_without_unit) : NOT_YET, sub: 'Not counted as 0' },
  ];
  const held = !reference.trim() ? 'Name the budget version.' : selection?.status !== 'ready' ? 'Choose a budget file and wait for it to finish reading.' : !approval.trim() ? 'Add the approval: who approved this version, and where it came from.' : null;
  const press = () => {
    const text = currentText();
    if (!command || held || text === null) return;
    void send.run(command, { reference: reference.trim(), completeness, file_text: text, approval: approval.trim() });
  };
  return (
    <StationLayout
      id="station-accounting"
      label="Budget"
      title={chidi(phone ? <span><strong>Chidi’s budget import.</strong> Change anything</span> : 'Chidi’s budget import · change anything')}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Add the budget file and the approval behind it. Chidi checks the file’s rows and compares them with the notes by name, using the month’s own income and costs. A line with no matching note has no actual and is never shown as 0. Differences are in naira.
          </p>
          <ColHead title="The budget" note={rec ? saved(rec) : 'Read from the file'} />
          <FieldRow label="Budget file" why={<p>A CSV with the columns entity, period, scope, bu, metric, amount, currency and unit. The original file is kept as it came.</p>}>
            <FileUpload
              label="Budget file"
              hideLabel
              accept={['.csv']}
              state={!selection ? { status: 'empty' }
                : selection.status === 'reading' ? { status: 'uploading', name: selection.file.name }
                : selection.status === 'error' ? { status: 'error', name: selection.file.name, message: selection.message, remove: true }
                : { status: 'uploaded', name: selection.file.name, size: selection.file.size }}
              onFile={select}
              onCancel={remove}
              onRemove={remove}
              onRefused={remove}
            />
          </FieldRow>
          <FieldRow label="Version" why={<p>The name you give this budget version, for example Budget-2026-v3.</p>}>
            <RowInput label="Budget version" value={reference} onChange={setReference} maxLength={100} />
          </FieldRow>
          <FieldRow label="Completeness">
            <ChoiceGroup label="Is the file complete?" choices={[{ value: 'complete', label: 'Complete' }, { value: 'partial', label: 'Partial' }, { value: 'unknown', label: 'Not sure' }]} value={completeness} onChange={setCompleteness} />
          </FieldRow>
          <FieldRow label="Approval evidence" why={<p>The file has no approval in it, so the approval is asked for: who approved this version and where it came from, kept as it came.</p>}>
            <RowInput label="Approval evidence" value={approval} onChange={setApproval} maxLength={2000} />
          </FieldRow>
          <FieldRow label="Budget owner" note="PSL to confirm">
            <RowText label="Budget owner">Chidi doesn’t guess who confirms a budget version.</RowText>
          </FieldRow>
          {b && (
            <>
              <ColHead title={`${s.period ?? 'This month'} against ${b.reference}`} note="In naira" />
              {b.rows.length === 0 && (
                <FieldRow label="None" bare>
                  <RowText label="Compared lines">No budget line is for this month and the whole company.</RowText>
                </FieldRow>
              )}
              {b.rows.map((r) => (
                <FieldRow key={r.line} label={r.line} why={<p>The actual is the note of the same name from the approved mapping. Without a matching note there is no actual, and none is invented.</p>}>
                  <RowText label={r.line}>
                    Actual <span className="ac-amount">{naira(r.actual)}</span> · Budget <span className="ac-amount">{naira(r.budget)}</span> · Difference <span className="ac-amount">{naira(r.difference)}</span>
                  </RowText>
                </FieldRow>
              ))}
              {b.findings.length > 0 && <Callout kind="warning">{b.findings.length} budget {b.findings.length === 1 ? 'row has' : 'rows have'} a problem and {b.findings.length === 1 ? 'is' : 'are'} not counted: {b.findings[0]}</Callout>}
            </>
          )}
          <FieldRow label="Percentages" note="PSL to confirm">
            <RowText label="Percentages">How a percentage is worked out is not set. Differences show in naira.</RowText>
          </FieldRow>
          <p className="st-foot">Chidi compares and explains the differences. The budget owner confirms the version, and the reviewer reviews the statement.</p>
        </>
      }
      receipt={
        <Receipt title="Budget · updates as you change" lines={lines} card={phone} action={action(send, command, 'Import the budget', press, held)} problem={problem} note={`Records ${name} and the time. Keeps the original file and the version. Nothing is posted.`} reference={references}>
          <Held items={s.held.budget ?? []} />
        </Receipt>
      }
    />
  );
}

// ---- 7 Income breakdown ----
const NO_CLIENT = 'No client yet';
export function IncomeBreakdown({ s, commands, send, phone, references, problem }: Props) {
  const name = usePersonName();
  const rec = s.records.breakdown;
  const [rows, setRows] = useState<IncomeRow[]>(() => rec?.data.rows ?? []);
  const [moves, setMoves] = useState<IncomeMove[]>([]);
  const [tb, setTb] = useState(rec?.data.trial_balance_income ?? '');
  const command = find(commands, IDS.breakdown);
  const total = sumOf(rows.map((r) => r.amount));
  const open = rows.filter((r) => r.client === NO_CLIENT);
  const difference = minus(total, tb);
  const movedTotal = sumOf(moves.map((m) => m.amount));
  const lines: ReceiptLine[] = [
    { key: 'total', label: 'Total income', value: naira(total), sub: tb.trim() === '' ? 'Compare it with the trial balance below' : difference === null ? undefined : difference === '0' ? 'Agrees to the trial balance' : `Differs from the trial balance by ${naira(difference)}` },
    { key: 'clients', label: 'Clients', value: String(rows.filter((r) => r.client !== NO_CLIENT).length) },
    { key: 'open', label: 'Rows with no client', value: open.length === 0 ? 'None left' : naira(sumOf(open.map((r) => r.amount))), sub: 'Chidi never assigns a client by itself' },
    { key: 'move', label: 'Moved inside income', value: moves.length === 0 ? 'None' : naira(movedTotal), sub: 'Nothing added: the total does not change' },
  ];
  const bad = rows.length === 0 || rows.some((r) => !r.client.trim()) || moves.some((m) => !m.to.trim() || units(m.amount) === null || !m.why.trim());
  const press = () => void send.run(command!, { rows: rows.map((r) => ({ client: r.client.trim() === NO_CLIENT ? null : r.client.trim(), amount: r.amount && r.amount.trim() ? r.amount.trim() : null })), moves: moves.map((m) => ({ ...m, to: m.to.trim(), why: m.why.trim() })), trial_balance_income: tb.trim() === '' ? null : tb.trim() });
  return (
    <StationLayout
      id="station-accounting"
      label="Income breakdown"
      title={chidi(phone ? <span><strong>Chidi’s income breakdown.</strong> Change anything</span> : 'Chidi’s income breakdown · change anything')}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Enter the income by client from the income detail. A row with no client is called “{NO_CLIENT}”; Chidi never assigns a client by itself. Only you can say whose those rows are, and moving them does not add income.
          </p>
          <AttachedFile
            label="Income detail"
            why={<p>The workbook the income by client is read from. It is kept exactly as it came; attaching another replaces it, and the earlier file stays in the history.</p>}
            rec={s.files.income_detail}
            holds={(d) => `${d.rows.toLocaleString('en-GB')} ${d.rows === 1 ? 'row' : 'rows'}`}
            command={find(commands, IDS.incomeDetail)}
            send={send}
          />
          <ColHead title="Income by client" note={`${naira(total)} · ${saved(rec)}`} />
          {rows.map((r, i) => (
            <FieldRow key={i} label={r.client || 'Client'} onRemove={() => setRows(rows.filter((_, k) => k !== i))} why={<p>The income detail row group for this client. Leave the amount blank if it is not known yet; it is never counted as 0.</p>}>
              <span className="ac-pair">
                <RowInput label={`Client ${i + 1}`} value={r.client} onChange={(v) => setRows(rows.map((x, k) => (k === i ? { ...x, client: v } : x)))} />
                <MoneyBox label={`Income ${i + 1}`} value={r.amount ?? ''} onChange={(v) => setRows(rows.map((x, k) => (k === i ? { ...x, amount: v === '' ? null : v } : x)))} placeholder="Not known yet" />
              </span>
            </FieldRow>
          ))}
          <AddLineRow group="the clients" onAdd={() => setRows([...rows, { client: rows.some((r) => r.client === NO_CLIENT) ? '' : NO_CLIENT, amount: null }])} />
          <ColHead title="Manual item" note="Something only you can say" />
          {moves.map((m, i) => (
            <FieldRow key={i} label={`Move ${i + 1}`} onRemove={() => setMoves(moves.filter((_, k) => k !== i))} why={<p>The rows are already inside total income. Adding them as extra income would count them twice. Whether a manual item is a move or an addition is Finance’s call, and an addition needs its own approval, so it is not offered here.</p>}>
              <span className="ac-pair">
                <RowInput label={`Move to client ${i + 1}`} value={m.to} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, to: v } : x)))} />
                <MoneyBox label={`Move amount ${i + 1}`} value={m.amount} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, amount: v } : x)))} />
                <ChoiceGroup label={`Kind of change ${i + 1}`} choices={[{ value: 'moved', label: 'Moved inside income' }, { value: 'reclassified', label: 'Reclassified' }]} value={m.kind} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, kind: v } : x)))} />
                <RowInput label={`Why ${i + 1}`} value={m.why} onChange={(v) => setMoves(moves.map((x, k) => (k === i ? { ...x, why: v } : x)))} maxLength={2000} />
              </span>
            </FieldRow>
          ))}
          <AddLineRow group="the manual items" onAdd={() => setMoves([...moves, { to: '', amount: '', kind: 'moved', why: '' }])} />
          <FieldRow label="Income in the trial balance" why={<p>Type the income the trial balance shows so the page can say whether the breakdown agrees. Which report line is income is Finance’s to confirm, so it is not picked for you.</p>}>
            <MoneyBox label="Income in the trial balance" value={tb} onChange={setTb} placeholder="Not entered" />
          </FieldRow>
          <p className="st-foot">Chidi groups and checks. Whether a manual item is a move or an addition is Finance’s decision.</p>
        </>
      }
      receipt={
        <Receipt title="Income · updates as you change" lines={lines} card={phone} action={action(send, command, 'Save the breakdown', press, bad ? 'Add at least one client, name every row, and give each move a client, an amount and a reason.' : null)} problem={problem} note={`Records ${name} and the time. The reviewer reviews it next. No extra income is added.`} reference={references}>
          <Held items={s.held.breakdown ?? []} />
        </Receipt>
      }
    />
  );
}
