'use client';

// 14 Dec 2026 (FL2 Trial balance, Business units and Review unit totals boards): the ledger line's three later stations. Chidi has already
// read the file when a station opens; the person checks it and presses the one button with "Records <name> and the time" under it. The
// trial balance is accepted as a source (never posted); transactions are placed in business units; the BU reviewer reviews the totals.
// Whatever PSL has not set (the accounting basis, who may accept a difference, the unit list, the shared-cost shares, whether totals can be
// approved with transactions still without a unit) says "PSL to confirm" and holds only the step that needs it. Unknown is never 0.
import { Fragment, useRef, useState, type ReactNode } from 'react';

import { Button, Callout, FileUpload, type FileState, formatDayTime, MonthField, Tag, useIsPhone } from '@/components';
import { naira } from '@/features/finance/naira';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { line, Plain, Problem, press, ReasonBox, useReason, useStationSend, who } from '../stations/FinanceStation';
import { usePersonName } from '../who';
import { BASIS_WHY, changedSuppliers, differenceWords, firstOf, IDS, kobo, laterStation, liveUnits, type Choices, type Read, type Trial, type Units } from './laterModel';

import '@/features/stations/stations.css';
import './ledger-stations.css';

const PSL = 'PSL to confirm';
const NOT_RECORDED = 'Not recorded';
const when = (at: string | null | undefined) => (at ? formatDayTime(at) : NOT_RECORDED);
const KOBO = (v: bigint | null) => naira(kobo(v), NOT_RECORDED);

type Added = { name: string; size: number; body: { csv: string } | { xlsx: string } };

const CSV_LIMIT = 100_000;
const XLSX_LIMIT = 300_000;

/** The trial balance or transactions the person adds, read in the browser: a CSV as its text, an Excel (.xlsx) file as base64 for the server to read. */
export function useCsv() {
  const generation = useRef(0);
  const [selection, setSelection] = useState<{ ticket: number; state: FileState; file?: Added }>();
  function clear() {
    generation.current++;
    setSelection(undefined);
  }
  async function take(f: File) {
    const ticket = ++generation.current;
    const { name, size } = f;
    const fail = (message: string) => {
      if (generation.current === ticket) setSelection({ ticket, state: { status: 'error', name, message, remove: true } });
    };
    setSelection({ ticket, state: { status: 'uploading', name } });
    const excel = name.toLowerCase().endsWith('.xlsx');
    if (size > (excel ? XLSX_LIMIT : CSV_LIMIT)) return fail('Choose a CSV up to 100 KB or Excel file up to 300 KB.');
    try {
      const body = excel
        ? { xlsx: btoa(Array.from(new Uint8Array(await f.arrayBuffer()), b => String.fromCharCode(b)).join('')) }
        : { csv: await f.text() };
      if (generation.current !== ticket) return;
      if (!(body.csv ?? body.xlsx)?.trim()) return fail('Choose a non-empty file.');
      setSelection({ ticket, state: { status: 'uploaded', name, size }, file: { name, size, body } });
    } catch {
      fail('The file could not be read.');
    }
  }
  const file = selection?.file;
  function fields() {
    return file && selection?.ticket === generation.current ? { filename: file.name, ...file.body } : null;
  }
  return { file, state: selection?.state, take, clear, fields };
}

const upload = (label: string, csv: ReturnType<typeof useCsv>) => (
  <div className="lg-block">
    <FileUpload
      label={label}
      accept={['.xlsx', '.csv']}
      maxBytes={XLSX_LIMIT}
      state={csv.state}
      onRefused={csv.clear}
      onCancel={csv.clear}
      onFile={csv.take}
      onRemove={csv.clear}
    />
  </div>
);

const KIND = { csv: 'CSV', xlsx: 'Excel', quickbooks: 'QuickBooks' } as const;
const KEPT = { csv: 'kept unchanged', xlsx: 'first sheet kept as Chidi read it', quickbooks: 'read from QuickBooks by Chidi' } as const;

export function LaterStations(props: LineActionsProps<Read>) {
  const { readback: r, ctx, commands, reload, onAccessLost } = props;
  const viewed = useViewedStation();
  const key = laterStation(viewed, r);
  const phone = useIsPhone();
  const name = usePersonName();
  const { send, problem } = useStationSend(ctx, reload, onAccessLost);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const reference = useReference([
    ...(r.trial ? [{ key: 'file', label: 'Original file', body: <Plain>{r.trial.file.name} · {KIND[r.trial.file.format]} · {r.trial.file.rows} rows · fingerprint {r.trial.file.fingerprint.slice(0, 12)} · {KEPT[r.trial.file.format]}.</Plain> }] : []),
    ...(r.trial && r.trial.left_out.length > 0 ? [{ key: 'left', label: 'Rows left out', body: <ul className="sl-receipt__lines">{r.trial.left_out.map((l) => <li key={l.row}>Row {l.row} · {l.why}</li>)}</ul> }] : []),
    ...(r.units?.unit_list ? [{ key: 'units', label: 'Unit list', body: <Plain>{r.units.unit_list.join(' · ')}</Plain> }] : []),
  ]);
  const layout = (label: string, head: ReactNode, badge: ReactNode, work: ReactNode, receipt: ReactNode) => (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions lg">
        <StationLayout id={`station-${key}`} label={label} title={who(head)} badge={badge} work={work} receipt={receipt} />
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
  const waiting = (label: string, text: string) =>
    layout(label, label, <Tag tone="waiting">NOT YET</Tag>, <Plain>{text}</Plain>, <Receipt title="Not ready yet" card={phone} lines={[line('wait', 'Where it stands', 'Not yet')]} note={text} reference={reference.links} />);

  const shared = { r, name, send, problem, cmd, phone, reference: reference.links, layout, waiting };
  if (key === 'trial') return <TrialStation {...shared} />;
  if (key === 'units') return <UnitsStation {...shared} />;
  return <ReviewStation {...shared} />;
}

type Shared = {
  r: Read;
  name: string;
  send: ReturnType<typeof useStationSend>['send'];
  problem: string | null;
  cmd: (id: string) => ReturnType<LineActionsProps<Read>['commands']['find']>;
  phone: boolean;
  reference: ReactNode;
  layout: (label: string, head: ReactNode, badge: ReactNode, work: ReactNode, receipt: ReactNode) => ReactNode;
  waiting: (label: string, text: string) => ReactNode;
};

// --- 3 Trial balance --------------------------------------------------------------------------------------------------------------

function TrialStation({ r, name, send, problem, cmd, phone, reference, layout, waiting }: Shared) {
  const csv = useCsv();
  const [company, setCompany] = useState('');
  const [period, setPeriod] = useState('');
  const [replacing, setReplacing] = useState(false);
  const t = r.trial;
  const can = r.viewer.can_prepare;
  if (!r.ready) return waiting('Trial balance', 'This opens once the reference check has been reviewed.');
  if (t === null || replacing) {
    const held = !can ? 'Only the Finance preparer can add the trial balance.' : !csv.file ? 'Choose the trial balance file.' : company.trim() === '' ? 'Say which company this is.' : !/^\d{4}-(0[1-9]|1[0-2])$/.test(period) ? 'Choose the month.' : null;
    return layout(
      'Trial balance',
      'Add the trial balance',
      <Tag tone="person">YOUR TURN</Tag>,
      <>
        <Plain>Add the trial balance exported from QuickBooks, as an Excel file or a CSV, with its Account, Debit and Credit columns. Chidi reads every row and adds it up. The file’s fingerprint is recorded so a later change would show.</Plain>
        {upload('Trial balance file', csv)}
        <ColHead title="Company and period" note="The file doesn’t say" />
        <FieldRow label="Company"><RowInput label="Company" value={company} onChange={setCompany} maxLength={100} /></FieldRow>
        <FieldRow label="Period"><MonthField hideLabel label="Period" value={period} onChange={setPeriod} fieldClassName="st-field" /></FieldRow>
      </>,
      <Receipt
        title="Trial balance"
        card={phone}
        lines={[line('file', 'File', csv.file ? csv.file.name : 'Not added yet'), line('basis', 'Accounting basis', PSL)]}
        action={press(send, cmd(IDS.add), 'Add the trial balance', held, () => { const file = csv.fields(); return file && { ...file, company: company.trim(), period }; })}
        problem={<Problem text={problem} />}
        note={`Records ${name} and the time. Nothing is posted to QuickBooks.`}
        back={replacing ? <Button kind="text" onClick={() => setReplacing(false)}>{t?.source === 'quickbooks' ? 'Back to Chidi’s read' : 'Back to the extract'}</Button> : null}
        reference={reference}
      />,
    );
  }
  // 20 Dec 2026: when the reference check was Chidi's whole-month QuickBooks read, the station opens with the trial balance from that
  // read (every account's debit or credit, accrual basis). The person checks it and accepts it; an upload is only the fallback.
  const qb = t.source === 'quickbooks';
  const different = t.totals.debit.difference !== '0.00' || t.totals.credit.difference !== '0.00' || (qb && t.held !== null);
  const done = t.accepted !== null;
  const acceptCommand = cmd(IDS.accept);
  const held = !can ? 'Only the Finance preparer can accept the extract.' : t.held;
  const decide = (id: string, row: number | null) => () => {
    const command = cmd(id);
    if (command) void send.run(command, row === null ? {} : { row });
  };
  const lines: ReceiptLine[] = [
    line('rows', qb ? 'Accounts' : 'Accounts accepted', qb ? `${t.accepted_rows}` : `${t.accepted_rows} of ${t.file.rows}`),
    line('debit', 'Debits', naira(t.totals.debit.file, NOT_RECORDED)),
    line('credit', 'Credits', naira(t.totals.credit.file, NOT_RECORDED)),
    line('diff', different ? 'Debits difference' : 'Difference', differenceWords(t.totals.debit.difference === '0.00' ? t.totals.credit.difference : t.totals.debit.difference), true),
    line('file', qb ? 'Source' : 'Original file', KEPT[t.file.format].replace(/^./, (c) => c.toUpperCase())),
  ];
  return layout(
    'Trial balance',
    different ? 'Chidi’s read of the trial balance · totals don’t agree' : 'Chidi’s read of the trial balance',
    done ? <Tag tone="done">ACCEPTED</Tag> : different ? <Tag tone="waiting">DIFFERENCE SHOWN</Tag> : <Tag tone="person">DRAFT</Tag>,
    <>
      {qb ? (
        <Plain>Chidi read this month’s trial balance from QuickBooks on {when(t.file.at)}: {t.file.rows} accounts, each with its debit or credit. Nobody had to export a file. Check it, then accept it.</Plain>
      ) : (
        <Plain>
          {t.file.by} added {t.file.name}. Chidi read all {t.file.rows} rows{t.file.format === 'csv' ? ' and kept the original file unchanged' : ' of the first sheet and kept its fingerprint'}. Check it, then accept it.
        </Plain>
      )}
      {qb ? (
        <FieldRow label="Read from QuickBooks" why="Chidi keeps QuickBooks’ figures exactly as read and records their fingerprint, so a later change would show. Upload an export only if this read is wrong.">
          <RowText label="Read from QuickBooks">{t.file.name} · {t.file.rows} accounts · fingerprint {t.file.fingerprint.slice(0, 12)}</RowText>
          {can && !done && <Button kind="text" onClick={() => setReplacing(true)}>Upload an export instead</Button>}
        </FieldRow>
      ) : (
        <FieldRow label="File" why="Its fingerprint is recorded so a later change would show. A CSV is kept exactly as supplied; for an Excel file Chidi keeps what it read from the first sheet.">
          <RowText label="File">{t.file.name} · {KIND[t.file.format]} · {t.file.rows} rows · fingerprint {t.file.fingerprint.slice(0, 12)}</RowText>
          {can && !done && <Button kind="text" onClick={() => setReplacing(true)}>Replace</Button>}
        </FieldRow>
      )}
      <ColHead title="Company and period" note={qb ? 'From Chidi’s QuickBooks read' : 'Told to Chidi, not read from the file'} />
      {qb ? (
        <>
          <FieldRow label="Read from QuickBooks" why="When Chidi read the month from QuickBooks."><RowText label="Read on">{when(t.file.at)}</RowText></FieldRow>
          <FieldRow label="Company" why="The company this workspace’s QuickBooks connection reads."><RowText label="Company">{t.company}</RowText></FieldRow>
          <FieldRow label="Period" why="The month Chidi read."><RowText label="Period">{t.period}</RowText></FieldRow>
        </>
      ) : (
        <>
          <FieldRow label="Exported from QuickBooks" why={`The file doesn’t say when it was exported. This is when ${t.file.by} added it.`}><RowText label="Exported from QuickBooks">{when(t.file.at)}</RowText></FieldRow>
          <FieldRow label="Company" why="The file doesn’t say. The person who added it told Chidi."><RowText label="Company">{t.company}</RowText></FieldRow>
          <FieldRow label="Period" why="The file doesn’t say. The person who added it told Chidi."><RowText label="Period">{t.period}</RowText></FieldRow>
        </>
      )}
      {t.basis ? (
        <FieldRow label="Accounting basis" why="QuickBooks reported this trial balance on the accrual basis. Chidi asks QuickBooks for accrual and refuses any other."><RowText label="Accounting basis">{t.basis}</RowText></FieldRow>
      ) : (
        <FieldRow label="Accounting basis" why={BASIS_WHY} note={PSL}><RowText label="Accounting basis">{NOT_RECORDED}</RowText></FieldRow>
      )}
      <ColHead title={qb ? 'The accounts' : 'The rows'} note={qb ? `${t.file.rows} accounts in QuickBooks` : `${t.file.rows} rows in the file`} />
      {qb ? (
        <FieldRow label="Accounts" why="Every account with a balance at the end of the month. An account with no balance isn’t in the trial balance."><RowText label="Accounts">{t.accepted_rows} accounts</RowText></FieldRow>
      ) : (
        <FieldRow label="Accounts accepted" why="Rows with an account number and an amount. Everything else is left out below, with its reason."><RowText label="Accounts accepted">{t.accepted_rows} of {t.file.rows} rows</RowText></FieldRow>
      )}
      {t.left_out.map((l) => (
        <FieldRow key={l.row} label={`Row ${l.row}`} why="Chidi left this row out of its sum and says why. Nothing was changed in the file."><RowText label={`Row ${l.row}`}>{l.why}</RowText></FieldRow>
      ))}
      <ColHead title="Totals" note={qb ? 'QuickBooks’ own totals against Chidi’s sum' : 'The file’s own totals against Chidi’s sum'} />
      {(['debit', 'credit'] as const).map((side) => (
        <FieldRow key={side} label={side === 'debit' ? 'Debits' : 'Credits'} why={qb ? 'QuickBooks’ total line, checked when Chidi read it, and what Chidi added up from the accounts.' : 'The total line in the file, and what Chidi added up from the accepted rows.'}>
          <RowText label={side === 'debit' ? 'Debits' : 'Credits'}>
            {qb ? 'In QuickBooks' : 'In the file'} {naira(t.totals[side].file, NOT_RECORDED)} · Chidi added up {naira(t.totals[side].chidi, NOT_RECORDED)} · Difference {differenceWords(t.totals[side].difference)}
          </RowText>
        </FieldRow>
      ))}
      {different && !qb && <Where t={t} can={can && !done} decide={decide} />}
      {different && qb && !done && <Callout kind="warning">{t.held} Read the month again from the monthly reports page, or upload an export instead.</Callout>}
      <p className="st-foot">{qb ? 'Chidi read and added up QuickBooks’ figures. Accepting them as the source for the accounts is your decision. Nothing goes to QuickBooks.' : 'Chidi can read and add up the file. Accepting it as the source for the accounts is your decision. Nothing goes to QuickBooks.'}</p>
    </>,
    <Receipt
      title="Trial balance · updates as you change"
      card={phone}
      lines={lines}
      action={done ? undefined : press(send, acceptCommand, 'Accept this extract', held)}
      more={done || !different || !can || qb ? [] : [press(send, cmd(IDS.newExport), 'Ask for a new export', null, {}, 'secondary')!].filter(Boolean)}
      problem={<Problem text={problem} />}
      note={done ? `Accepted by ${t.accepted?.by} · ${when(t.accepted?.at)}.` : `Records ${name} and the time. ${qb ? 'Keeps Chidi’s read unchanged.' : 'Keeps the original file unchanged.'} Nothing is posted to QuickBooks.`}
      reference={reference}
    >
      <div className="lg-confirm">
        <span className="lg-confirm__tag">{PSL} · {t.basis ? 1 : 2}</span>
        {!t.basis && <p>Accounting basis. Not in the file. Not guessed.</p>}
        <p>Who may accept a source, and any allowed difference. No limit is set.</p>
      </div>
    </Receipt>,
  );
}

function Where({ t, can, decide }: { t: Trial; can: boolean; decide: (id: string, row: number | null) => () => void }) {
  const s = t.suspects[0];
  const choice = t.decision?.kind;
  return (
    <>
      <ColHead title="Where it came from" note="Chidi’s reading, not a fact" />
      {s ? (
        <FieldRow label={`Rows ${s.rows[0]} and ${s.rows[1]}`} why="They have the same account, amount and description and sit next to each other. Chidi has not removed either of them.">
          <RowText label={`Rows ${s.rows[0]} and ${s.rows[1]}`}>
            Both show {s.name || 'the same name'}, account {s.account}, {naira(s.debit ?? s.credit, NOT_RECORDED)}. If row {s.rows[1]} is a repeat, removing it would close the gap.
          </RowText>
        </FieldRow>
      ) : (
        <Plain>Chidi found no rows that look repeated. The difference is shown as it is.</Plain>
      )}
      <ColHead title="What to do" note={choice ? 'Recorded' : 'Choose one'} />
      <div className="lg-block lg-decide">
        {s && <Button kind={choice === 'keep_both' ? 'primary' : 'secondary'} aria-pressed={choice === 'keep_both'} disabled={!can} onClick={decide(IDS.keep, s.rows[1])}>Keep both rows</Button>}
        {s && <Button kind={choice === 'leave_out' ? 'primary' : 'secondary'} aria-pressed={choice === 'leave_out'} disabled={!can} onClick={decide(IDS.leaveOut, s.rows[1])}>Leave out row {s.rows[1]}</Button>}
        <Button kind={choice === 'new_export' ? 'primary' : 'secondary'} aria-pressed={choice === 'new_export'} disabled={!can} onClick={decide(IDS.newExport, null)}>Ask for a new export</Button>
      </div>
      {t.decision && <Plain>{t.decision.by} chose this · {when(t.decision.at)}. The difference is shown with where it came from. Chidi doesn’t remove rows or change totals to make them agree.</Plain>}
    </>
  );
}

// --- 4 Business units -------------------------------------------------------------------------------------------------------------

/** The placed accounts grouped by unit (the API sends them unit by unit, the shared pool last). */
function placedByUnit(rows: NonNullable<Units['placed_rows']>): [string, typeof rows][] {
  const groups = new Map<string, typeof rows>();
  for (const row of rows) groups.set(row.unit, [...(groups.get(row.unit) ?? []), row]);
  return [...groups];
}

function UnitsStation({ r, name, send, problem, cmd, phone, reference, layout, waiting }: Shared) {
  const csv = useCsv();
  const [choices, setChoices] = useState<Choices>({ suppliers: {}, rows: {} });
  const [all, setAll] = useState(false);
  const u = r.units;
  const can = r.viewer.can_prepare;
  if (!r.trial?.accepted) return waiting('Business units', 'This opens once the trial balance has been accepted.');
  if (u === null) {
    return layout(
      'Business units',
      'Add the month’s transactions',
      <Tag tone="person">YOUR TURN</Tag>,
      <>
        <Plain>Add the month’s transactions, exported from QuickBooks as an Excel file or a CSV, with Supplier, Amount and, where it is known, Unit. Chidi sorts them into direct, shared and no unit, and suggests a unit from the same supplier’s other costs.</Plain>
        {upload('Transactions file', csv)}
      </>,
      <Receipt
        title="Business units"
        card={phone}
        lines={[line('file', 'File', csv.file ? csv.file.name : 'Not added yet')]}
        action={press(send, cmd(IDS.transactions), 'Add the transactions', !can ? 'Only the Finance preparer can add them.' : !csv.file ? 'Choose the transactions file.' : null, csv.fields)}
        problem={<Problem text={problem} />}
        note={`Records ${name} and the time. Nothing is changed in QuickBooks.`}
        reference={reference}
      />,
    );
  }
  // 20 Dec 2026: with Chidi's QuickBooks read accepted and the account maps saved for the month, the station opens with each cost
  // account where the maps put it. The person places what the maps leave out, then sends; an upload is only for other months.
  const fromMaps = u.source === 'account_maps';
  const what = (n: number) => (fromMaps ? `${n} account${n === 1 ? '' : 's'}` : `${n} transaction${n === 1 ? '' : 's'}`);
  const sent = u.sent !== null;
  const live = sent ? liveUnits(u, { suppliers: {}, rows: {} }) : liveUnits(u, choices);
  const unitChoices = (u.unit_list ?? []).map((value) => ({ value, label: value }));
  const suppliers = firstOf(u.groups, all);
  const held = !can ? 'Only the Finance preparer can send them.' : sent ? 'The proposals are already with the reviewer.' : u.unit_list === null ? `${PSL} the business units. Nothing is sent until the unit list is set.` : null;
  const changes = changedSuppliers(u, choices);
  const lines: ReceiptLine[] = [
    line('ledger', 'Ledger costs', naira(u.ledger, NOT_RECORDED)),
    ...Object.entries(live.placed).map(([unit, v]) => line(unit, unit, KOBO(v))),
    line('in', 'In units', KOBO(live.inUnits), true),
    line('none', 'No unit yet', `${what(live.open.length)} · ${KOBO(live.gap)}`),
    line('shared', 'Shared, not yet shared out', naira(u.shared, NOT_RECORDED)),
    line('complete', 'Complete?', live.complete ? `Every ${fromMaps ? 'account' : 'transaction'} has a unit` : `Not yet: ${KOBO(live.gap)} has no unit`),
  ];
  return layout(
    'Business units',
    'Chidi’s business unit proposals · change anything',
    sent ? <Tag tone="done">SENT FOR REVIEW</Tag> : <Tag tone="person">DRAFT</Tag>,
    <>
      {u.returned && <Callout kind="warning">{u.returned.by} sent the totals back · {when(u.returned.at)}: {u.returned.note}</Callout>}
      {fromMaps ? (
        <Plain>
          Chidi placed this month’s {what(u.transactions)} of costs where the account maps put them: {u.counts.direct} in a unit, {u.counts.shared} shared, {u.counts.none + u.counts.two} not in the maps yet.
          {u.company_level ? ` ${what(u.company_level)} the maps keep at the company level ${u.company_level === 1 ? 'is' : 'are'} reported below unit profit, so ${u.company_level === 1 ? 'it isn’t' : 'they aren’t'} placed here.` : ''} Place any left, then send them for review. You decide each unit; Chidi doesn’t.
        </Plain>
      ) : (
        <Plain>
          Chidi sorted {u.transactions} transactions: {u.counts.direct} direct, {u.counts.shared} shared, {u.counts.none + u.counts.two} with no unit. Check the suggestions, change any, then send them for review. You decide each unit; Chidi doesn’t.
        </Plain>
      )}
      {u.groups.length > 0 && (
        <>
          <ColHead title="Suggested for your check" note={`${u.groups.reduce((n, g) => n + g.rows.length, 0)} transactions`} />
          {suppliers.map((g) => {
            const now = (sent ? u.sent?.choices[g.supplier] : choices.suppliers[g.supplier]) ?? g.suggested;
            return (
              <FieldRow key={g.supplier} label={g.supplier} changed={now !== g.suggested ? { was: g.suggested } : null} why={`${g.supplier}’s ${g.others} other transaction${g.others === 1 ? '' : 's'} this month are all in ${g.suggested}. Chidi suggests the same; you decide.`}>
                <RowText label={`${g.supplier} amount`}>{naira(g.amount, NOT_RECORDED)}</RowText>
                {u.unit_list ? (
                  <ChoiceGroup label={`${g.supplier} unit`} choices={unitChoices} value={now} readOnly={sent || !can} onChange={(v) => setChoices({ ...choices, suppliers: { ...choices.suppliers, [g.supplier]: v } })} />
                ) : (
                  <RowText label={`${g.supplier} unit`}>{g.suggested} · {PSL}</RowText>
                )}
              </FieldRow>
            );
          })}
          {u.groups.length > suppliers.length || all ? (
            <p className="st-foot">
              Showing {suppliers.length} of {u.groups.length}. The others follow the same rule. <Button kind="text" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${u.groups.length}`}</Button>
            </p>
          ) : null}
        </>
      )}
      {u.placed_rows.length > 0 && (
        <>
          <ColHead title="Where each account went" note={`${u.placed_rows.length} placed · read only`} />
          {placedByUnit(u.placed_rows).map(([unit, rows]) => (
            <Fragment key={unit}>
              <p className="st-foot"><strong>{unit}</strong></p>
              {rows.map((p, n) => (
                <FieldRow key={`${unit}-${n}`} label={p.supplier}><RowText label={`${p.supplier} placed in ${unit}`}>{unit} · {naira(p.amount, NOT_RECORDED)}</RowText></FieldRow>
              ))}
            </Fragment>
          ))}
        </>
      )}
      {u.no_unit.length > 0 && (
        <>
          <ColHead title="Left without a unit" note="Never forced into a unit" />
          {u.no_unit.map((n) => {
            const now = (sent ? u.sent?.row_units[String(n.row)] : choices.rows[String(n.row)]) ?? null;
            return (
              <FieldRow key={n.row} label={fromMaps ? n.supplier : `${n.supplier} · row ${n.row}`} why={fromMaps ? `${n.why}. Place it here for this month, or map it in Setup › Finance rules › Management accounts. Chidi doesn’t pick a unit for it.` : `${n.why}. Chidi doesn’t pick a unit for it.`}>
                <RowText label={`${n.supplier} row ${n.row} amount`}>{naira(n.amount, NOT_RECORDED)} · {n.why}</RowText>
                {u.unit_list && <ChoiceGroup label={`${n.supplier} row ${n.row} unit`} choices={unitChoices} value={now} readOnly={sent || !can} onChange={(v) => setChoices({ ...choices, rows: { ...choices.rows, [String(n.row)]: v } })} />}
              </FieldRow>
            );
          })}
        </>
      )}
      <ColHead title="Shared-cost shares" note="Set by the rule owner · not changed here" />
      <FieldRow label="Shares" why="The shares of shared costs are a rule PSL has not set here. Chidi doesn’t invent them, so shared costs are not shared out." note={PSL}><RowText label="Shares">{NOT_RECORDED}</RowText></FieldRow>
      <p className="st-foot">{fromMaps ? 'Chidi placed each cost where the account maps put it and adds up. You decide each unit left. The roll-up ties only when every account has one.' : 'Chidi suggests and adds up. You decide each unit. The roll-up ties only when every transaction has one.'}</p>
    </>,
    <Receipt
      title="Unit totals · updates as you change"
      card={phone}
      lines={lines}
      action={sent ? undefined : press(send, cmd(IDS.send), 'Send the proposals for review', held, { choices: choices.suppliers, row_units: choices.rows })}
      problem={<Problem text={problem} />}
      note={sent ? `Sent by ${u.sent?.by} · ${when(u.sent?.at)}. The BU reviewer reviews the totals next.` : `Records ${name} and the time. The BU reviewer reviews the totals next. Nothing is changed in QuickBooks${fromMaps ? ' or the account maps' : ''}.`}
      back={!sent && (changes.length > 0 || Object.keys(choices.rows).length > 0) ? <Button kind="text" onClick={() => setChoices({ suppliers: {}, rows: {} })}>Back to Chidi’s suggestions</Button> : null}
      reference={reference}
    >
      <div className="lg-confirm">
        <span className="lg-confirm__tag">{PSL} · {u.unit_list === null ? 2 : 1}</span>
        {u.unit_list === null && <p>The business units.</p>}
        <p>Shared-cost shares and which events need a unit.</p>
      </div>
    </Receipt>,
  );
}

// --- 5 Review unit totals ---------------------------------------------------------------------------------------------------------

function ReviewStation({ r, name, send, problem, cmd, phone, reference, layout, waiting }: Shared) {
  const reason = useReason();
  const u: Units | null = r.units;
  if (u === null || u.sent === null) return waiting('Review unit totals', 'This opens once the unit proposals have been sent for review.');
  const live = liveUnits(u, { suppliers: {}, rows: {} });
  const reviewed = u.review;
  const mine = r.viewer.name === u.sent.by;
  // 19 Dec 2026: the Finance Lead may review unit totals she sent herself.
  const own = mine && r.viewer.finance_lead;
  const blocked = mine && !own;
  const canReview = r.viewer.can_review_units && !blocked && !reviewed;
  const off = reviewed ? null : blocked ? 'You sent these proposals, so you can’t review them.' : !r.viewer.can_review_units ? 'Only the BU reviewer can review the totals.' : null;
  const approve = press(send, cmd(IDS.approve), 'Approve', off ?? u.review_held ?? (live.inUnits === null || live.gap === null ? 'Check the missing unit amounts first.' : null));
  const back = press(send, cmd(IDS.sendBack), 'Send back', off ?? (reason.trimmed === '' ? 'Write a reason to send it back.' : null), { note: reason.trimmed }, 'secondary');
  const lines: ReceiptLine[] = [
    line('in', 'In units', KOBO(live.inUnits)),
    line('gap', 'No unit yet', KOBO(live.gap)),
    line('ledger', 'Ledger costs', naira(u.ledger, NOT_RECORDED), true),
  ];
  return layout(
    'Review unit totals',
    'What you are reviewing · read only',
    reviewed ? <Tag tone={reviewed.verdict === 'approve' ? 'done' : 'waiting'}>{reviewed.verdict === 'approve' ? 'APPROVED' : 'SENT BACK'}</Tag> : canReview ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="waiting">{blocked ? 'NOT YOURS TO REVIEW' : 'WAITING FOR THE REVIEWER'}</Tag>,
    <>
      <Plain>{u.sent.by} sent the unit proposals · {when(u.sent.at)}. You see what changed from Chidi’s suggestions and what is still without a unit. The decision is yours.</Plain>
      <ColHead title="What was changed from Chidi’s suggestions" note={`${u.sent.changes.length} change${u.sent.changes.length === 1 ? '' : 's'}`} />
      {u.sent.changes.length === 0 ? <Plain>Nothing was changed from Chidi’s suggestions.</Plain> : u.sent.changes.map((c) => (
        <FieldRow key={c.supplier} label={c.supplier} changed={{ was: c.was }} why={`${u.sent?.by} changed this from Chidi’s suggestion.`}><RowText label={c.supplier}>Chidi wrote {c.was} · changed to {c.now}</RowText></FieldRow>
      ))}
      <ColHead title="Unit totals" note="Read only" />
      {Object.entries(live.placed).map(([unit, v]) => (
        <FieldRow key={unit} label={unit}><RowText label={unit}>{KOBO(v)}</RowText></FieldRow>
      ))}
      <FieldRow label="No unit yet" why="Nothing is forced into a unit and nothing is shown as zero." note={live.open.length > 0 ? undefined : undefined}><RowText label="No unit yet">{KOBO(live.gap)} · {live.open.length} transaction{live.open.length === 1 ? '' : 's'}</RowText></FieldRow>
      <FieldRow label="Shared, not yet shared out" why="The shares of shared costs are not set here, so they are not shared out." note={PSL}><RowText label="Shared, not yet shared out">{naira(u.shared, NOT_RECORDED)}</RowText></FieldRow>
      <FieldRow label="Ledger costs"><RowText label="Ledger costs">{naira(u.ledger, NOT_RECORDED)}</RowText></FieldRow>
      {reviewed && <FieldRow label="Decision"><RowText label="Decision">{reviewed.by} {reviewed.verdict === 'approve' ? 'approved the totals' : 'sent them back'}{reviewed.note ? `: “${reviewed.note}”` : ''} · {when(reviewed.at)}</RowText></FieldRow>}
      {canReview && <ReasonBox value={reason.note} onChange={reason.setNote} placeholder="Why you are sending it back" />}
      {blocked && !reviewed && <Callout kind="info">You sent these proposals. The BU reviewer reviews them. Approve is off for you.</Callout>}
      {own && canReview && <Callout kind="info">You sent these proposals. As Finance Lead you can also approve them.</Callout>}
      <p className="st-foot">Approving records these totals with any gap still showing as “no unit”. It doesn’t close the gap.</p>
    </>,
    <Receipt
      title="Review · unit totals"
      card={phone}
      lines={lines}
      action={reviewed ? undefined : approve}
      more={reviewed || !back ? [] : [back]}
      problem={<Problem text={problem} />}
      note={reviewed ? 'Recorded.' : `Records ${name} and the time. Send back goes to ${u.sent.by} with your reason. Nothing is changed in QuickBooks.`}
      reference={reference}
    >
      {u.review_held && !reviewed && (
        <div className="lg-confirm">
          <span className="lg-confirm__tag">{PSL} · 1</span>
          <p>Whether totals can be approved with transactions still without a unit. Not set.</p>
        </div>
      )}
      <dl className="lg-next">
        <dt>Proposed by</dt>
        <dd>{u.sent.by} · {when(u.sent.at)}</dd>
        <dt>BU reviewer</dt>
        <dd>{reviewed ? reviewed.by : blocked ? 'Someone other than you' : own ? 'You, or another Finance person' : 'Your review is needed'}</dd>
        <dt>The factory</dt>
        <dd>Adds up the approved totals</dd>
      </dl>
    </Receipt>,
  );
}
