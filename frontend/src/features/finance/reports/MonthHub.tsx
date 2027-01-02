'use client';

// The monthly reports page as the hub for the Finance station lines (design/canvas/finance-lines FL1 boards, 17 Dec 2026).
// What Chidi read from the books, the four inputs and the four reports of the month, each with a plain state and ONE action.
// The server decides every state and every action (apps/finance/month_hub.py); this only draws them. An action opens the line's
// work page, starts the line for the month, reminds the person who can act, opens a report, or says where a missing record is added.
import { destination } from '@/shell/destination';
import { mappingReview, type MappingReview } from '../mappingReview';
import { MappingView } from './MappingView';
import { ApiError } from '@/api/errors';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { Button, buttonClass, Callout, FileUpload, type FileState, Icon, Panel, RadioGroup, Tag, type TagTone, useToastWhen } from '@/components';

import type { Change } from './seen';
import { coordinate, draftWithBooks, hubConfirm, hubPrepare, hubRedraw, hubRemind, hubSource, hubStart, errorText, type Kind, type Month } from './service';
import { NotIn } from './NotIn';
import './hub.css';

type Hub = NonNullable<Month['hub']>;
export type HubItem = Hub['inputs'][number];
type Tone = HubItem['tone'];

const TONES: Record<Tone, TagTone> = { positive: 'done', danger: 'person', warning: 'waiting', info: 'agent', neutral: 'neutral' };

function when(value: string) {
  if (typeof value !== 'string' || !Number.isFinite(Date.parse(value))) return 'time unavailable';
  const d = new Date(value);
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(d).replace(',', '');
}

const through = (day?: string) => day ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(day)) : 'the latest entry';

type Props = {
  scope: string; period: string; hub: Hub; monthName: string;
  onReport: (kind: HubItem['key'], edition: number) => void;
  onBooks: () => void; reload: () => void;
  /** Only the verified viewer's comparison for this workspace and month (seen.ts). */
  changes?: readonly Change[]; you?: string;
};

// What each report is built from, as the server's finance-month-hub/v1 setting names it; only to say which inputs are ready.
const BUILT_FROM: Partial<Record<HubItem['key'], HubItem['key'][]>> = { accounts: ['ledger'], units: ['ledger'] };

export function MonthHub({ scope, period, hub, monthName, onReport, onBooks, reload, changes = [], you }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState<{ text: string; problem: boolean }>();
  useToastWhen(notice && !notice.problem ? notice.text : null);
  async function begin(item: HubItem, source?: string) {
    const result = await hubStart(scope, period, item.key, source);
    const url = destination(result.url);
    if (!url) throw new Error('The work link is invalid.');
    reload();
    router.push(url);
  }
  // A file added here becomes the month's source; when it is then the only one, the line starts from it at once. When Chidi could not
  // read some rows of a register file, the page stays here so the person sees them on the card before starting.
  async function add(item: HubItem, file: File) {
    setBusy(item.key); setNotice(undefined);
    try {
      const added = await hubSource(scope, period, item.key, file);
      if (added.unread) {
        setNotice({ text: `Chidi read the file. ${added.unread} row${added.unread === 1 ? '' : 's'} could not be read; see the card.`, problem: false });
        setBusy(''); reload(); return true;
      }
      await begin(item, added.source);
      return true;
    } catch (e) { setNotice({ text: errorText(e), problem: true }); setBusy(''); return false; }
  }
  // The optional asset register is only added here; checking it asset by asset is its own press.
  async function addRegister(item: HubItem, file: File) {
    setBusy(item.key); setNotice(undefined);
    try {
      const added = await hubSource(scope, period, item.key, file);
      setNotice({ text: added.unread ? `Chidi read the file. ${added.unread} row${added.unread === 1 ? '' : 's'} could not be read.` : 'The asset register is added.', problem: false });
      reload();
      return true;
    } catch (e) { setNotice({ text: errorText(e), problem: true }); return false; } finally { setBusy(''); }
  }
  async function read(kind: Kind) {
    let run = await coordinate(scope, period, kind, true);
    // an approved report is left as signed: the server reads the books again for it only as a check of that version
    if (run.state === 'approved' && run.edition) run = await coordinate(scope, period, kind, true, String(run.edition));
    setNotice({ text: run.refresh_books ? 'Chidi is reading the books.' : run.message, problem: false });
    reload();
  }
  async function readBooks() {
    setBusy('books'); setNotice(undefined);
    try { await read('accounts'); } catch (e) { setNotice({ text: errorText(e), problem: true }); } finally { setBusy(''); }
  }
  async function act(item: HubItem, source?: string, reviewed?: MappingReview) {
    const action = item.action;
    if (!action || busy) return;
    if (action.kind === 'report') { onReport(item.key, action.report ?? 0); return; }
    setBusy(item.key); setNotice(undefined);
    try {
      if (action.kind === 'start') await begin(item, source);
      else if (action.kind === 'draft') {
        // the press only asks; the card shows Chidi preparing, and turns into the draft or the reason by itself
        await draftWithBooks(scope, period, item.key as Kind, item.pin ?? '');
        setNotice({ text: `Chidi is preparing the ${item.title.toLowerCase()}. You can leave this page.`, problem: false });
        reload();
      } else if (action.kind === 'read') await read(item.key as Kind);
      else if (action.kind === 'prepare') {
        await hubPrepare(scope, period, item.key);
        setNotice({ text: `Chidi drafted the ${item.title.toLowerCase()} records from the books.`, problem: false });
        reload();
      } else if (action.kind === 'redraw') {
        await hubRedraw(scope, period, item.key);
        setNotice({ text: 'The mapping is up to date. Check it, then confirm it.', problem: false });
        reload();
      } else if (action.kind === 'confirm') {
        const current = mappingReview(item.needs?.mapping);
        if (!reviewed || JSON.stringify(current) !== JSON.stringify(reviewed)) {
          setNotice({ text: 'Reload and review the account mapping before confirming.', problem: true });
          reload();
          return;
        }
        await hubConfirm(scope, period, item.key, reviewed);
        setNotice({ text: 'Account mapping confirmed.', problem: false });
        reload();
      } else if (action.kind === 'remind') {
        const result = await hubRemind(scope, period, item.key);
        setNotice({ text: 'Reminder sent to ' + result.sent.join(', ') + '.', problem: false });
        reload();
      }
    } catch (e) {
      if (action.kind === 'confirm' && e instanceof ApiError && e.status === 409) reload();
      setNotice({ text: errorText(e), problem: true });
    } finally { setBusy(''); }
  }
  const inputCard = (item: HubItem) => <Card key={item.key} item={item} fresh={fresh.has(item.key)} busy={busy === item.key} onAct={() => void act(item)}
    onRegister={file => addRegister(item, file)} onCheckRegister={source => void act({ ...item, action: { kind: 'start', label: '', url: null, enabled: true, why: null, report: null } }, source)} />;
  const all = [...hub.inputs, ...hub.reports];
  const needingAll = all.filter(i => i.needs && !i.work_id);
  const reviewing = all.find(i => i.review);
  const focus = needingAll.length > 0 || !!reviewing?.review;
  const waiting = hub.reports.find(r => r.state === 'waiting_inputs' && r.why);
  const fresh = new Set(changes.map(c => c.key));
  const layout = hub.changes.length > 0 || changes.length > 0;
  return <div className="mh">
    {notice?.problem && <Callout kind="problem">{notice.text}</Callout>}
    <div className={layout ? 'mh-layout' : undefined}>
    <div className="mh-main">
    {focus ? <>
    {/* the books panel is folded away here, so the way to read them again stays */}
    {hub.books?.can_read && <div><Button kind="secondary" busy={busy === 'books'} busyLabel="Working…" onClick={() => void readBooks()}>{hub.books.state === 'ready' ? 'Read the books again' : 'Read the books'}</Button></div>}
    <Glance inputCard={inputCard} hub={hub} shown={[...needingAll, reviewing]} busy={busy} onAct={item => void act(item)} onOpen={item => onReport(item.key, item.edition!)} /></> : <>
    {hub.books && <Panel head={<span className="mh-head">What Chidi read from {hub.books.provider}
        {hub.books.state === 'ready' && hub.books.checked_at && <Tag tone="done">Checked {when(hub.books.checked_at)}</Tag>}</span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      {hub.books.state === 'ready' ? <>
        <div className="mh-grid mh-grid--facts">
          <div className="mh-cell"><Tag tone="neutral">{hub.books.company}</Tag><h3>Connected books</h3><p>{hub.books.provider}, read only. Nothing in {hub.books.provider} is changed.</p></div>
          <div className="mh-cell"><Tag tone="agent">Trial balance</Tag><h3>{hub.books.accounts ?? 'Unknown'} accounts</h3><p>Checked through {through(hub.books.through)}.</p></div>
          <div className="mh-cell"><Tag tone="agent">Sales</Tag><h3>{hub.books.entries ?? 'Unknown'} entries</h3><p>Sales by customer and unit.</p></div>
          <div className="mh-cell"><Tag tone="agent">Expenses and balances</Tag><h3>Read</h3><p>Expenses and other income. Opening and closing balances.</p></div>
        </div>
        <div className="mh-link"><Button kind="link" onClick={onBooks}>See what Chidi found</Button></div>
        {hub.books.can_read && <Button kind="secondary" busy={busy === 'books'} busyLabel="Working…" onClick={() => void readBooks()}>Read the books again</Button>}
      </> : <div className="mh-cell"><p>{hub.books.message}</p>
        {hub.books.can_read && <Button kind="secondary" busy={busy === 'books'} busyLabel="Working…" onClick={() => void readBooks()}>Read the books</Button>}</div>}
      <p className="mh-note">Chidi reads the month’s books once, and the reports below use the same reading. Receivables has a reading of its own. Read again if {hub.books.provider} changes.</p>
    </Panel>}
    <Panel head={<span className="mh-head">Inputs this month<Tag tone="agent">{hub.ready.inputs} of {hub.inputs.length} ready</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <div className="mh-grid">{hub.inputs.map(inputCard)}</div>
      <p className="mh-note">Each input opens its own work area. When it finishes, it comes back here and this page updates.</p>
    </Panel>
    <Panel head={<span className="mh-head">Reports this month<Tag tone="agent">{hub.ready.reports} of {hub.reports.length} ready</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <div className="mh-grid">{hub.reports.map(item => <Card key={item.key} item={item} fresh={fresh.has(item.key)} busy={busy === item.key} onAct={() => void act(item)}
        onOpen={() => onReport(item.key, item.edition!)} />)}</div>
      {waiting && <div className="mh-chidi"><span className="mh-mark" aria-hidden="true">C</span>
        <p><strong>Chidi · why is {waiting.title} waiting?</strong> {waiting.why}{' '}
          {waiting.progress && <Link href="#mh-inputs" className="psl-link">Inputs this month · {waiting.progress.ready} of {waiting.progress.total} ready</Link>}</p></div>}
      <p className="mh-note">Company and unit reports share sales, costs and staff totals. Only supply what is missing or corrected. The Finance Lead checks and approves the figures.</p>
    </Panel>
    </>}
    </div>
    {layout && <Panel as="aside" head="What just changed" darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ul className="mh-changes">{hub.changes.map(c => <li key={c.who + c.what + c.at}><Icon name="check" /><span><strong>{c.who}</strong> {c.what}<time dateTime={c.at}>{when(c.at)}</time></span></li>)}</ul>
      {changes.length > 0 && <><p className="mh-label">Before and now</p>
        <dl className="mh-before">{changes.map(c => <div key={c.key}><dt>{c.title}</dt><dd>Before · {c.before}</dd><dd className="mh-now">Now · {c.now}</dd></div>)}</dl></>}
      <p className="mh-small">Nothing here changes by itself while a station is still open. The page updates when a station finishes.</p>
    </Panel>}
    </div>
    {needingAll.map(need => <Needs key={JSON.stringify([scope, period, need.key, need.needs?.choices, mappingReview(need.needs?.mapping), need.needs?.mapping?.total, need.action?.enabled])} scope={scope} period={period} item={need} hub={hub} monthName={monthName} busy={busy === need.key}
      onPick={ref => void act({ ...need, action: { ...need.action!, kind: 'start' } }, ref)} onFile={file => add(need, file)}
      onConfirm={snapshot => void act(need, undefined, snapshot)} you={you} />)}
    {reviewing?.review && <Review item={reviewing} hub={hub} built={BUILT_FROM[reviewing.key]} monthName={monthName} you={you} busy={busy === reviewing.key} onAct={() => void act(reviewing)} />}
  </div>;
}

/** Board 2 and 3: while one item needs the person, the month shrinks to a glance and the item's own panel opens below it. */
function Glance({ hub, shown, busy, onAct, onOpen, inputCard }: { inputCard: (item: HubItem) => React.ReactNode; hub: Hub; shown: (HubItem | undefined)[]; busy: string; onAct: (item: HubItem) => void; onOpen: (item: HubItem) => void }) {
  const held = hub.reports.flatMap(r => r.holds);
  const short = (item: HubItem): string => {
    if (item.kind === 'input') {
      if (item.needs) return item.needs.choices.length ? 'Choose a source · see below' : item.action?.kind === 'confirm' ? 'Confirm the mapping · see below' : 'Missing · see below';
      if (item.finished) return (item.finished.by ? 'Reviewed ' : 'Finished ') + when(item.finished.at).split(' ').slice(0, 2).join(' ');
      if (item.ask) return `Ask ${item.ask.name ?? 'HR'}`;
    } else {
      const blocking = item.holds.find(title => hub.inputs.some(i => i.title === title && i.needs));
      if (blocking) return `Held by the ${blocking.toLowerCase()}`;
      // a forecast still to start says which days it covers
      if (item.key !== 'forecast' && (item.state === 'ready' || item.state === 'ready_to_start') || (item.key === 'forecast' && item.state === 'ready')) return held.length ? 'Not affected' : (item.state === 'ready' ? 'Open the report' : 'Not started');
    }
    return (item.text.split('. ')[0] ?? '').replace(/\.$/, '');
  };
  const group = (title: string, note: string, items: HubItem[]) => <>
    <h3 className="mh-group"><strong>{title}</strong> <span>{note}</span></h3>
    <div className="mh-grid">{items.map(item => item.key === 'ppe' && (item.register || item.reading || item.also) && !shown.includes(item) ? inputCard(item) : <article key={item.key} className="mh-cell" aria-label={item.title} id={item.key === 'ledger' ? 'mh-inputs' : undefined}>
      <Tag tone={TONES[item.tone]}>{item.state_label}</Tag><h3>{item.title}</h3><p>{item.missing?.length || item.pin ? item.text : short(item)}</p>
      <Gaps item={item} />
      {item.action?.enabled && !shown.includes(item) && <ActionButton item={item} busy={busy === item.key} onAct={() => onAct(item)} />}
      <OpenSaved item={item} onOpen={() => onOpen(item)} /></article>)}</div>
  </>;
  return <Panel head="This month at a glance" headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
    {group('Inputs', 'What the reports are built from', hub.inputs)}
    {group('Reports', 'What Finance sends out this month', hub.reports)}
  </Panel>;
}

function Progress({ ready, total }: { ready: number; total: number }) {
  return <div className="mh-progress" role="img" aria-label={`${ready} of ${total} inputs ready`}>
    {Array.from({ length: total }, (_, n) => <i key={n} className={n < ready ? 'is-done' : undefined} />)}
  </div>;
}

/** The item's one action, the same on a card and on a glance tile. */
function ActionButton({ item, busy, onAct }: { item: HubItem; busy: boolean; onAct: () => void }) {
  const action = item.action;
  if (!action) return null;
  const primary = action.kind === 'review' || action.kind === 'draft' || (['start', 'prepare', 'confirm', 'redraw'].includes(action.kind) && item.kind === 'input');
  const kind = primary ? 'primary' : 'secondary';
  if (action.kind === 'report') return <Button kind={kind} block onClick={onAct}>{action.label}</Button>;
  if (action.url && !destination(action.url)) return null;
  return action.url && action.enabled ? <Link href={destination(action.url)!} className={buttonClass(kind, 'md', true)}>{action.label}</Link>
    : <Button kind={kind} block disabled={!action.enabled} busy={busy} busyLabel="Working…" onClick={onAct}
        reason={!action.enabled ? action.why : undefined}>{action.label}</Button>;
}

/** What the books fill and what is not in yet, before the press and on a saved version. */
function Gaps({ item }: { item: HubItem }) {
  return <>
    {!!item.from_books?.length && <><p className="mh-label">From the books</p>
      <ul className="mh-from">{item.from_books.map(words => <li key={words}><Icon name="check" />{words}</li>)}</ul></>}
    {!!item.missing?.length && <NotIn items={item.missing} />}
  </>;
}

/** Making an updated version never takes the saved one away. */
function OpenSaved({ item, onOpen }: { item: HubItem; onOpen: () => void }) {
  if (item.action?.kind !== 'draft' || !item.edition) return null;
  return <Button kind="link" onClick={onOpen}>Open the saved version</Button>;
}

function Card({ item, fresh, busy, onAct, onOpen, onRegister, onCheckRegister }: { item: HubItem; fresh: boolean; busy: boolean; onAct: () => void; onOpen?: () => void; onRegister?: (file: File) => Promise<boolean>; onCheckRegister?: (source: string) => void }) {
  return <article className="mh-cell" aria-label={item.title} id={item.kind === 'input' && item.key === 'ledger' ? 'mh-inputs' : undefined}>
    <span className="mh-tags"><Tag tone={TONES[item.tone]}>{item.state_label}</Tag>{fresh && <Tag tone="agent">Just now</Tag>}</span>
    <h3>{item.title}</h3>
    {item.progress && item.progress.total > 0 && <><Progress {...item.progress} /><p className="mh-count">{item.progress.ready} of {item.progress.total} inputs ready</p></>}
    {item.text && <p>{item.text}</p>}
    {item.reading && <Reading reading={item.reading} />}
    <Gaps item={item} />
    {item.ask && <p className="mh-ask"><strong>Ask {item.ask.name ?? 'someone in HR'}</strong> ({item.ask.role})
      {item.ask.asked && <small> Asked by {item.ask.asked.by}, {when(item.ask.asked.at)}. No reply yet.</small>}</p>}
    <ActionButton item={item} busy={busy} onAct={onAct} />
    {onOpen && <OpenSaved item={item} onOpen={onOpen} />}
    {item.also && destination(item.also.url) && <p className="mh-small"><Link href={destination(item.also.url)!} className="psl-link">{item.also.label}</Link></p>}
    {item.register && onRegister && onCheckRegister && <Register offer={item.register} busy={busy} onFile={onRegister} onCheck={onCheckRegister} />}
  </article>;
}

/** The asset register is optional (24 Dec 2026): the schedule comes from the books, and a register adds a check of each asset. */
function Register({ offer, busy, onFile, onCheck }: { offer: NonNullable<HubItem['register']>; busy: boolean; onFile: (file: File) => Promise<boolean>; onCheck: (source: string) => void }) {
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<FileState>({ status: 'empty' });
  const [picked, setPicked] = useState('');
  const choices = Array.isArray(offer.choices) ? offer.choices.filter(c =>
    typeof c?.ref === 'string' && /^r[1-9]\d*$/.test(c.ref) && typeof c.title === 'string' && typeof c.by === 'string') : [];
  const selected = choices.find(c => c.ref === picked);
  const single = typeof offer.source === 'string' && /^r[1-9]\d*$/.test(offer.source) ? offer.source : undefined;
  const source = single ?? selected?.ref;
  return <div className="mh-register">
    {single && typeof offer.added === 'string' && <p className="mh-small">Asset register (optional): {offer.added}</p>}
    {choices.length > 0 && <RadioGroup legend="Which register should Chidi check?" cards disabled={busy}
      value={source} onChange={setPicked} options={choices.map(c => ({ value: c.ref, label: c.title, detail: `Added by ${c.by}, ${when(c.at)}` +
        (Array.isArray(c.reading?.unread) && c.reading.unread.length ? ` · ${c.reading.unread.length} unread` : '') }))} />}
    {selected?.reading && <Reading reading={selected.reading} />}
    {source && <Button kind="link" disabled={busy} onClick={() => onCheck(source)}>Check it asset by asset</Button>}
    {open ? <FileUpload label="Asset register (optional)" accept={offer.accept} maxBytes={1_000_000} state={file} pending={busy}
      onFile={async f => {
        setFile({ status: 'empty' });
        if (await onFile(f)) {
          setPicked('');
          setFile({ status: 'uploaded', name: f.name, size: f.size });
        }
      }} onRemove={() => setFile({ status: 'empty' })} />
      : <Button kind="link" disabled={busy} onClick={() => setOpen(true)}>{offer.source || choices.length ? 'Add another asset register' : 'Add an asset register (optional)'}</Button>}
  </div>;
}

/** What Chidi read from a register file, and each row it could not read with the reason (never a guessed row). */
function Reading({ reading }: { reading: NonNullable<HubItem['reading']> }) {
  if (typeof reading.file !== 'string' || !Number.isInteger(reading.read) || !Array.isArray(reading.unread)) return null;
  const unread = reading.unread.filter(row => Number.isInteger(row?.row) && typeof row.text === 'string' && typeof row.reason === 'string');
  return <div className="mh-reading">
    <p className="mh-small">Read from {reading.file}: {reading.read} row{reading.read === 1 ? '' : 's'}.</p>
    {unread.length > 0 && <><p className="mh-label">Couldn’t read</p>
      <ul className="mh-needs">{unread.map(row => <li key={row.row}><Tag tone="waiting">Couldn’t read</Tag>
        <span><strong>Row {row.row} · {row.text}</strong><small>{row.reason}</small></span></li>)}</ul></>}
  </div>;
}

const NEED_TAGS = { have: ['done', 'Have it'], confirm: ['waiting', 'PSL to confirm'], finance: ['waiting', 'Finance to confirm'], missing: ['person', 'Missing'] } as const;

function Needs({ scope, period, item, hub, monthName, busy, onPick, onFile, onConfirm, you }: {
  item: HubItem; hub: Hub; monthName: string; busy: boolean; onPick: (ref: string) => void; onFile: (file: File) => Promise<boolean>; scope: string; period: string; onConfirm: (review: MappingReview) => void; you?: string;
}) {
  const needs = item.needs!;
  const [reviewed, setReviewed] = useState<MappingReview>();
  const [picked, setPicked] = useState('');
  const [file, setFile] = useState<FileState>({ status: 'empty' });
  const holding = hub.reports.filter(r => r.holds.includes(item.title));
  const first = needs.stations[0];
  const label = `Prepare the ${item.title.toLowerCase()}`;
  const reason = needs.choices.length ? (!picked ? 'Choose one first.' : undefined) : needs.upload ? `Add the ${needs.upload.label.replace(/^Add the /i, '')} first.` : undefined;
  const confirming = item.action?.kind === 'confirm' ? item.action : null;
  return <div className="mh-split">
    <Panel id={`mh-needs-${item.key}`} head={<span className="mh-head">{item.title} · what Chidi needs<Tag tone="neutral">{item.state_label}</Tag></span>} headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <Callout kind="info" plain announce={false}><p><strong>{confirming ? 'Chidi drafted the mapping.' : needs.choices.length ? 'More than one record fits.' : 'One input is missing.'}</strong> {needs.text}</p></Callout>
      {needs.choices.length > 0 && <RadioGroup legend="Which one should Chidi use?" cards disabled={busy} value={picked || undefined} onChange={setPicked}
        options={needs.choices.map(c => ({ value: c.ref, label: c.title, detail: `Added by ${c.by}, ${when(c.at)}` }))} />}
      {needs.upload && <div className="mh-upload"><FileUpload label={needs.upload.label} accept={needs.upload.accept} maxBytes={1_000_000} state={file} pending={busy}
        onFile={async f => {
          setFile({ status: 'empty' });
          if (await onFile(f)) setFile({ status: 'uploaded', name: f.name, size: f.size });
        }} onRemove={() => setFile({ status: 'empty' })} /></div>}
      {needs.mapping && <MappingView scope={scope} period={period} onReviewed={setReviewed} mapping={needs.mapping} />}
      <ul className="mh-needs">{needs.items.map((row, n) => <li key={n}>
        <Tag tone={NEED_TAGS[row.state][0]}>{NEED_TAGS[row.state][1]}</Tag>
        <span><strong>{destination(row.url) ? <Link href={destination(row.url)!} className="psl-link">{row.title}</Link> : row.title}</strong><small>{row.text}</small></span></li>)}</ul>
      {needs.where && destination(needs.where.url) && (needs.choices.length > 0 || needs.upload) && <p className="mh-small"><Link href={destination(needs.where.url)!} className="psl-link">{needs.where.label}</Link></p>}
      {item.why && <div className="mh-chidi"><span className="mh-mark" aria-hidden="true">C</span><p><strong>Chidi · why does this come first?</strong> {item.why}</p></div>}
    </Panel>
    <Panel as="aside" head="What happens next" darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ol className="mh-steps">{needs.stations.map((s, n) => <li key={s.label} aria-current={s.status === 'current' ? 'step' : undefined}>
        <strong>{n + 1} {s.label}</strong><small>{s.role}</small></li>)}</ol>
      {!!holding.length && <><p className="mh-label">This holds up</p><p className="mh-tags mh-holds">{holding.map(r => <Tag key={r.key} tone="neutral">{r.title}</Tag>)}</p></>}
      {confirming && <Button kind="primary" block busy={busy} busyLabel="Working…" disabled={!confirming.enabled || !reviewed} reason={!confirming.enabled ? confirming.why ?? undefined : !reviewed ? 'Open and review the current mapping first.' : undefined}
        onClick={() => reviewed && onConfirm(reviewed)}>{confirming.label}</Button>}
      {!confirming && (needs.choices.length > 0 || needs.upload) && <Button kind="primary" block busy={busy} disabled={!!reason} reason={reason}
        onClick={() => onPick(picked)}>{label}</Button>}
      {!confirming && !needs.choices.length && !needs.upload && item.action && destination(item.action.url) && <Link href={destination(item.action.url)!} className={buttonClass('primary', 'md', true)}>{item.action.label}</Link>}
      <p className="mh-small">{you ? `Records ${you} and the time. ` : ''}{first ? `Opens ${item.title}, station 1 of ${needs.stations.length}, ${first.label}. ` : ''}Nothing is posted to the books. {monthName}.</p>
    </Panel>
  </div>;
}

/** Board 3: the report's own panel and who reviews it; the preparer is never the reviewer, and each person's part is plain. */
function Review({ item, hub, built, monthName, you, busy, onAct }: {
  item: HubItem; hub: Hub; built?: HubItem['key'][]; monthName: string; you?: string; busy: boolean; onAct: () => void;
}) {
  const review = item.review!;
  const action = item.action;
  const inputs = (built ?? []).map(key => [...hub.inputs, ...hub.reports].find(i => i.key === key)).filter((i): i is HubItem => !!i && i.state === 'ready');
  const yours = review.can_review;
  // 19 Dec 2026: the Finance Lead may review and approve her own work.
  const own = yours && review.you_prepared;
  const others = review.reviewer_names.filter(n => n !== you);
  return <div className="mh-split">
    <Panel head={<span className="mh-head">{item.title} · {monthName}<Tag tone={yours ? 'person' : 'waiting'}>{yours ? 'Your turn · reviewer' : item.state_label}</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <Callout kind={review.reviewers.length || yours ? 'info' : 'warning'} plain announce={false}>
        {yours && item.kind === 'report' ? <p><strong>The figures are ready.</strong> All {item.progress?.total ?? inputs.length} inputs are in and Chidi has put the figures together.
          A person other than the preparer checks them before anyone else sees them.</p> : <p>{review.message}</p>}
      </Callout>
      {yours && inputs.length > 0 && <p className="mh-tags mh-ready">{inputs.map(i => <Tag key={i.key} tone="done">{i.title} ready</Tag>)}</p>}
      {action && (!action.url || destination(action.url)) && (action.url ? <Link href={destination(action.url)!} className={buttonClass(yours ? 'primary' : 'secondary', 'lg', true)}>{action.label}</Link>
        : <Button kind={action.kind === 'remind' ? 'secondary' : 'primary'} size="lg" block busy={busy} onClick={onAct}>{action.label}</Button>)}
      {yours && item.kind === 'report' && <p className="mh-small">{review.message}</p>}
      {review.preparer && <p className="mh-small">Prepared by {review.preparer}, {when(review.prepared_at)}.</p>}
    </Panel>
    <Panel as="aside" head={own ? 'Who reviews' : 'Who reviews · not the preparer'} darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ul className="mh-people">
        {review.preparer && <li><Icon name="check" className="mh-tick" /><span><span><strong>{review.preparer}</strong> · prepared it</span><small>{own ? 'As Finance Lead you can also approve it' : review.you_prepared ? 'Cannot review your own work' : 'Cannot review their own work'}</small></span></li>}
        {yours && <li aria-current="step"><span className="mh-dot" aria-hidden="true" /><span><span><strong>{you ?? 'You'}</strong> · you, reviewer</span><small>Your decision is needed</small></span></li>}
        {others.map(n => <li key={n}><span className="mh-dot" aria-hidden="true" /><span><span><strong>{n}</strong> · Finance</span><small>{yours ? 'Could also review' : 'Can review'}</small></span></li>)}
      </ul>
      <p className="mh-small">{own ? 'You prepared this. As Finance Lead you can also approve it.' : 'The reviewer has to be a different person from the preparer.'} <Link href="/setup/your-team" className="psl-link">Setup → Your team</Link> decides who is a Finance reviewer.</p>
    </Panel>
  </div>;
}
