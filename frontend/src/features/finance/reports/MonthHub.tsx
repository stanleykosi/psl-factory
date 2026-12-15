'use client';

// The monthly reports page as the hub for the Finance station lines (design/canvas/finance-lines FL1 boards, 17 Dec 2026).
// What Chidi read from the books, the four inputs and the four reports of the month, each with a plain state and ONE action.
// The server decides every state and every action (apps/finance/month_hub.py); this only draws them. An action opens the line's
// work page, starts the line for the month, reminds the person who can act, opens a report, or says where a missing record is added.
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { Button, buttonClass, Callout, FileUpload, type FileState, Icon, Panel, RadioGroup, Tag, type TagTone } from '@/components';

import { hubRemind, hubSource, hubStart, errorText, type Month } from './service';
import './hub.css';

type Hub = NonNullable<Month['hub']>;
export type HubItem = Hub['inputs'][number];
type Tone = HubItem['tone'];

const TONES: Record<Tone, TagTone> = { positive: 'done', danger: 'person', warning: 'waiting', info: 'agent', neutral: 'neutral' };

function when(value: string) {
  const d = new Date(value);
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(d).replace(',', '');
}

const through = (day?: string) => day ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(day)) : 'the latest entry';

type Props = {
  scope: string; period: string; hub: Hub; monthName: string;
  onReport: (kind: HubItem['key'], edition: number) => void;
  onBooks: () => void; reload: () => void;
};

export function MonthHub({ scope, period, hub, monthName, onReport, onBooks, reload }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState<{ text: string; problem: boolean }>();
  async function begin(item: HubItem, source?: string) {
    const result = await hubStart(scope, period, item.key, source);
    reload();
    router.push(result.url);
  }
  // A file added here becomes the month's source; when it is then the only one, the line starts from it at once.
  async function add(item: HubItem, file: File) {
    setBusy(item.key); setNotice(undefined);
    try {
      const added = await hubSource(scope, period, item.key, file);
      await begin(item, added.source);
    } catch (e) { setNotice({ text: errorText(e), problem: true }); setBusy(''); }
  }
  async function act(item: HubItem, source?: string) {
    const action = item.action;
    if (!action || busy) return;
    if (action.kind === 'report') { onReport(item.key, action.report ?? 0); return; }
    setBusy(item.key); setNotice(undefined);
    try {
      if (action.kind === 'start') await begin(item, source);
      else if (action.kind === 'remind') {
        const result = await hubRemind(scope, period, item.key);
        setNotice({ text: 'Reminder sent to ' + result.sent.join(', ') + '.', problem: false });
        reload();
      }
    } catch (e) { setNotice({ text: errorText(e), problem: true }); } finally { setBusy(''); }
  }
  const all = [...hub.inputs, ...hub.reports];
  const needing = hub.inputs.find(i => i.needs && !i.work_id);
  const reviewing = all.find(i => i.review);
  const focus = !!(needing?.needs || reviewing?.review);
  const waiting = hub.reports.find(r => r.state === 'waiting_inputs' && r.why);
  return <div className="mh">
    {notice && (notice.problem ? <Callout kind="problem">{notice.text}</Callout> : <p role="status">{notice.text}</p>)}
    <div className={hub.changes.length ? 'mh-layout' : undefined}>
    <div className="mh-main">
    {focus ? <Glance hub={hub} /> : <>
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
      </> : <p className="mh-cell">{hub.books.message}</p>}
      <p className="mh-note">Chidi reads the month’s books once and every report below uses the same reading. Read again if {hub.books.provider} changes.</p>
    </Panel>}
    <Panel head={<span className="mh-head">Inputs this month<Tag tone="agent">{hub.ready.inputs} of {hub.inputs.length} ready</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <div className="mh-grid">{hub.inputs.map(item => <Card key={item.key} item={item} busy={busy === item.key} onAct={() => void act(item)} />)}</div>
      <p className="mh-note">Each input opens its own work area. When it finishes, it comes back here and this page updates.</p>
    </Panel>
    <Panel head={<span className="mh-head">Reports this month<Tag tone="agent">{hub.ready.reports} of {hub.reports.length} ready</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <div className="mh-grid">{hub.reports.map(item => <Card key={item.key} item={item} busy={busy === item.key} onAct={() => void act(item)} />)}</div>
      {waiting && <div className="mh-chidi"><span className="mh-mark" aria-hidden="true">C</span>
        <p><strong>Chidi · why is {waiting.title} waiting?</strong> {waiting.why}{' '}
          {waiting.progress && <a href="#mh-inputs">Inputs this month · {waiting.progress.ready} of {waiting.progress.total} ready</a>}</p></div>}
      <p className="mh-note">Company and unit reports share sales, costs and staff totals. Only supply what is missing or corrected. The Finance Lead checks and approves the figures.</p>
    </Panel>
    </>}
    </div>
    {hub.changes.length > 0 && <Panel as="aside" head="What just changed" darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ul className="mh-changes">{hub.changes.map(c => <li key={c.who + c.what + c.at}><Icon name="check" /><span><strong>{c.who}</strong> {c.what}<time dateTime={c.at}>{when(c.at)}</time></span></li>)}</ul>
      <p className="mh-small">Nothing here changes by itself while a station is still open. The page updates when a station finishes.</p>
    </Panel>}
    </div>
    {needing?.needs && <Needs item={needing} hub={hub} monthName={monthName} busy={busy === needing.key}
      onPick={ref => void act({ ...needing, action: { ...needing.action!, kind: 'start' } }, ref)} onFile={file => void add(needing, file)} />}
    {reviewing?.review && <Review item={reviewing} monthName={monthName} busy={busy === reviewing.key} onAct={() => void act(reviewing)} />}
  </div>;
}

/** Board 2 and 3: while one item needs the person, the month shrinks to a glance and the item's own panel opens below it. */
function Glance({ hub }: { hub: Hub }) {
  const held = hub.reports.flatMap(r => r.holds);
  const short = (item: HubItem): string => {
    if (item.kind === 'input') {
      if (item.needs) return item.needs.choices.length ? 'Choose a source · see below' : 'Missing · see below';
      if (item.finished) return (item.finished.by ? 'Reviewed ' : 'Finished ') + when(item.finished.at).split(' ').slice(0, 2).join(' ');
      if (item.ask) return `Ask ${item.ask.name ?? 'HR'}`;
    } else {
      const blocking = item.holds.find(title => hub.inputs.some(i => i.title === title && i.needs));
      if (blocking) return `Held by the ${blocking.toLowerCase()}`;
      if (item.state === 'ready' || item.state === 'ready_to_start') return held.length ? 'Not affected' : (item.state === 'ready' ? 'Open the report' : 'Not started');
    }
    return (item.text.split('. ')[0] ?? '').replace(/\.$/, '');
  };
  const group = (title: string, note: string, items: HubItem[]) => <>
    <h3 className="mh-group"><strong>{title}</strong> <span>{note}</span></h3>
    <div className="mh-grid">{items.map(item => <article key={item.key} className="mh-cell" aria-label={item.title}>
      <Tag tone={TONES[item.tone]}>{item.state_label}</Tag><h3>{item.title}</h3><p>{short(item)}</p></article>)}</div>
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

function Card({ item, busy, onAct }: { item: HubItem; busy: boolean; onAct: () => void }) {
  const action = item.action;
  const primary = action && (action.kind === 'review' || (action.kind === 'start' && item.kind === 'input'));
  const kind = primary ? 'primary' : 'secondary';
  return <article className="mh-cell" aria-label={item.title} id={item.kind === 'input' && item.key === 'ledger' ? 'mh-inputs' : undefined}>
    <Tag tone={TONES[item.tone]}>{item.state_label}</Tag>
    <h3>{item.title}</h3>
    {item.progress && item.progress.total > 0 && <><Progress {...item.progress} /><p className="mh-count">{item.progress.ready} of {item.progress.total} inputs ready</p></>}
    {item.text && <p>{item.text}</p>}
    {item.ask && <p className="mh-ask"><strong>Ask {item.ask.name ?? 'someone in HR'}</strong> ({item.ask.role})
      {item.ask.asked && <small> Asked by {item.ask.asked.by}, {when(item.ask.asked.at)}. No reply yet.</small>}</p>}
    {action && action.kind !== 'report' && (action.url && action.enabled ? <Link href={action.url} className={buttonClass(kind, 'md', true)}>{action.label}</Link>
      : <Button kind={kind} block disabled={!action.enabled} busy={busy} busyLabel="Working…" onClick={onAct}
          reason={!action.enabled ? action.why : undefined}>{action.label}</Button>)}
    {action?.kind === 'report' && <Button kind={kind} block onClick={onAct}>{action.label}</Button>}
  </article>;
}

function Needs({ item, hub, monthName, busy, onPick, onFile }: {
  item: HubItem; hub: Hub; monthName: string; busy: boolean; onPick: (ref: string) => void; onFile: (file: File) => void;
}) {
  const needs = item.needs!;
  const [picked, setPicked] = useState('');
  const [file, setFile] = useState<FileState>({ status: 'empty' });
  const holding = hub.reports.filter(r => r.holds.includes(item.title));
  return <div className="mh-split">
    <Panel id="mh-needs" head={<span className="mh-head">{item.title} · what Chidi needs<Tag tone="neutral">{item.state_label}</Tag></span>} headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <Callout kind="info" plain><p><strong>{needs.choices.length ? 'More than one record fits.' : 'One input is missing.'}</strong> {needs.text}</p></Callout>
      {needs.choices.length > 0 && <RadioGroup legend="Which one should Chidi use?" cards disabled={busy} value={picked || undefined} onChange={setPicked}
        options={needs.choices.map(c => ({ value: c.ref, label: c.title, detail: `Added by ${c.by}, ${when(c.at)}` }))} />}
      {needs.upload && <div className="mh-upload"><FileUpload label={needs.upload.label} accept={needs.upload.accept} maxBytes={1_000_000} state={file} pending={busy}
        onFile={f => { setFile({ status: 'uploaded', name: f.name, size: f.size }); onFile(f); }} onRemove={() => setFile({ status: 'empty' })} /></div>}
      <ul className="mh-needs">{needs.items.map(row => <li key={row.title}>
        <Tag tone={row.state === 'have' ? 'done' : row.state === 'confirm' ? 'waiting' : 'person'}>{row.state === 'have' ? 'Have it' : row.state === 'confirm' ? 'PSL to confirm' : 'Missing'}</Tag>
        <span><strong>{row.title}</strong><small>{row.text}</small></span></li>)}</ul>
      {item.why && <div className="mh-chidi"><span className="mh-mark" aria-hidden="true">C</span><p><strong>Chidi · why does this come first?</strong> {item.why}</p></div>}
    </Panel>
    <Panel as="aside" head="What happens next" darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ol className="mh-steps">{needs.stations.map((s, n) => <li key={s.label} aria-current={s.status === 'current' ? 'step' : undefined}>
        <strong>{n + 1} {s.label}</strong><small>{s.role}</small></li>)}</ol>
      {!!holding.length && <><p className="mh-label">This holds up</p><p>{holding.map(r => <Tag key={r.key} tone="neutral">{r.title}</Tag>)}</p></>}
      {needs.choices.length > 0 && <Button kind="primary" block busy={busy} disabled={!picked} reason={!picked ? 'Choose one first.' : undefined} onClick={() => onPick(picked)}>Start from this one</Button>}
      {!needs.choices.length && !needs.upload && item.action && item.action.url && <Link href={item.action.url} className={buttonClass('primary', 'md', true)}>{item.action.label}</Link>}
      <p className="mh-small">{monthName}. Nothing is posted to the books.</p>
    </Panel>
  </div>;
}

function Review({ item, monthName, busy, onAct }: { item: HubItem; monthName: string; busy: boolean; onAct: () => void }) {
  const review = item.review!;
  const action = item.action;
  return <div className="mh-split">
    <Panel head={<span className="mh-head">{item.title} · {monthName}<Tag tone={review.can_review ? 'person' : 'waiting'}>{review.can_review ? 'Your turn · reviewer' : item.state_label}</Tag></span>}
        headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <Callout kind={review.reviewers.length || review.can_review ? 'info' : 'warning'} plain><p>{review.message}</p></Callout>
      {action && (action.url ? <Link href={action.url} className={buttonClass(review.can_review ? 'primary' : 'secondary', 'lg', true)}>{action.label}</Link>
        : <Button kind={action.kind === 'remind' ? 'secondary' : 'primary'} size="lg" block busy={busy} onClick={onAct}>{action.label}</Button>)}
      {review.preparer && <p className="mh-small">Prepared by {review.preparer}, {when(review.prepared_at)}.</p>}
    </Panel>
    <Panel as="aside" head="Who reviews · not the preparer" darkHead headingLevel={2} headClassName="mh-title" className="mh-panel" bodyClassName="mh-body">
      <ul className="mh-people">
        {review.preparer && <li><strong>{review.preparer}</strong> · prepared it<small>Cannot review their own work</small></li>}
        {review.reviewer_names.map(n => <li key={n}><strong>{n}</strong> · Finance<small>Can review</small></li>)}
      </ul>
      <p className="mh-small">The reviewer has to be a different person from the preparer. <Link href="/setup/your-team">Setup → Your team</Link> decides who is a Finance reviewer.</p>
    </Panel>
  </div>;
}
