'use client';

// The income schedule's own rows and totals (7 Dec 2026 Schedules boards, income stations 3 and 4): the total against QuickBooks first,
// then the income lines, drawn the same on the held, review and verified pages. Every figure is the read's own string; nothing is added or
// compared here, and an amount that is not there says so, never ₦0.
import { ColHead, RowText, FieldRow } from '@/features/stations/rows';

import { money } from '../naira';
import { Fact, Figures, Steps, when } from '../line-stations/common';
import type { Readback } from './model';

type St = Readback['st'];
type Row = St['schedules'][number];
type Line = NonNullable<Row['line']>;

export const NOT_KNOWN = 'Not known yet';

/** "₦18,000,000", with the schedule's own currency or unit when it is not in naira. */
export function incomeMoney(value: string | null | undefined, of: { currency: string | null; unit: string | null }): string {
  const text = money(value, of.currency ?? 'NGN', NOT_KNOWN);
  return text !== NOT_KNOWN && of.unit ? `${text} ${of.unit}` : text;
}

const dayWords = (day: string) => {
  const d = new Date(`${day}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? day : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
};
const journalWords = (line: Line) => (line.journal ? `Journal ${line.journal}${line.line ? `, line ${line.line}` : ''}` : null);

/** What a form or a list calls each row: its account, journal and amount, never its reference. */
export const rowNames = (st: St): Record<string, string> =>
  Object.fromEntries(st.schedules.flatMap((r) => (r.line ? [[r.key, [r.line.account, journalWords(r.line), incomeMoney(r.line.amount, r.line)].filter(Boolean).join(' · ')]] : [])));

/** The server's hold sentences name a row by its reference ("Row 0123… has no amount yet"). On the page it goes by its own name, or "This line"
 *  where it has none. In a long month the reference is the account and the month, so each row's own key is looked for, not only the long ones. */
export const namedHold = (text: string, names: Record<string, string>, own: string[] = []) => {
  const keys = [...Object.keys(names), ...own].map((key) => key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  return text.replace(new RegExp(`\\b([Rr])ow (${[...keys, '[0-9a-f]{32}'].join('|')})(?![\\w-])`, 'g'), (_, r: string, key: string) => names[key] ?? (r === 'R' ? 'This line' : 'this line'));
};
const rowNeeds = (r: Row) => [...new Set(r.needs.map((n) => namedHold(n, {}, [r.key])))].join(' ');

/** The side the total is compared with: QuickBooks, or the accounts when the mapping came from a file. */
export const comparedWith = (st: St) => (st.income && st.income.label === null ? 'the accounts' : 'QuickBooks');
const Compared = (st: St) => (comparedWith(st) === 'QuickBooks' ? 'QuickBooks' : 'The accounts');
export const differenceWords = (st: St) => {
  const i = st.income;
  return !i || i.result === 'unknown' ? NOT_KNOWN : i.result === 'same' ? 'None' : incomeMoney(i.difference, i);
};
const matchWords = (st: St) => {
  const result = st.income?.result;
  return result === 'same' ? `Matches ${comparedWith(st)}` : result === 'within' ? 'Within the allowed difference' : result === 'apart' ? `Does not match ${comparedWith(st)}` : NOT_KNOWN;
};

/** The receipt's own three figures under the count. */
export const totalLines = (st: St): [string, string][] => (st.income ? [['Total', incomeMoney(st.income.total, st.income)], [Compared(st), incomeMoney(st.income.quickbooks_total, st.income)]] : []);

function Value({ children }: { children: React.ReactNode }) {
  return <strong className="fls-value">{children}</strong>;
}

/** An amount stays on one line, on a phone too. */
const Amount = ({ children }: { children: string }) => <span className="fls-nowrap">{children}</span>;

function LineTable({ label, rows, total }: { label: string; rows: Row[]; total?: string }) {
  return (
    <Figures
      label={label}
      head={['Income line', 'Amount']}
      rows={rows.map((r) => {
        const line = r.line!;
        const under = [journalWords(line), line.day && dayWords(line.day), line.amount?.startsWith('-') ? 'Reduces income' : null].filter(Boolean).join(' · ');
        return [
          <>
            {line.account}
            {under && <small>{under}</small>}
            {r.needs.length > 0 && <small>{rowNeeds(r)}</small>}
          </>,
          <Amount key="amount">{incomeMoney(line.amount, line)}</Amount>,
        ];
      })}
      foot={total === undefined ? undefined : ['Total', <Amount key="total">{total}</Amount>]}
    />
  );
}

export function IncomeLines({ st }: { st: St }) {
  const income = st.income;
  const of = (group: Line['group']) => st.schedules.filter((r) => r.line?.group === group);
  const breakdown = of('breakdown');
  const added = of('added');
  const moved = of('moved');
  // a page served before the lines had parts keeps its sentences
  const other = st.schedules.filter((r) => !r.line);
  const count = income?.count ?? breakdown.length;
  return (
    <>
      {income && (
        <>
          <Fact lead={<><strong>Total income</strong><span><Amount>{incomeMoney(income.total, income)}</Amount>{st.header.period ? ` for ${st.header.period}` : ''}</span>{income.result === 'within' && <span>The income lines are {incomeMoney(income.difference, income)} apart from {comparedWith(st)}, within the difference Finance allows.</span>}</>}>
            <Value>{matchWords(st)}</Value>
          </Fact>
          <Fact lead={<><strong>{Compared(st)}</strong><span>{income.label === 'Income for the year so far' ? income.label : `Accounts mapped to ${income.line_label}`}</span></>}>
            <Value>{incomeMoney(income.quickbooks_total, income)}</Value>
          </Fact>
          <Fact lead={<strong>Difference</strong>}>
            <Value>{differenceWords(st)}</Value>
          </Fact>
        </>
      )}
      {breakdown.length > 0 && (
        <>
          <ColHead title={income?.by_account ? 'Income accounts' : 'Income lines'} note={income?.by_account ? `${count} · each is the month’s total` : `${count} · from ${st.drawn_from_books ? 'QuickBooks' : 'the schedule'}`} />
          <LineTable label={income?.by_account ? 'Income accounts' : 'Income lines'} rows={breakdown} total={income ? incomeMoney(income.total, income) : undefined} />
        </>
      )}
      {added.length > 0 && (
        <>
          <ColHead title="Added to the income" note={String(added.length)} />
          <LineTable label="Added to the income" rows={added} />
        </>
      )}
      {moved.length > 0 && (
        <>
          <ColHead title="Moved from another report line" note={String(moved.length)} />
          <LineTable label="Moved from another report line" rows={moved} />
        </>
      )}
      {income && added.length + moved.length > 0 && (
        <Fact lead={<strong>Total after these</strong>}>
          <Value>{incomeMoney(income.total_after, income)}</Value>
        </Fact>
      )}
      {other.length > 0 && (
        <>
          <ColHead title="Rows" note={`${other.length} · from the schedule`} />
          {other.map((row, i) => (
            <FieldRow key={row.key} label={`Income line ${i + 1}`} bare>
              <RowText label={`Income line ${i + 1}`}>
                <strong>{row.purpose}</strong>
                {row.needs.length > 0 && <span className="fls-aside"> · {rowNeeds(row)}</span>}
              </RowText>
            </FieldRow>
          ))}
        </>
      )}
    </>
  );
}

const approvedBy = (st: St) => `Approved by ${st.decision?.by}, ${st.decision ? when(st.decision.at) : ''}.`;
export const NO_LONGER_COUNTS = 'This approval no longer counts because the records or the reviewer’s access changed.';

/** Where the factory's check stands, in one sentence: null while it is checking and when it has checked the approval on screen. */
export function checkSentence(st: St): string | null {
  const state = st.check?.state ?? 'not_reviewed';
  const at = st.check?.at ?? null;
  if (state === 'not_reviewed') return 'Not checked yet. The factory checks the schedule after the review.';
  if (state === 'not_running') return 'The last check is not running. Choose Continue background work in the More menu.';
  if (state === 'changed') return at ? `Checked on ${when(at)}. The records behind it changed after that.` : NO_LONGER_COUNTS;
  if (state === 'withdrawn') return `${st.decision?.by} withdrew the approval on ${st.decision ? when(st.decision.at) : ''}. The earlier check no longer counts.`;
  return null;
}

/** The checking steps and the checked rows of the Verify station. */
export function IncomeCheck({ st }: { st: St }) {
  const sentence = checkSentence(st);
  if (sentence) return <Fact tone={st.check?.state === 'not_running' || st.check?.state === 'changed' ? 'held' : undefined} lead={<strong>{sentence}</strong>} />;
  const books = comparedWith(st);
  if (st.check?.state === 'checking') {
    return (
      <>
        <Steps
          label="The factory’s checks"
          steps={[
            { text: 'Schedule totals', detail: st.income?.result === 'within' ? 'Within the allowed difference' : `Equal to ${books}`, state: 'Working', says: 'In progress' },
            { text: 'Not posted', detail: `Nothing sent to ${books}`, state: 'Not yet' },
          ]}
        />
        <Fact lead={<strong>{approvedBy(st)} Nothing is needed from you now.</strong>} />
      </>
    );
  }
  const again = st.decision && st.check?.at && new Date(st.check.at) < new Date(st.decision.at);
  const rows: [string, string][] = [['Income lines', String(st.income?.count ?? st.schedules.length)], ...totalLines(st), [`Posted to ${books}`, 'No']];
  return (
    <>
      <Fact
        tone="done"
        mark="✓"
        lead={
          <strong>
            {again
              ? `Approved again by ${st.decision!.by}, ${when(st.decision!.at)}. The factory checked this same schedule on ${when(st.check!.at!)}.`
              : `${st.decision ? `${approvedBy(st)} ` : ''}Checked by the factory${st.check?.at ? `, ${when(st.check.at)}` : ''}.`}
          </strong>
        }
      />
      {rows.map(([label, value]) => (
        <Fact key={label} lead={<strong>{label}</strong>}>
          <Value>{value}</Value>
        </Fact>
      ))}
    </>
  );
}
