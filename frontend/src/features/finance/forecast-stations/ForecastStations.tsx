'use client';

// 14 Dec 2026 (FL8 Cash forecast boards 1 to 6): the cash forecast line's work page, one station on screen at a time. Money in and out and Opening
// cash: Chidi has read the sources and the person checks what it found and records that they did. Review the forecast: the months, the lowest
// week and what is still owed; the reviewer approves or returns it with a reason. Internal and group versions: the release approval (the approver
// is the one Setup names) and the group disclosure. Record the actuals: the existing actuals forms. Roll forward: choose what is carried, with new
// dates and reasons. The two input stations are editable in place: a changed value shows what it was and its reason, and the summary recalculates.
// The calculation method, currency scope and group recipients read "PSL to confirm" until Setup holds them. Unknown stays Unknown, never 0.
import { useState } from 'react';

import { positiveId } from '@/api/validate';
import { Button, Link, Tag, useIsPhone, useToastWhen } from '@/components';
import { ActualsForms } from '@/features/forecast/ActualsForms';
import { DisclosureForm } from '@/features/forecast/DisclosureForm';
import { IDS as FC, observableJobs, reviewHeld, reviewInputs, showsActuals } from '@/features/forecast/forecastCommands';
import { RecoveryForms } from '@/features/forecast/RecoveryForms';
import { ReviewForm } from '@/features/forecast/ReviewForm';
import { useForecastEvidence } from '@/features/forecast/useForecastEvidence';
import { ColHead, FieldRow, MoneyBox, RowDate, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';
import { Checkbox, Select, TextArea } from '@/components';

import { buildAction, Chain, chidi, dayOf, Fact, Figures, Foot, Handover, NOTE_LIMIT, plain, plural, PSL_TO_CONFIRM, Steps, ToConfirm, UNKNOWN, when, type ChainRow } from '../line-stations/common';
import { money } from '../naira';
import { NotIn } from '../reports/NotIn';
import { AddedRows, addedHeld, addedPayload, additionLimit } from './AddedRows';
import { BooksOwed } from './BooksOwed';
import { laidOver, rebaseAdded, withoutSent, type AddedDraft, type Edit, type Theirs } from './drafts';
import { EarlierTyped, type EarlierLine } from './EarlierTyped';
import { approvalCurrent, bookPlacement, decimalsError, known, monthsOf, plainHold, plainOf, redraftPage, RELEASE, remainder, ROLL, SAVE_INPUTS, SAVE_OPENING, sameAmount, STATIONS, stationOf, units, validDate, validForecastRead, type AddedRow, type BookPlacement, type FcStation, type ForecastInputs, type ForecastRead, type Readback } from './model';

/** Said on every station that prepares the draft, not only at the review: what is saved here would have to be used again in the fresh one. */
function BooksMoved({ st }: { st: ForecastRead }) {
  const monthly = redraftPage(st);
  return monthly && (
    <Fact tone="held" lead={<strong>The balances in the books changed after this draft was made</strong>} mark="!">
      <span className="fls-aside">Prepare a fresh draft before you go on. What is saved here is offered again in it. <Link href={monthly}>Open the monthly page</Link></span>
    </Fact>
  );
}

const lines = (...rows: [string, React.ReactNode, React.ReactNode?][]): ReceiptLine[] => rows.map(([label, value, sub]) => ({ key: label, label, value, sub }));
const monthWord = (m: string) => {
  const d = new Date(`${m}-01T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? m : d.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
};
const day = (d: string | null) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : UNKNOWN);
const longDay = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
const KIND: Record<string, string> = { receivable: 'Customer money owed', other_inflow: 'Other money in', outflow: 'Money out' };
const WHY_LIMIT = 500;
const NO_PAYMENTS = 'Chidi has no record of planned payments yet';
type Carry = { on?: boolean; date?: string; why?: string; label?: string };
const addDays = (iso: string, n: number) => {
  if (!validDate(iso)) return '';
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.getUTCFullYear() > 9999 || d.getUTCFullYear() < 1 ? '' : d.toISOString().slice(0, 10);
};

const displayMoney = (currency?: string) => (amount: string | null | undefined) => money(amount, currency ?? UNKNOWN, UNKNOWN);

export function ForecastStations(props: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: props.ctx, reload: props.reload, onAccessLost: props.onAccessLost });
  const [reading, setReading] = useState(false);
  useToastWhen(send.notice?.kind === 'success' ? 'Recorded.' : null);
  if (!validForecastRead(props.readback)) return <p role="alert">Reload the forecast to check the latest figures.</p>;
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const stuck = notice !== null && send.pending === null && (send.unread || [SAVE_INPUTS, SAVE_OPENING].some((id) => send.lockedReason(id) !== null));
  // A save that could not be read back: the page is read again under what was typed, because reloading the browser would lose it.
  const readAgain = () => {
    setReading(true);
    void props.reload().catch(() => null).then((fresh) => {
      setReading(false);
      if (fresh && send.unread) send.clearNotice();
    });
  };
  const problem = notice && (stuck ? (
    <>
      {send.unread ? 'This was accepted, but the page couldn’t be read again.' : 'We couldn’t confirm that this happened.'} What you typed is still here.{' '}
      <Button kind="link" busy={reading} busyLabel="Reading…" onClick={readAgain}>Read the page again</Button>
    </>
  ) : [notice.text, notice.detail].filter(Boolean).join(' '));
  // One editor for as long as the work is open: a save or a refresh reads the records again under what the person has typed (drafts.ts).
  return (
    <ReceiptProblem.Provider value={problem}>
      <ForecastEditor key={props.ctx.workId} {...props} send={send} />
    </ReceiptProblem.Provider>
  );
}

function ForecastEditor({ readback: r, ctx, commands, send }: LineActionsProps<Readback> & { send: ReturnType<typeof useWorkCommand> }) {
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const st = r.st;
  const f = r.forecast;
  const station: FcStation = STATIONS.find((s) => s === viewed) ?? stationOf(st);
  const [pressed, setPressed] = useState('');
  const [decision, setDecision] = useState({ run: f?.run_id, role: '', chosen: '', note: '' });
  // A new calculation takes the choices back, never the words typed.
  const movedUnder = decision.run !== f?.run_id && decision.note !== '';
  const { role, chosen, note } = decision.run === f?.run_id ? decision : { role: '', chosen: '', note: decision.note };
  const decide = (patch: Partial<typeof decision>) => setDecision({ run: f?.run_id, role, chosen, note, ...patch });
  const setRole = (v: string) => decide({ role: v });
  const setChosen = (v: string) => decide({ chosen: v });
  const setNote = (v: string) => decide({ note: v });
  const [edit, setEdit] = useState<Record<string, Edit>>({});
  const [openEdit, setOpenEdit] = useState<Record<string, Edit>>({});
  const [carry, setCarry] = useState<Record<string, Carry>>({});
  const [addedDraft, setAddedDraft] = useState<AddedDraft | null>(null);
  const [start, setStart] = useState('');
  const [horizon, setHorizon] = useState('13');
  const byId = (id: string) => commands.find((c) => c.id === id);
  const evidence = useForecastEvidence(ctx.workId, !!f && !!byId(FC.review), r);
  const ids = [SAVE_INPUTS, SAVE_OPENING, RELEASE, ROLL, ...Object.values(FC)];
  const act = (id: string, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction | undefined => {
    const c = byId(id);
    return c ? buildAction(send, ids, pressed, setPressed, c, label, kind, held, onClick) : undefined;
  };
  const records = useReference([
    { key: 'method', label: 'Forecast method', body: <p className="st-line">{st.method === 'confirmed' ? 'The calculation chain is set in Setup.' : `The calculation chain (what counts when) is ${PSL_TO_CONFIRM}. The factory calculates with the rule Setup holds.`}</p> },
    { key: 'sources', label: 'Sources', body: <p className="st-line">{st.inputs ? `${plural(st.inputs.items.length, 'item', 'items')} and ${plural(st.inputs.openings.length, 'account', 'accounts')} · as of ${st.inputs.as_of}.` : 'The sources are not shown to you.'}</p> },
  ]);
  const toConfirm = [
    ...(st.method === 'confirmed' ? [] : [{ what: 'Forecast calculation chain', state: 'Not confirmed. It blocks only the calculation.' }]),
    { what: 'Currencies other than the forecast’s own', state: 'Scope not confirmed.' },
  ];
  const months = monthsOf(f);
  const inp = st.inputs;
  const amountText = displayMoney(inp?.currency);
  const approved = approvalCurrent(st);
  const groupWork = st.audience === 'group';
  // Publication also covers preparation before the group document exists.
  const reviewedGroup = f?.audience === 'group' && f.stage === 'publication' && positiveId(f.version_id);
  const groupStatus = !groupWork ? 'Not sent' : st.stage === 'complete' ? 'Complete'
    : st.stage === 'publication' && st.receipts > 0 ? 'Delivery in progress'
    : st.stage === 'publication' && reviewedGroup ? 'Approved, awaiting delivery'
    : st.stage === 'group_review' ? 'In review' : 'Awaiting group review';
  const returned = st.review?.verdict === 'return' || st.review?.verdict === 'reject';
  const reference = records.links;
  const prep = st.header.preparer ?? 'The preparer';

  // what the person has typed, laid over what was saved: the receipts recalculate from this and the save sends only what differs from the source
  const theySaved = (theirs: Theirs, now: { amount: string | null; expected_on: string | null; why: string | null }) => {
    const said = (kept: 'mine' | 'reason', words: string) => {
      const values = [theirs.amount === kept ? amountText(now.amount) : null, theirs.date === kept ? day(now.expected_on) : null].filter(Boolean);
      return values.length > 0 ? `Someone else changed this to ${values.join(' · ')} while you were typing. ${words}` : null;
    };
    const values = [said('mine', 'Yours is kept.'), said('reason', 'Your reason is kept.')].filter(Boolean);
    if (values.length > 0) return values.join(' ');
    return theirs.why ? `Someone else changed the reason to “${now.why ?? ''}” while you were typing. Yours is kept.` : undefined;
  };
  const rows = (inp?.items ?? []).filter((i) => !i.added).map((i) => {
    const baseAmount = i.changed.includes('amount') ? i.was_amount : i.amount;
    const baseDate = i.changed.includes('expected_on') ? i.was_expected_on : i.expected_on;
    const { amount, date, why, theirs } = laidOver(edit[i.key], i);
    return { i, amount, date, baseAmount, baseDate, amountChanged: !sameAmount(amount, baseAmount), dateChanged: date !== (baseDate ?? ''), why, note: theySaved(theirs, i) };
  });
  const savedAdded: AddedRow[] = (inp?.items ?? [])
    .filter((i) => i.added)
    .map((i) => ({ id: i.key, key: i.key, book_key: i.book_key ?? undefined, direction: i.kind === 'outflow' ? 'out' : 'in', what: i.label, amount: i.amount ?? '', unknown: i.amount === null, expected_on: i.expected_on ?? '', why: i.why ?? '' }));
  const merged = addedDraft && inp ? rebaseAdded(addedDraft, savedAdded) : addedDraft;
  // While a save is on its way the boxes hold still: what is typed then would be read against the figures just sent.
  const saving = send.pending !== null;
  const closed = !st.can_record || saving;
  const added: AddedRow[] = merged?.rows ?? savedAdded;
  const editAdded = (next: AddedRow[]) => setAddedDraft({ base: savedAdded, rows: next, notes: merged?.notes ?? {}, sent: addedDraft?.sent });
  const group = (kinds: string[]) => {
    const part = [
      ...rows.filter((x) => kinds.includes(x.i.kind)).map((x) => x.amount),
      ...added.filter((x) => kinds.includes(x.direction === 'out' ? 'outflow' : 'other_inflow')).map((x) => (x.unknown ? '' : x.amount)),
    ];
    const amounts = part.map((amount) => (units(amount) === null ? null : amount));
    return { count: part.length, unknown: amounts.filter((a) => a === null).length, total: known(amounts) };
  };
  const live = { receivable: group(['receivable']), other: group(['other_inflow']), outflow: group(['outflow']) };
  const books = (st.in_books ?? []).map(item => bookPlacement(item, addedDraft ? added : null));
  const owedInBooks = books.some(b => b.group === 'owed' && b.direction === 'in' && !b.added && !b.draft);
  const addFromBooks = (item: BookPlacement) => {
    const left = remainder(item);
    if (!item.direction || !left || item.added || item.excess || item.draft) return;
    editAdded([...added, { id: crypto.randomUUID(), book_key: item.key, key: null, direction: item.direction, what: item.account, amount: plainOf(left), unknown: false, expected_on: '', why: '' }]);
  };
  const groups = [['Customer money owed', live.receivable], ['Other money in', live.other], ['Money out', live.outflow]] as const;
  const liveIn = known([live.receivable.total, live.other.total]);
  const liveOut = live.outflow.total;
  const liveNet = liveIn === null && liveOut === null ? null : plainOf((units(liveIn) ?? 0n) - (units(liveOut) ?? 0n));
  const badRow = rows.find((x) => (x.amountChanged || x.dateChanged) && (x.why.trim() === '' || (x.amountChanged && units(x.amount) === null) || (x.dateChanged && x.date === '')));
  const addedLimit = additionLimit(rows.length);
  const places = st.decimals;
  // With the method's limit known, the box takes what was typed and says that limit; its own would name another one.
  const boxDecimals = places === null || places === undefined ? 8 : 30;
  const fineRow = rows.find((x) => x.amountChanged && decimalsError(x.amount, places))?.i.label ?? added.find((x) => !x.unknown && decimalsError(x.amount, places))?.what;
  const inputsHeld = !st.investigated ? 'Chidi has not finished reading the sources.' : fineRow !== undefined ? decimalsError('', places, fineRow.trim() || 'the added row')! : badRow ? (badRow.why.trim() === '' ? `Give a reason for ${badRow.i.label}.` : `Write a whole amount and date for ${badRow.i.label}.`) : addedHeld(added, inp?.months ?? [], addedLimit);
  const inputChanges: ForecastInputs['changes'] = rows
    .filter((x) => x.amountChanged || x.dateChanged)
    .map((x) => ({
      key: x.i.key, why: x.why.trim(),
      ...(x.amountChanged ? { amount: x.amount, ...(x.dateChanged ? { expected_on: x.date } : {}) } : { expected_on: x.date }),
    }));
  const inputPayload: ForecastInputs = { changes: inputChanges, ...(addedDraft ? { added: addedPayload(added) } : {}) };
  const orows = (inp?.openings ?? []).map((o) => {
    const baseAmount = o.changed ? o.was_amount : o.amount;
    const now = { amount: o.amount, expected_on: null, why: o.why };
    const { amount, why, theirs } = laidOver(openEdit[o.account], now);
    return { o, amount, baseAmount, changed: !sameAmount(amount, baseAmount), why, note: theySaved(theirs, now) };
  });
  // Typed against a row the forecast no longer has: it cannot be saved, and it is not dropped without a word.
  const gone = (typed: Record<string, Edit>, present: string[]) => Object.entries(typed)
    .filter(([key]) => inp && !present.includes(key))
    .map(([key, e]) => ({ key, words: `${e.base.label}: ${[e.amount !== undefined ? amountText(e.amount || null) : null, e.expected_on ? day(e.expected_on) : null, e.why ? `“${e.why}”` : null].filter(Boolean).join(' · ')}` }));
  const goneRows = gone(edit, rows.map((x) => x.i.key));
  const goneOpenings = gone(openEdit, orows.map((x) => x.o.account));
  const openingsIneligible = !!inp && inp.opening_total === null && inp.openings.length > 0 && inp.accounts.every((account) => inp.openings.some((o) => o.account === account && o.amount !== null));
  const openingTotal = !openingsIneligible && orows.length > 0 && inp?.accounts.every(account => orows.some(x => x.o.account === account)) && orows.every((x) => units(x.amount) !== null) ? known(orows.map((x) => x.amount)) : null;
  const badOpening = orows.find((x) => x.changed && (x.why.trim() === '' || units(x.amount) === null));
  const fineOpening = orows.find((x) => x.changed && decimalsError(x.amount, places));
  const openingHeld = !st.inputs_saved ? 'Save the inputs first.' : fineOpening ? decimalsError(fineOpening.amount, places, fineOpening.o.label)! : badOpening ? (badOpening.why.trim() === '' ? `Give a reason for ${badOpening.o.label}.` : `Write a whole amount for ${badOpening.o.label}.`) : null;
  const openingChanges = orows.filter((x) => x.changed).map((x) => ({ account: x.o.account, amount: x.amount, why: x.why.trim() }));
  const rollStart = st.weeks.length > 0 ? addDays(st.weeks[st.weeks.length - 1].to, 1) : '';
  const rolled = st.roll.done !== null;
  const newStart = (rolled ? st.roll.start : start) || rollStart;
  const newWeeks = st.roll.weeks !== null ? String(st.roll.weeks) : horizon;
  const weeksAllowed = /^\d{1,2}$/.test(newWeeks) && Number(newWeeks) >= 1 && Number(newWeeks) <= 13;
  const newEnd = weeksAllowed ? addDays(newStart, Number(newWeeks) * 7 - 1) : '';
  const periodWords = newEnd ? `Choose a date from ${longDay(newStart)} to ${longDay(newEnd)}.` : '';
  const outsidePeriod = (date: string) => (newEnd && date && (date < newStart || date > newEnd) ? periodWords : undefined);
  const rollRows = st.unsettled.map((u) => {
    const c = (rolled ? undefined : carry[u.key]) ?? {};
    return { u, on: u.residual !== null && (c.on ?? u.carry !== null), date: c.date ?? u.carry?.new_date ?? '', why: c.why ?? u.carry?.why ?? '' };
  });
  // Typed for a roll that has since been recorded, or for an item that is no longer owed: said, not dropped.
  const uncarried = Object.entries(carry)
    .filter(([key, c]) => (rolled || !st.unsettled.some((u) => u.key === key)) && (c.date || c.why))
    .map(([key, c]) => ({ key, words: `${c.label ?? key}: ${[c.date ? day(c.date) : null, c.why ? `“${c.why}”` : null].filter(Boolean).join(' · ')}` }));
  const rollHeld = st.roll.hold
    ? st.roll.hold
    : !st.roll.can_roll
    ? st.release.configured ? (st.release.for_this_forecast ? 'You can’t roll this forecast.' : 'Release the forecast first.') : 'Setup names no one to approve the release yet.'
    : !weeksAllowed ? 'Choose between 1 and 13 weeks.'
    : rollRows.every((r) => !r.on) ? 'Choose at least one item to carry.'
    : rollRows.some((r) => r.on && (r.date === '' || r.why.trim() === '')) ? 'Give each carried item a new date and a reason.'
    : !newStart ? 'Choose the new start.'
    : rollRows.some((r) => r.on && outsidePeriod(r.date)) ? periodWords
    : null;
  type Patch = Omit<Edit, 'base'>;
  const put = (key: string, patch: Patch) => {
    const i = inp!.items.find((x) => x.key === key)!;
    setEdit((e) => ({ ...e, [key]: { ...(e[key] ?? { base: { label: i.label, amount: i.amount, expected_on: i.expected_on, why: i.why ?? null } }), ...patch } }));
  };
  const putOpen = (key: string, patch: Patch) => {
    const o = inp!.openings.find((x) => x.account === key)!;
    setOpenEdit((e) => ({ ...e, [key]: { ...(e[key] ?? { base: { label: o.label, amount: o.amount, expected_on: null, why: o.why ?? null } }), ...patch } }));
  };
  // A save clears its own entries and nothing else. It was accepted even when the page could not be read again.
  const accepted = (outcome: string) => outcome === 'sent' || outcome === 'pending_verification';
  const saveInputs = () => {
    const [sent, sentRows] = [edit, addedDraft && { ...addedDraft, sent: added }];
    setAddedDraft(sentRows);
    void send.run(byId(SAVE_INPUTS)!, { payload: inputPayload }).then((o) => {
      if (!accepted(o)) return;
      setEdit((now) => withoutSent(now, sent));
      setAddedDraft((now) => (now === sentRows ? null : now));
    });
  };
  const saveOpening = () => {
    const sent = openEdit;
    void send.run(byId(SAVE_OPENING)!, { payload: { changes: openingChanges } }).then((o) => accepted(o) && setOpenEdit((now) => withoutSent(now, sent)));
  };
  const putCarry = (key: string, patch: Carry) => setCarry((e) => ({ ...e, [key]: { ...e[key], ...patch } }));

  // What was typed before a redraft; a line already in the draft on screen is not offered again.
  const claimed = new Set<number>();
  const earlierRows: EarlierLine[] = (st.earlier?.rows ?? []).flatMap((e) => {
    const detail = [e.amount !== null ? amountText(e.amount) : e.added ? UNKNOWN : null, e.expected_on ? day(e.expected_on) : null].filter(Boolean).join(' · ');
    const line = { id: `${e.added ? 'added' : 'change'}-${e.key}`, label: e.label, why: e.why };
    if (e.added) {
      // One line on screen stands for one typed line, so lines that share a name are each still offered.
      const same = added.findIndex((a, n) => !claimed.has(n) && a.direction === e.direction && a.what.trim() === e.label && a.expected_on === (e.expected_on ?? '') && sameAmount(a.unknown ? null : a.amount, e.amount));
      if (same >= 0) claimed.add(same);
      if (!e.direction || same >= 0) return [];
      const direction = e.direction;
      return [{ ...line, detail: `${direction === 'out' ? 'Money out' : 'Money in'} · ${detail}`, held: added.length >= addedLimit ? 'This forecast holds no more rows.' : undefined,
        use: () => editAdded([...added, { id: crypto.randomUUID(), book_key: e.book_key ?? undefined, key: null, direction, what: e.label, amount: e.amount ?? '', unknown: e.amount === null, expected_on: e.expected_on ?? '', why: e.why }]) }];
    }
    const now = rows.find((x) => x.i.key === e.key);
    if (now && (e.amount === null || sameAmount(now.amount, e.amount)) && (e.expected_on === null || now.date === e.expected_on)) return [];
    return [{ ...line, detail, use: e.usable && now ? () => put(e.key, { ...(e.amount !== null ? { amount: e.amount } : {}), ...(e.expected_on ? { expected_on: e.expected_on } : {}), why: e.why }) : undefined }];
  });
  const earlierOpenings: EarlierLine[] = (st.earlier?.openings ?? []).flatMap((e) => {
    const now = orows.find((x) => x.o.account === e.account);
    if (now && sameAmount(now.amount, e.amount)) return [];
    return [{ id: e.account, label: e.label, why: e.why, detail: amountText(e.amount), use: e.usable && now ? () => putOpen(e.account, { amount: e.amount ?? '', why: e.why }) : undefined }];
  });

  const working = (title: string, steps: Parameters<typeof Steps>[0]['steps']) => (
    <>
      <Steps label={title} steps={steps} />
      <Foot>Chidi reads and checks. Nothing is needed from you until it has finished.</Foot>
    </>
  );

  const stopped = st.not_worked_out ? <Fact tone="held" lead={<strong>{st.not_worked_out}</strong>} mark="!" /> : null;
  const keptAside = (title: string, list: { key: string; words: string }[]) =>
    list.length > 0 && (
      <Fact tone="held" lead={<strong>{title}</strong>} mark="!">
        <span className="fls-aside">{list.map((x) => x.words).join('; ')}</span>
      </Fact>
    );

  return (
    <div className="wr-actions fls">
        {station === 'inputs' && (
          <StationLayout
            id="station-inputs"
            label="Money in and out"
            title={chidi(phone ? 'Chidi’s read of money in and out' : 'Chidi’s read of money in and out · check it', !st.investigated)}
            badge={<Tag tone={st.investigated ? 'neutral' : 'agent'} pulse={!st.investigated}>{st.investigated ? 'Draft' : 'WORKING'}</Tag>}
            work={
              !st.investigated || !inp ? (
                working('What Chidi is reading', [{ text: 'Reading the receivables and payables', state: 'Working' }, { text: 'Placing each item in its month', state: 'Not yet' }, { text: 'Listing what is not known', state: 'Not yet' }])
              ) : (
                <>
                  {returned && st.review && (
                    <Fact tone="held" lead={<strong>The reviewer sent the forecast back</strong>} mark="!">
                      <span className="fls-aside">“{st.review.note || 'No reason given.'}” · {st.review.by}, {dayOf(st.review.at)}</span>
                    </Fact>
                  )}
                  <BooksMoved st={st} />
                  {stopped}
                  <Handover lead={`${prep}, here is what Chidi found for ${st.header.period ?? 'the period'}.`}>
                    {st.basis ? `${st.basis} ` : ''}Chidi read the sources and placed each item. Amounts it could not read stay unknown, not zero. Check it, then save the inputs.
                  </Handover>
                  <ColHead title="What is coming in and going out" note={`${plural(rows.length + added.length, 'item', 'items')} · ${inp.currency}`} />
                  <Figures
                    label="Money in and out"
                    head={['Group', 'Items', 'Unknown', 'Known total']}
                    rows={groups.map(([name, g]) => (name === 'Customer money owed' && g.count === 0 && owedInBooks ? [name, 'None placed', '—', 'See the books below'] : [name, g.count, g.unknown, amountText(g.total)]))}
                  />
                  {live.outflow.count === 0 && inp.outflows === 'unknown' && <Fact tone="held" lead={<strong>{NO_PAYMENTS}</strong>} />}
                  {st.asks.map((ask) => (
                    <Fact key={ask} tone="held" lead={<strong>{ask}</strong>} mark="!" />
                  ))}
                  <ColHead title="Items" note="Change anything · each change needs a reason" />
                  {rows.map((x) => {
                    const { i } = x;
                    const changed = x.amountChanged || x.dateChanged;
                    const was = [x.amountChanged ? amountText(x.baseAmount) : null, x.dateChanged ? day(x.baseDate) : null].filter(Boolean).join(' · ');
                    return (
                      <FieldRow
                        key={i.key}
                        label={i.label}
                        agent="Chidi"
                        whyHeading="why this amount."
                        changed={changed ? { was } : null}
                        note={x.note}
                        why={`${KIND[i.kind] ?? i.kind}${i.owner ? ` from ${i.owner}` : ''}. ${i.amount === null && !x.amountChanged ? 'The source gives no amount, so it stays unknown and is left out of the totals.' : 'The amount is as the source gives it unless you change it.'}${i.original_due ? ` It was due ${day(i.original_due)}.` : ''}${i.uncertainty ? ` ${i.uncertainty}` : ''}`}
                      >
                        <MoneyBox maxDecimals={boxDecimals} error={decimalsError(x.amount, places)} currency={inp.currency} label={`${i.label}, amount`} value={x.amount} onChange={(v) => put(i.key, { amount: v })} readOnly={closed} placeholder={UNKNOWN} />
                        <RowDate label={`${i.label}, expected date`} value={x.date} onChange={(v) => put(i.key, { expected_on: v })} readOnly={closed} />
                        <span className="fls-aside">{[KIND[i.kind] ?? i.kind, i.owner].filter(Boolean).join(' · ')}</span>
                        {changed && <RowInput label={`${i.label}, your reason`} value={x.why} maxLength={WHY_LIMIT} onChange={(v) => put(i.key, { why: v })} readOnly={closed} />}
                      </FieldRow>
                    );
                  })}
                  <AddedRows currency={inp.currency} places={places} notes={merged?.notes ?? {}} limit={addedLimit} rows={added} months={inp.months} readOnly={closed} onChange={editAdded} />
                  {keptAside('No longer in this forecast, so not saved', goneRows)}
                  {keptAside('Changed by someone else', Object.entries(merged?.notes ?? {}).filter(([id]) => id.startsWith('removed:')).map(([key, words]) => ({ key, words })))}
                  <BooksOwed items={books} amountText={amountText} full={added.length >= addedLimit} readOnly={closed} onAdd={addFromBooks} />
                  <EarlierTyped lines={earlierRows} readOnly={closed} />
                  {inp.omissions.some((o) => !o.startsWith(NO_PAYMENTS)) && (
                    <Fact tone="held" lead={<strong>Left out on purpose</strong>}>
                      <span className="fls-aside">{inp.omissions.filter((o) => !o.startsWith(NO_PAYMENTS)).join(' ')}</span>
                    </Fact>
                  )}
                  <Foot>Chidi reads and places; you change what is wrong, with a reason. The source stays as given and your change is kept beside it.</Foot>
                </>
              )
            }
            receipt={
              <Receipt
                title="Inputs · updates as you change"
                lines={inp ? lines(['Money in, known', amountText(liveIn)], ['Money out, known', amountText(liveOut), live.outflow.count === 0 && inp.outflows === 'unknown' ? NO_PAYMENTS : undefined], ['Net, known', amountText(liveNet), 'Before the unknown amounts'], ['Unknown amounts', live.receivable.unknown + live.other.unknown + live.outflow.unknown], ['Changed', rows.filter((x) => x.amountChanged || x.dateChanged).length], ['Added', added.length]) : []}
                card={phone}
                action={act(SAVE_INPUTS, 'Save the inputs', 'primary', inputsHeld, saveInputs)}
                note={st.inputs_saved ? `Saved by ${st.inputs_saved.by} on ${when(st.inputs_saved.at)}.` : 'Records you and the time. Saves a new version of the inputs. No cash moves and nothing is approved. Opening cash comes next.'}
                reference={reference}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'opening' && (
          <StationLayout
            id="station-opening"
            label="Opening cash"
            title={chidi(phone ? 'Chidi’s opening cash' : 'Chidi’s opening cash · check it', false)}
            badge={<Tag tone="neutral">Draft</Tag>}
            work={
              <>
                <BooksMoved st={st} />
                {stopped}
                <Handover lead="Here is the cash the forecast starts from.">Each account’s balance is as the source gives it, on the day it was observed. Change a balance if it is wrong, with a reason.</Handover>
                <ColHead title="Accounts" note={inp ? plural(inp.openings.length, 'account', 'accounts') : ''} />
                {orows.map((x) => (
                  <FieldRow
                    key={x.o.account}
                    label={x.o.label}
                    agent="Chidi"
                    whyHeading="why this balance."
                    changed={x.changed ? { was: amountText(x.baseAmount) } : null}
                    note={x.note}
                    why={`${st.basis ? `The closing balance at ${day(addDays(x.o.observed_on, -1))} in the books Chidi read` : `The balance observed on ${day(x.o.observed_on)}, as the source gives it`} unless you change it. Chidi does not estimate balances.`}
                  >
                    <MoneyBox allowNegative maxDecimals={boxDecimals} error={decimalsError(x.amount, places)} currency={inp?.currency} label={`${x.o.label}, balance`} value={x.amount} onChange={(v) => putOpen(x.o.account, { amount: v })} readOnly={closed} placeholder={UNKNOWN} />
                    <span className="fls-aside">{st.basis ? `At close of ${day(addDays(x.o.observed_on, -1))}` : `Observed ${day(x.o.observed_on)}`}</span>
                    {x.changed && <RowInput label={`${x.o.label}, your reason`} value={x.why} maxLength={WHY_LIMIT} onChange={(v) => putOpen(x.o.account, { why: v })} readOnly={closed} />}
                  </FieldRow>
                ))}
                <EarlierTyped lines={earlierOpenings} readOnly={closed} />
                {keptAside('No longer in this forecast, so not saved', goneOpenings)}
                <FieldRow label="Currency scope" bare agent="Chidi" whyHeading="why I leave this to you." why="Whether balances in other currencies are in or out of this forecast is a PSL decision. Chidi does not choose it.">
                  <RowText label="Currency scope">
                    <strong>{inp?.currency ?? UNKNOWN} only</strong> <span className="fls-aside">Other currencies are left out until PSL sets the scope.</span>
                  </RowText>
                  <span className="st-note">{PSL_TO_CONFIRM}</span>
                </FieldRow>
                <Foot>Chidi reads the balances; it does not move or estimate cash.</Foot>
              </>
            }
            receipt={
              <Receipt
                title="Opening cash · updates as you change"
                lines={lines(['Opening cash', amountText(openingTotal), inp ? plural(inp.openings.length, 'account', 'accounts') : undefined], ['Changed', orows.filter((x) => x.changed).length], ['Currency', inp?.currency ?? UNKNOWN, 'Other currencies: PSL to confirm'])}
                card={phone}
                action={act(SAVE_OPENING, 'Save the opening cash', 'primary', openingHeld, saveOpening)}
                note={st.opening_saved ? `Saved by ${st.opening_saved.by} on ${when(st.opening_saved.at)}.` : 'Records you and the time. The forecast is then worked out.'}
                reference={reference}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'review' && (
          <ReviewStation
            st={st}
            months={months}
            phone={phone}
            reference={reference}
            toConfirm={toConfirm}
            prep={prep}
            decide={
              f && f.review_roles.length > 0 && byId(FC.review)
                ? (() => {
                    const command = byId(FC.review)!;
                    const roleNow = f.review_roles.length === 1 ? f.review_roles[0] : role;
                    const held = reviewHeld({ role: roleNow, evidence: chosen, note });
                    const provisional = st.provisional;
                    const allowed = (verdict: 'approve' | 'return' | 'reject') =>
                      Array.isArray(st.decisions?.[verdict]) && st.decisions[verdict].some(r => f.review_roles.some(role => role === r) && (!roleNow || r === roleNow));
                    // Approving again signs what is listed as not in now, so the list on screen goes with it.
                    const seen = st.approve_again ? { gaps_shown: st.not_in.map((g) => g.key) } : {};
                    const go = (verdict: string) => void send.run(command, { ...reviewInputs({ role: roleNow, verdict, evidence: chosen, note }, false), ...(verdict === 'approve' ? seen : {}) }).then((o) => o === 'sent' && decide({ chosen: '', note: '' }));
                    return {
                      form: (
                        <section className="fls-decide" aria-label="Your decision">
                          {f.review_roles.length > 1 && <Select label="Role" placeholder="Choose your role" options={f.review_roles.map((x) => ({ value: x, label: x }))} value={role || undefined} onChange={setRole} />}
                          {evidence.status === 'ready' && evidence.choices.length > 0 ? <Select label="Another record (optional)" placeholder="Choose a record" options={evidence.choices.map((c) => ({ value: String(c.id), label: c.label }))} value={chosen || undefined} onChange={setChosen} /> : null}
                          <p className="st-foot">The forecast’s own calculation is kept as the record for this decision.</p>
                          {movedUnder && <p className="st-foot">The forecast was worked out again while you were typing. Check the figures before you decide.</p>}
                          <TextArea label="Reason, needed for every decision" limit={NOTE_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
                        </section>
                      ),
                      approve: allowed('approve') && st.stage !== 'rework' ? act(FC.review, st.approve_again ? (provisional ? 'Approve again as provisional' : 'Approve again') : provisional ? 'Approve as provisional' : 'Approve the forecast', 'primary', plainHold(st.hold) ?? held, () => go('approve')) : undefined,
                      back: allowed('return') ? act(FC.review, `Return to ${prep}`, 'secondary', held, () => go('return')) : undefined,
                      reject: allowed('reject') ? act(FC.review, 'Reject the forecast', 'secondary', held, () => go('reject')) : undefined,
                    };
                  })()
                : null
            }
            st_f={f}
          />
        )}
        {station === 'versions' && (
          <StationLayout
            id="station-versions"
            label="Internal and group versions"
            title={plain('Internal and group versions')}
            badge={approved && !st.approve_again ? st.provisional ? <Tag tone="waiting">APPROVED · PROVISIONAL</Tag> : <Tag tone="done">APPROVED</Tag> : <Tag tone="waiting">WAITING</Tag>}
            work={
              <>
                <Handover lead={approved ? `${st.review!.by} approved the forecast on ${when(st.review!.at)}.` : 'The forecast has not been approved yet.'}>
                  {st.audience === 'group' ? 'This is the group’s version.' : 'The internal version goes to its reviewers; the group sees only the rows and fields chosen below.'}
                </Handover>
                <ColHead title={groupWork ? 'Group version' : 'Internal version'} note={`${st.receipts} delivery ${st.receipts === 1 ? 'receipt' : 'receipts'}`} />
                {st.provisional && approved && !st.approve_again && (
                  <>
                    <Fact tone="held" lead={<strong>Provisional</strong>} mark="!"><span className="fls-aside">The version that is sent says so and lists what is not in.</span></Fact>
                    <div className="fls-add"><NotIn items={st.not_in} /></div>
                  </>
                )}
                {st.approve_again && <Fact tone="held" lead={<strong>{st.approve_again}</strong>} mark="!" />}
                {st.internal_waits && <Fact tone="held" lead={<strong>{st.internal_waits}</strong>} mark="!" />}
                {st.release.configured && st.release.hold && <Fact tone="held" lead={<strong>{st.release.hold}</strong>} mark="!" />}
                {!groupWork && <>
                <FieldRow label="Release approval" bare agent="Chidi" whyHeading="why this is a person’s decision." why="Sending the forecast out is approved by the person Setup names. Chidi sends nothing; the factory sends it and checks each receipt.">
                  {st.release.configured ? (
                    <RowText label="Release approval">
                      <strong>{st.release.for_this_forecast && st.release.done ? `Approved by ${st.release.done.by}` : st.release.done ? 'Approved for an earlier calculation' : 'Not approved yet'}</strong>{' '}
                      <span className="fls-aside">{st.release.done ? when(st.release.done.at) : st.release.approvers.length > 0 ? `Release approval: ${st.release.approvers.join(', ')}` : 'No one is named to approve the release yet'}</span>
                    </RowText>
                  ) : (
                    <RowText label="Release approval">
                      <strong>{st.release.hold ?? ''}</strong>
                    </RowText>
                  )}
                  {!st.release.configured && st.audience !== 'group' && <span className="st-note">{PSL_TO_CONFIRM}</span>}
                </FieldRow>
                <FieldRow label="Internal version" bare>
                  <RowText label="Internal version">
                    <strong>{st.receipts > 0 ? 'Sent, receipts on file' : st.release.for_this_forecast ? 'Approved, not yet sent' : 'Not released'}</strong> <span className="fls-aside">{st.receipts > 0 ? `${plural(st.receipts, 'receipt', 'receipts')} on file` : 'No delivery receipt yet'}</span>
                  </RowText>
                </FieldRow>
                </>}
                <FieldRow label="Group version" bare agent="Chidi" whyHeading="why this is held." why="The group sees only what the disclosure chooses and the group reviewer approves. The recipients and fields come from Setup.">
                  <RowText label="Group version">
                    <strong>{groupStatus}</strong> <span className="fls-aside">{st.recipients.length > 0 ? `To ${st.recipients.join(', ')}` : 'Recipients not set'}</span>
                  </RowText>
                  {st.recipients.length === 0 && <span className="st-note">{PSL_TO_CONFIRM}</span>}
                </FieldRow>
                {f && byId(FC.disclosure) && f.disclosure && (
                  <DisclosureForm key={JSON.stringify([f.disclosure.configuration_id, f.disclosure.selected_rows, f.disclosure.selected_fields, f.disclosure.selected_metadata])} forecast={f} send={send} command={byId(FC.disclosure)!} />
                )}
                {f && byId(FC.groupReview) && f.review_roles.length > 0 && <ReviewForm key={f.run_id} send={send} command={byId(FC.groupReview)!} roles={f.review_roles} decisions={f.decisions} group evidence={evidence} />}
                <Foot>Chidi drafts what the group would see; people approve it. Nothing goes to the group until its reviewer approves.</Foot>
              </>
            }
            receipt={
              <Receipt
                title="Versions"
                lines={lines(['Forecast', st.approve_again ? 'Cannot be sent yet' : approved ? (st.provisional ? 'Approved as provisional' : 'Approved') : 'Not approved'], [groupWork ? 'Group release' : 'Internal release', groupWork ? groupStatus : st.release.for_this_forecast ? 'Approved' : st.release.configured ? 'Not approved' : PSL_TO_CONFIRM], [groupWork ? 'Group delivery receipts' : 'Internal delivery receipts', st.receipts])}
                card={phone}
                action={groupWork || !approved || (st.release.done && st.release.for_this_forecast) ? undefined : act(RELEASE, 'Approve the internal release', 'primary', !st.release.configured ? (st.release.hold ?? 'Setup names no approver.') : st.review?.verdict !== 'approve' ? 'The forecast reviewer has not approved the forecast yet.' : !st.release.can_release ? `Only ${st.release.approvers.length > 0 ? st.release.approvers.join(', ') : 'the approver Setup names'} can approve the release.` : null, () => void send.run(byId(RELEASE)!, { payload: {} }))}
                note={groupWork ? 'Delivery receipts belong to this group version.' : st.release.configured ? 'Records you and the time. The factory sends it and checks each receipt. Chidi sends nothing.' : 'Nothing is sent until Setup names who approves the release. The rest of the forecast is not held.'}
                reference={reference}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'actuals' && (
          <StationLayout
            id="station-actuals"
            label="Record the actuals"
            title={plain('Record the actuals')}
            work={
              f && showsActuals(f) ? (
                <>
                  <Handover lead="Match what happened to what was forecast.">Record the month’s actuals from the records, then match each to its forecast item.</Handover>
                  <ActualsForms forecast={f} workId={ctx.workId} readback={r} send={send} commands={commands} />
                </>
              ) : (
                <Fact lead={<strong>No month is open for actuals</strong>}>
                  <span className="fls-aside">{st.can_actuals ? 'Actuals open once the forecast is released.' : 'You can’t record actuals on this forecast.'}</span>
                </Fact>
              )
            }
            receipt={<Receipt title="Actuals" lines={lines(['Months', months.length])} card={phone} note="Each form on this page records its own step." reference={reference} />}
          />
        )}
        {station === 'roll' && (
          <StationLayout
            id="station-roll"
            label="Roll forward"
            title={plain(phone ? 'Roll forward' : 'The roll to the next period · change anything')}
            badge={st.roll.done ? <Tag tone="done">RECORDED</Tag> : <Tag tone="neutral">Draft</Tag>}
            work={
              <>
                <Handover lead={`${plural(st.unsettled.length, 'item is', 'items are')} not settled.`}>You set the new dates, with a reason. Nothing is cancelled and the original dates are kept in the history.</Handover>
                <ColHead title="Unresolved items" note="Original dates are kept" />
                {st.unsettled.length === 0 && <Fact lead={<strong>Nothing is carried</strong>} />}
                {st.unsettled.map((u) => {
                  const c = (rolled ? undefined : carry[u.key]) ?? {};
                  const saved = u.carry;
                  const on = c.on ?? saved !== null;
                  const date = c.date ?? saved?.new_date ?? '';
                  const open = u.residual !== null;
                  return (
                    <FieldRow
                      key={u.key}
                      label={u.label}
                      agent="Chidi"
                      whyHeading="why this date?"
                      changed={on && date ? { was: day(u.expected_on) } : null}
                      why={open ? `${KIND[u.kind] ?? u.kind}, still owed after ${day(u.expected_on)}. Chidi can’t set new dates; you do, with a reason.` : 'The amount is not known, so it stays unknown and is not rolled.'}
                    >
                      <RowText label={`${u.label}, still owed`}>
                        <strong>{amountText(u.residual)}</strong> <span className="fls-aside">{open ? (u.rolled > 0 ? `Rolled ${plural(u.rolled, 'time', 'times')}` : 'Not rolled yet') : 'Stays unknown until the bank data is in'}</span>
                      </RowText>
                      {open && (
                        <>
                          <Checkbox label="Carry forward" checked={on} onChange={(e) => putCarry(u.key, { on: e.target.checked, label: u.label })} disabled={!st.roll.can_roll || st.roll.done !== null} />
                          {on && <RowDate label={`${u.label}, new date`} value={date} onChange={(v) => putCarry(u.key, { date: v, label: u.label })} readOnly={!st.roll.can_roll || rolled} error={rolled ? undefined : outsidePeriod(date)} unavailable={(iso) => outsidePeriod(iso)} keepTyped />}
                          {on && <RowInput label={`${u.label}, your reason`} value={c.why ?? saved?.why ?? ''} maxLength={WHY_LIMIT} onChange={(v) => putCarry(u.key, { why: v, label: u.label })} readOnly={!st.roll.can_roll || st.roll.done !== null} />}
                        </>
                      )}
                    </FieldRow>
                  );
                })}
                <ColHead title="The horizon" note="Yours to choose" />
                <FieldRow label="New start" agent="Chidi" whyHeading="why this start." why="The day after the last week of this forecast. Change it if the next period starts on another day.">
                  <RowDate label="New forecast start" value={newStart} onChange={setStart} readOnly={!st.roll.can_roll || st.roll.done !== null} />
                </FieldRow>
                <FieldRow label="New horizon">
                  <span className="fls-horizon">
                    <RowInput label="New horizon, weeks" inputMode="numeric" value={newWeeks} maxLength={2} onChange={setHorizon} readOnly={!st.roll.can_roll || rolled} />
                    <span>weeks, from {newStart ? longDay(newStart) : UNKNOWN}</span>
                  </span>
                </FieldRow>
                {keptAside(rolled ? 'The roll was recorded without what you had typed' : 'No longer owed, so not carried', uncarried)}
                {st.approve_again && <Fact tone="held" lead={<strong>{st.approve_again}</strong>} mark="!" />}
                {st.roll.hold && <Fact tone="held" lead={<strong>{st.roll.hold}</strong>} mark="!" />}
                {st.roll.new_version && <Fact tone="held" lead={<strong>The new version waits</strong>} mark="!"><span className="fls-aside">{st.roll.new_version}</span></Fact>}
                {st.internal_waits && <Fact tone="held" lead={<strong>The roll comes after the release</strong>} mark="!"><span className="fls-aside">{st.internal_waits}</span></Fact>}
                {!st.release.configured && st.audience !== 'group' && <Fact tone="held" lead={<strong>{PSL_TO_CONFIRM}</strong>}><span className="fls-aside">The roll comes after the release, and Setup names no approver for it yet.</span></Fact>}
                <Foot>The Finance Lead reviews whether each item is still valid. Old dates and the earlier forecast stay in the history.</Foot>
              </>
            }
            receipt={
              <Receipt
                title="Roll · updates as you change"
                lines={lines(['Rolled', plural(rollRows.filter((r) => r.on).length, 'item', 'items'), known(rollRows.filter((r) => r.on).map((r) => r.u.residual)) !== null ? amountText(known(rollRows.filter((r) => r.on).map((r) => r.u.residual))) : undefined], ['Not rolled', plural(rollRows.filter((r) => !r.on).length, 'item', 'items')], ['Horizon', `${newWeeks || '?'} weeks`, `from ${day(newStart || null)}`])}
                card={phone}
                action={st.roll.done ? undefined : act(ROLL, 'Roll the items', 'primary', rollHeld, () => { const sent = carry; void send.run(byId(ROLL)!, { payload: { start: newStart, weeks: Number(newWeeks), items: rollRows.filter((r) => r.on).map((r) => ({ key: r.u.key, new_date: r.date, why: r.why.trim() })) } }).then((o) => accepted(o) && setCarry((now) => withoutSent(now, sent))); })}
                note={st.roll.done ? `Recorded by ${st.roll.done.by} on ${when(st.roll.done.at)}.` : 'Records you and the time. Nothing is cancelled.'}
                reference={reference}
              />
            }
          />
        )}
        {f && f.jobs.length > 0 && (f.jobs.some((job) => job.status === 'held' || job.can_retry || job.can_operate) || observableJobs(f).length > 0) && (
          <RecoveryForms forecast={f} send={send} commands={commands} />
        )}
        {records.drawer}
    </div>
  );
}

type Decide = { form: React.ReactNode; approve?: PrimaryAction; back?: PrimaryAction; reject?: PrimaryAction } | null;

function ReviewStation({ st, months, phone, reference, toConfirm, prep, decide, st_f }: { st: Readback['st']; months: ReturnType<typeof monthsOf>; phone: boolean; reference: React.ReactNode; toConfirm: { what: string; state: string }[]; prep: string; decide: Decide; st_f: Readback['forecast'] }) {
  const amountText = displayMoney(st.inputs?.currency);
  const stopped = st.not_worked_out;
  const calculating = !stopped && (st.stage === 'calculate' || st.stage === 'source');
  const approved = approvalCurrent(st);
  // The plot is shared between cash in hand above the zero line and overdrawn cash below it, on one scale.
  const closings = st.weeks.map((w) => Number(w.closing ?? 0));
  const above = Math.max(0, ...closings);
  const below = Math.max(0, ...closings.map((c) => -c));
  const upShare = above + below > 0 ? (above / (above + below)) * 100 : 100;
  const share = (value: number, of: number) => `${of > 0 ? Math.round((value / of) * 100) : 0}%`;
  const overdrawn = st.weeks.filter((w) => w.closing !== null && Number(w.closing) < 0).map((w) => w.week);
  const overdrawnWords = overdrawn.length === 0 ? '' : `Overdrawn: ${overdrawn.length === 1 ? 'week' : 'weeks'} ${[overdrawn.slice(0, -1).join(', '), overdrawn.at(-1)].filter(Boolean).join(' and ')}.`;
  const chain: ChainRow[] = [
    { key: 'prep', mark: st.inputs_saved ? 'done' : 'next', who: <>Prepared by · {prep}</>, what: st.inputs_saved ? `Inputs saved · ${when(st.inputs_saved.at)}` : 'Not checked yet' },
    { key: 'rev', mark: approved && !st.approve_again ? 'done' : decide ? 'you' : 'next', who: <>Reviewer of the forecast{decide ? ' · you' : ''}</>, what: approved ? `Approved · ${st.review?.by}, ${dayOf(st.review!.at)}` : decide ? 'Your review is needed' : 'Waiting for the reviewer' },
    { key: 'rel', mark: 'next', who: 'Release approval', what: st.release.configured ? `${st.release.approvers.length > 0 ? st.release.approvers.join(', ') : 'The approver'} releases the internal version` : st.release.hold ?? '' },
  ];
  return (
    <StationLayout
      id="station-review"
      label="Review the forecast"
      title={plain(phone ? 'The cash forecast' : 'What you are reviewing · the cash forecast')}
      badge={stopped ? <Tag tone="waiting">HELD</Tag> : calculating ? <Tag tone="agent" pulse>CALCULATING</Tag> : st.provisional ? <Tag tone="waiting">PROVISIONAL</Tag> : approved ? <Tag tone="done">APPROVED</Tag> : undefined}
      work={
        stopped && (st.stage === 'calculate' || st.stage === 'source') ? (
          <>
            <Fact tone="held" lead={<strong>{stopped}</strong>} mark="!" />
            <Foot>The review opens once this is put right.</Foot>
          </>
        ) : calculating ? (
          <>
            <Steps label="What the factory is doing" steps={[{ text: 'Placing each item in its month', state: 'Done' }, { text: 'Working out each month’s closing cash', detail: st.method === 'confirmed' ? 'With the calculation chain in Setup' : `Calculation chain: ${PSL_TO_CONFIRM}`, state: 'Working' }, { text: 'Finding the lowest month', state: 'Not yet' }]} />
            <Foot>You can leave this page. The forecast reviewer is told when it is ready.</Foot>
          </>
        ) : (
          <>
            <Handover lead={st.inputs_saved ? `${prep} saved the inputs and Chidi worked out the forecast.` : 'Not checked yet: the inputs have not been saved. Chidi worked out the forecast.'}>
              {st.basis ? `${st.basis} ` : ''}Chidi explains the calculation; the factory does it. Unknown amounts are left out of the totals and listed.</Handover>
            <BooksMoved st={st} />
            {(stopped || (st.hold && !redraftPage(st))) && <Fact tone="held" lead={<strong>{stopped || plainHold(st.hold)}</strong>} mark="!" />}
            {st.approve_again && <Fact tone="held" lead={<strong>{st.approve_again}</strong>} mark="!" />}
            {st.provisional && (!approved || st.approve_again) && !st.hold && (
              <Fact tone="held" lead={<strong>Some things are not in yet</strong>} mark="!"><span className="fls-aside">Approving signs this forecast as provisional, with the list below.</span></Fact>
            )}
            {st.not_in.length > 0 && <div className="fls-add"><NotIn items={st.not_in} /></div>}
            <ColHead title="Closing cash by week" note={st.weeks.length > 0 ? `${st.inputs?.currency ?? UNKNOWN} · ${plural(st.weeks.length, 'week', 'weeks')} from ${day(st.weeks[0].from)}` : `${st.inputs?.currency ?? UNKNOWN} · read only`} />
            {st.weeks.length > 0 && (
              <>
                <div className="fls-chart" role="img" aria-label={`Weekly closing cash. Lowest: ${st.lowest_week ? `week ${st.lowest_week.week}, ${amountText(st.lowest_week.closing)}` : UNKNOWN}${overdrawnWords ? `. ${overdrawnWords}` : ''}`}>
                  {st.weeks.map((w) => (
                    <div key={w.week} className="fls-chart__bar" data-low={st.lowest_week?.week === w.week} data-unknown={w.closing === null}>
                      <div className="fls-chart__plot">
                        <div className="fls-chart__up" style={{ height: `${upShare}%` }}>
                          {w.closing !== null && Number(w.closing) >= 0 && <div className="fls-chart__fill" style={{ height: share(Number(w.closing), above) }} />}
                        </div>
                        <div className="fls-chart__down" style={{ height: `${100 - upShare}%` }}>
                          {w.closing !== null && Number(w.closing) < 0 && <div className="fls-chart__fill" data-over="true" style={{ height: share(-Number(w.closing), below) }} />}
                        </div>
                      </div>
                      <span>{w.week}</span>
                    </div>
                  ))}
                </div>
                <Foot>
                  Week 1 starts {day(st.weeks[0].from)}. Weeks and months include verified actuals and the remaining expected amounts. {st.weeks.some((w) => w.closing === null) ? 'A week that cannot be known yet is left blank, and so is every week after it.' : 'Every week is known.'} {overdrawnWords && `${overdrawnWords} These are drawn below the zero line.`}
                </Foot>
              </>
            )}
            <Figures stack label="The months" head={['Month', 'Opening', 'In', 'Out', 'Closing']} rows={months.map((m) => [monthWord(m.month), amountText(m.opening), amountText(m.inflow), amountText(m.outflow), amountText(m.closing)])} />
            {st.asks.map((ask) => (
              <Fact key={ask} tone="held" lead={<strong>{ask}</strong>} mark="!" />
            ))}
            <FieldRow label="Lowest week" agent="Chidi" whyHeading="why this week." why="The week with the smallest closing cash among the weeks that have a known closing figure.">
              <RowText label="Lowest week">
                <strong>{st.lowest_week ? `Week ${st.lowest_week.week}` : UNKNOWN}</strong> <span className="fls-aside">{st.lowest_week ? `Closing ${amountText(st.lowest_week.closing)}` : ''}</span>
              </RowText>
            </FieldRow>
            {st.changes > 0 && (
              <Fact tone="held" lead={<strong>{plural(st.changes, 'change', 'changes')} saved by Finance</strong>} mark="!">
                <span className="fls-aside">The calculation includes Finance’s saved changes. The first two stations show the original values and reasons.</span>
              </Fact>
            )}
            {st.unsettled.length > 0 && (
              <FieldRow label="Still owed after its month" agent="Chidi" whyHeading="what is carried." why="These items had an amount still owed, or unknown, after their expected date.">
                <RowText label="Still owed">
                  <strong>{plural(st.unsettled.length, 'item', 'items')}</strong> <span className="fls-aside">{st.unsettled.map((u) => u.label).join(', ')}</span>
                </RowText>
              </FieldRow>
            )}
            <FieldRow label="Calculation" bare>
              <RowText label="Calculation">
                <strong>{st.method === 'confirmed' ? 'Opening cash + money in − money out' : 'Calculation chain not confirmed'}</strong>
              </RowText>
              <span className="st-note">{st.method === 'confirmed' ? 'Set in Setup' : PSL_TO_CONFIRM}</span>
            </FieldRow>
            {decide?.form}
            {!decide && st_f === null && <Foot>The forecast’s review controls are not shown to you.</Foot>}
            <Foot>Chidi explains; the factory calculates; you decide.</Foot>
          </>
        )
      }
      receipt={
        <Receipt
          title="Review · the cash forecast"
          lines={lines(['Opening cash', amountText(st.opening_cost)], ['Closing cash', amountText(st.closing)], ['Lowest week', st.lowest_week ? `Week ${st.lowest_week.week}` : UNKNOWN, st.lowest_week ? amountText(st.lowest_week.closing) : undefined], ...(st.approve_by ? [['Approve by', longDay(st.approve_by)] as [string, string]] : []))}
          card={phone}
          action={decide?.approve}
          more={[decide?.back, decide?.reject].filter((a): a is PrimaryAction => !!a)}
          note={decide ? 'Records you and the time. Returning goes to the preparer with your reason.' : st.approve_again ? 'The forecast is approved, and cannot be sent yet.' : approved ? (st.provisional ? 'Approved as provisional. When something listed arrives, save it and approve the updated forecast.' : 'The forecast is approved.') : 'Only the forecast reviewer decides this. This page changes nothing for you.'}
          reference={reference}
        >
          <ToConfirm items={toConfirm} />
          <Chain rows={chain} />
        </Receipt>
      }
    />
  );
}
