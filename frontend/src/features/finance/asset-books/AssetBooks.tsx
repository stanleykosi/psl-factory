'use client';

// 24 Dec 2026 (design engineer): the fixed asset schedule comes from the books and the asset register is optional. Chidi lists the asset and
// depreciation accounts and suggests each one's type; the Finance Lead confirms the list once, checks the movement schedule (PSL's two pages,
// one column per type of asset) and reviews it. The server works out every figure and every check; this only draws them. A figure with no
// amount says why, never 0.
import { useCallback, useState, type ReactNode } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';

import { nonempty } from '@/api/validate';
import { Breadcrumb, Button, Callout, Disclosure, Loading, PageTitle, Select, StationTrack, Tag, useIsPhone, useToastWhen, type Station } from '@/components';
import { Receipt, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';
import { naira } from '@/features/finance/naira';
import { UUID } from '@/shell/staffHref';

import { errorText, useData } from '../reports/service';
import { approve, confirmAccounts, download, readPage, type Choice, type Page } from './service';
import './asset-books.css';

const NOT_PLACED = 'Not placed yet';
const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;
type Account = Page['accounts'][number];
type Picks = Record<string, Pick<Choice, 'asset' | 'part'>>;
type TableData = NonNullable<Page['schedule']>['tables'][number];
type Cell = TableData['columns'][number]['cells'][string];
const WHY: Record<Cell['state'], string> = { amount: '', unknown: 'Not in yet', none: 'No account', unsplit: 'Not split' };
const usable = (cell?: Cell) => !!cell && Object.hasOwn(WHY, cell.state) && (cell.state !== 'amount' || !!naira(cell.amount, ''));
const totalCell = (table: TableData) => table.columns.find(c => c.key === 'total')?.cells?.net_closing;
// A data row before its section heading would be silently dropped by Table.
function renderable(table: TableData) {
  return Array.isArray(table?.columns) && table.columns.every(c => nonempty(c?.key))
    && Array.isArray(table.lines) && table.lines[0]?.key === null
    && table.lines.every((line, index) => line?.key === null
      ? nonempty(line.heading) && nonempty(table.lines[index + 1]?.key)
      : nonempty(line?.key));
}
function complete(table: TableData) {
  return table.columns.filter(c => c.key === 'total').length === 1 && usable(totalCell(table))
    && table.lines.every(line => line.key === null || table.columns.every(c => usable(c.cells?.[line.key!])));
}
const amount = (cell?: Cell) => !cell || !usable(cell) ? <span className="ab-why">Not available</span> : cell.state !== 'amount' ? <span className="ab-why">{WHY[cell.state]}</span>
  : <><span className="ab-money">{naira(cell.amount)}</span>{cell.note && <small className="ab-note">{cell.note}</small>}</>;
const day = (value: string) => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(value));

export function AssetBooks() {
  const params = useSearchParams();
  const scope = params.get('case') ?? '';
  const period = params.get('period') ?? '';
  if (!UUID.test(scope) || !PERIOD.test(period))
    return <Callout kind="problem">This link is incomplete. <Link href="/finance/reports">Open monthly reports</Link></Callout>;
  return <Schedule key={scope + period} scope={scope} period={period} />;
}

function Schedule({ scope, period }: { scope: string; period: string }) {
  const load = useCallback(() => readPage(scope, period), [scope, period]);
  const { data, error, setData } = useData(load);
  const [recovery, setRecovery] = useState('');
  const [busy, setBusy] = useState('');
  const [problem, setProblem] = useState('');
  const [done, setDone] = useState('');
  const [editing, setEditing] = useState(false);
  const [picks, setPicks] = useState<Picks>({});
  function endEditing() {
    setEditing(false);
    setPicks({});
  }
  useToastWhen(done || null);
  const back = `/finance/reports?case=${scope}&period=${period}`;

  async function recover() {
    setBusy('reload');
    try {
      const latest = await load();
      setData(latest);
      if (latest.accounts_pin !== data?.accounts_pin) endEditing();
      setRecovery('');
    } catch (e) {
      setRecovery(errorText(e));
    } finally { setBusy(''); }
  }

  async function run(name: string, work: () => Promise<Page | void>, said: string) {
    setBusy(name); setProblem(''); setDone('');
    try {
      const next = await work();
      if (next) setData(next);
      setDone(said);
      return true;
    } catch (e) {
      setProblem(errorText(e));
      if (name !== 'download') await recover();
      return false;
    } finally { setBusy(''); }
  }

  if (recovery) return <Callout kind="problem">{problem} The latest schedule could not be loaded. {recovery}
    <Button kind="link" disabled={!!busy} onClick={() => void recover()}>Reload the schedule</Button>
    <Link href={back}>Back to monthly reports</Link></Callout>;
  if (!data) return error ? <Callout kind="problem">{error} <Link href={back}>Back to monthly reports</Link></Callout> : <Loading>Opening the schedule</Loading>;

  const waiting = data.accounts.filter(a => !a.confirmed).length;
  const reviewed = data.reviewed && !data.reviewed.changed;
  const station = waiting || editing ? 0 : reviewed ? 3 : data.hold ? 1 : 2;
  const stations: Station[] = [
    { name: 'Accounts and types', status: station === 0 ? 'person' : 'done', text: station === 0 ? 'Needs you' : 'Confirmed' },
    { name: 'Schedule', status: station === 1 ? 'stopped' : station > 1 ? 'done' : 'todo', text: station === 1 ? 'Held' : station > 1 ? 'Prepared by Chidi' : 'Not started' },
    { name: 'Finance Lead review', status: station === 2 ? 'person' : station > 2 ? 'done' : 'todo', text: station === 2 ? 'Needs you' : station > 2 ? 'Reviewed' : 'Not started' },
    { name: 'Reviewed', status: station === 3 ? 'verified' : 'todo', text: station === 3 ? `By ${data.reviewed!.by}` : 'Not yet' },
  ];
  const source = data.through ? `From the books, through ${day(data.through)}.` : '';

  return (
    <div className="ab">
      <header>
        <PageTitle above={<Breadcrumb items={[{ label: 'Monthly reports', href: back }]} current={`Fixed asset schedule · ${data.month}`} />} size={34} phoneSize={26}>Fixed asset schedule</PageTitle>
        <p>{data.company} · {data.month}. {source}</p>
      </header>
      {problem && <Callout kind="problem">{problem}</Callout>}
      <StationTrack stations={stations} />
      {data.reviewed?.changed && <Callout kind="warning">{data.reviewed.list_changed ? 'The account list' : 'The books'} changed after {data.reviewed.by} reviewed this schedule. Check it and approve it again.</Callout>}
      {station === 0 ? (
        // an approved month shows what was signed; changing it starts from today's list, which is what confirming saves
        <Accounts data={data.current_accounts?.length ? { ...data, accounts: data.current_accounts } : data} picks={picks} onChange={setPicks} busy={!!busy} onCancel={editing && !waiting ? endEditing : undefined}
          onConfirm={choices => void run('accounts', () => confirmAccounts(scope, period, data.accounts_pin!, choices), 'Account list confirmed.').then(ok => ok && endEditing())} />
      ) : (
        <Movement data={data} station={station} busy={busy}
          onApprove={() => void run('approve', () => approve(scope, period, data.pin!), 'Schedule approved.')}
          onDownload={() => void run('download', () => download(scope, period), 'Excel file downloaded.')}
          onEdit={data.accounts_pin ? () => setEditing(true) : undefined} />
      )}
      <p className="ab-small">An asset register is optional. <Link href={back} className="psl-link">Add one on the monthly page</Link> to check each asset as well.</p>
    </div>
  );
}

/** Station 1: every asset and depreciation account, with Chidi's suggestion where its name makes it clear. */
function Accounts({ data, picks, onChange, busy, onConfirm, onCancel }: {
  data: Page; picks: Picks; onChange: (next: Picks) => void; busy: boolean; onConfirm: (choices: Choice[]) => void; onCancel?: () => void;
}) {
  const current = (a: Account) => picks[a.id] ?? { asset: a.asset, part: a.part };
  const options = (a: Account) => {
    const expense = a.type !== 'Fixed Asset' && a.type !== 'Other Asset';
    const mapped = a.line === 'equipment' || a.line === 'intangibles';
    const outside = !!a.line && !mapped;
    const assets = [...data.choices.types, ...data.choices.whole.filter(o => expense || (current(a).part !== 'cost' && o.value !== 'both'))]
      .filter(o => !a.line || (mapped && (['software', 'brand', 'goodwill', 'intangible'].includes(o.value) === (a.line === 'intangibles'))));
    const parts = data.choices.parts.filter(o => o.value === 'outside' ? !mapped : !outside && (expense ? o.value === 'charge' : o.value !== 'charge'));
    return { assets, parts };
  };
  const placed = (a: Account) => {
    const pick = current(a);
    const { assets, parts } = options(a);
    return parts.some(o => o.value === pick.part) && (pick.part === 'outside' || assets.some(o => o.value === pick.asset));
  };
  const open = data.accounts.filter(a => !a.confirmed);
  const kept = data.accounts.filter(a => a.confirmed);
  const missing = data.accounts.filter(a => !placed(a)).length;
  const row = (a: Account) => {
    const pick = current(a);
    const { assets, parts } = options(a);
    const set = (next: Partial<typeof pick>) => onChange({ ...picks, [a.id]: { ...pick, ...next } });
    return (
      <li key={a.id} className="ab-account" aria-label={a.name}>
        <div className="ab-account__name">
          <strong>{a.name}</strong>
          <small>{[a.number, a.type].filter(Boolean).join(' · ')} · {a.balance === null ? 'Balance not in yet' : naira(a.balance)}{a.note ? ` · ${a.note}` : ''}</small>
          {!placed(a) && <Tag tone="person">{NOT_PLACED}</Tag>}
        </div>
        <Select label={`Type of asset for ${a.name}`} hideLabel placeholder="Choose the type of asset" options={assets} disabled={busy || pick.part === 'outside'}
          value={pick.part === 'outside' ? undefined : pick.asset ?? undefined} onChange={asset => set({ asset })} />
        <Select label={`What ${a.name} holds`} hideLabel placeholder="Choose what it holds" options={parts} disabled={busy}
          value={pick.part ?? undefined} onChange={part => set({ part, asset: part === 'outside' || (part === 'cost' && !data.choices.types.some(t => t.value === pick.asset)) ? null : pick.asset })} />
      </li>
    );
  };
  return (
    <StationLayout label="Accounts and types" title="Chidi listed the asset and depreciation accounts"
      badge={<Tag tone="person">YOUR TURN</Tag>}
      work={<>
        <p className="ab-hand">Check the type of each account. The ones Chidi could not place come first. The list is kept for next month. Accounts that were ₦0 at the start of the year and at the month end are left out.</p>
        {open.length > 0 && <ul className="ab-accounts" aria-label="Accounts to confirm">{open.map(row)}</ul>}
        {kept.length > 0 && (open.length > 0
          ? <Disclosure summary={`Already confirmed (${kept.length})`}><ul className="ab-accounts" aria-label="Confirmed accounts">{kept.map(row)}</ul></Disclosure>
          : <ul className="ab-accounts" aria-label="Confirmed accounts">{kept.map(row)}</ul>)}
      </>}
      receipt={<Receipt title="Account list"
        lines={[{ key: 'all', label: 'Accounts', value: data.accounts.length }, { key: 'ask', label: NOT_PLACED, value: missing }]}
        action={{ label: 'Confirm the account list', busy, busyLabel: 'Working…',
          reason: missing ? `Choose a place for ${missing} account${missing === 1 ? '' : 's'} first.` : !open.length && !Object.keys(picks).length ? 'Nothing has changed.' : null,
          onClick: () => onConfirm(data.accounts.map(a => ({ id: a.id, ...current(a) }))) }}
        back={onCancel && <Button kind="link" onClick={onCancel}>Back to the schedule</Button>}
        note="Nothing is changed in the books." />} />
  );
}

/** Stations 2 to 4: PSL's movement tables, the checks, and the review. */
function Movement({ data, station, busy, onApprove, onDownload, onEdit }: { data: Page; station: number; busy: string; onApprove: () => void; onDownload: () => void; onEdit?: () => void }) {
  const schedule = data.schedule;
  const checks = schedule?.checks ?? [];
  const tables = Array.isArray(schedule?.tables) ? schedule.tables.filter(renderable) : [];
  const lines: ReceiptLine[] = tables.map(t => {
    return { key: t.key, label: `${t.title}, net`, value: amount(totalCell(t)) };
  });
  lines.push({ key: 'checks', label: 'Checks that agree', value: `${checks.filter(c => c.state === 'agrees').length} of ${checks.length}` });
  const reviewed = station === 3;
  const incomplete = !tables.length || tables.length !== schedule?.tables?.length || !tables.every(complete) || !data.pin;
  return (
    <div className="ab-full"><StationLayout label="Schedule" title={reviewed ? 'The reviewed schedule' : 'Chidi prepared the schedule from the books'}
      badge={<Tag tone={reviewed ? 'done' : station === 2 ? 'person' : 'waiting'}>{reviewed ? 'DONE' : station === 2 ? 'YOUR TURN' : 'HELD'}</Tag>}
      work={<>
        {!schedule?.tables?.length && <p className="ab-hand">{data.hold ?? 'There is no fixed asset account to show.'}</p>}
        {!!schedule?.tables?.length && tables.length !== schedule.tables.length && <Callout kind="problem">The schedule is incomplete. Reload it to see all sections.</Callout>}
        {tables.map(t => <Table key={t.key} table={t} />)}
        {checks.length > 0 && <ul className="ab-checks" aria-label="Checks">{checks.map(c => (
          <li key={c.key}>
            <Tag tone={c.state === 'agrees' ? 'done' : c.blocks ? 'person' : 'waiting'}>{c.state === 'agrees' ? 'Agrees' : c.state === 'differs' ? 'Differs' : 'Not checked'}</Tag>
            <span><strong>{c.title}</strong><small>{c.text}</small></span>
          </li>
        ))}</ul>}
        {[...(schedule?.missing ?? []), ...(schedule?.notes ?? [])].map(note => <p key={note} className="ab-small">{note}</p>)}
      </>}
      receipt={<Receipt title={reviewed ? 'Reviewed' : 'Your review'} lines={schedule ? lines : []}
        action={reviewed ? undefined : { label: 'Approve the schedule', reason: data.hold ?? (incomplete ? 'The schedule is incomplete. Reload it before approving.' : null), busy: busy === 'approve', busyLabel: 'Working…', onClick: onApprove }}
        more={schedule?.tables?.length ? [{ label: 'Download as Excel', kind: 'secondary', reason: null, busy: busy === 'download', busyLabel: 'Working…', onClick: onDownload }] : undefined}
        note={reviewed ? <>Reviewed by {data.reviewed!.by}, {day(data.reviewed!.at)}, from the books through {day(data.reviewed!.through)}.</> : 'As Finance Lead you can approve what Chidi prepared. No reason is needed.'}
        back={onEdit && <Button kind="link" onClick={onEdit}>Change the account list</Button>} />} /></div>
  );
}

/** One of PSL's movement tables. On a phone one type of asset is shown at a time, so the page never scrolls sideways. */
function Table({ table }: { table: TableData }): ReactNode {
  const phone = useIsPhone();
  const [chosen, setChosen] = useState('total');
  const columns = phone ? table.columns.filter(c => c.key === chosen) : table.columns;
  // a section with no account at all is one line, not the same words in every row and column
  const sections: { heading: TableData['lines'][number]; lines: TableData['lines'] }[] = [];
  for (const line of table.lines) {
    if (line.key === null) sections.push({ heading: line, lines: [] });
    else sections[sections.length - 1]?.lines.push(line);
  }
  const span = columns.length + 1;
  return (
    <section className="ab-table" aria-label={table.title}>
      <h4>{table.title}</h4>
      {phone && table.columns.length > 1 && <Select label={`Show ${table.title.toLowerCase()} for`} placeholder="Choose a type" value={chosen} onChange={setChosen}
        options={table.columns.map(c => ({ value: c.key, label: c.label }))} />}
      {/* a table wider than its box scrolls inside it, and takes focus so a keyboard can scroll it */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="ab-scroll" tabIndex={0}>
        {/* a matrix with group rows, which the shared Table (one row per record) cannot draw */}
        {/* eslint-disable-next-line no-restricted-syntax */}
        <table className="ab-figures" aria-label={table.title}>
          <thead><tr><th scope="col">Line</th>{columns.map(c => <th key={c.key} scope="col" className="ab-num">{c.label}</th>)}</tr></thead>
          {sections.map(({ heading, lines }) => (
            <tbody key={heading.heading}>
              <tr className="ab-group"><th scope="colgroup" colSpan={span}><span>{heading.heading}</span></th></tr>
              {lines.every(line => columns.every(c => c.cells?.[line.key!]?.state === 'none'))
                ? <tr className="ab-empty"><td colSpan={span}><span className="ab-why">{table.empty}</span></td></tr>
                : lines.map(line => <tr key={line.key}><th scope="row">{line.label}</th>{columns.map(c => <td key={c.key} className="ab-num">{amount(c.cells?.[line.key!])}</td>)}</tr>)}
            </tbody>
          ))}
        </table>
      </div>
    </section>
  );
}
