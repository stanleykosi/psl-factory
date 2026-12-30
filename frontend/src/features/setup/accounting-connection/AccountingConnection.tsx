'use client';

import { destination } from '@/shell/destination';

// /setup/accounting-connection (S01-quickbooks boards 1 to 6, desktop and phone): PSL's one QuickBooks connection, read only
// from QuickBooks and changed only by a PSL Admin. Every value shown is one the server holds (the connection row, the audit
// of who connected it and the readings Finance took); a value it does not hold reads "Not recorded yet", never a guess.
import { useSearchParams } from 'next/navigation';
import { useState, type ReactNode } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { Button, Callout, formatClock, formatDate, Link, Panel, Table, Tag, type TagTone } from '@/components';
import { SampleLabel } from '@/shell/SampleLabel';

import { SetupReadState } from '../ReadStates';
import { useSetupRead } from '../SetupFrame';
import { useRead } from '../read';

import './accounting-connection.css';

const read = () => call(liveApi.GET('/api/v1/setup/accounting-connection'));
type Status = Awaited<ReturnType<typeof read>>;

const NOT_RECORDED = 'Not recorded yet';
const PSL_TO_CONFIRM = 'PSL to confirm';
const at = (value: string | null | undefined) => (value ? `${formatDate(value)}, ${formatClock(value)}` : NOT_RECORDED);
const longDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Africa/Lagos' });
/** How long the sign-in itself lasts. The server renews the short pass under it, so that pass's own date is never shown. */
const signedIn = (until: string | null | undefined) => `${until ? `Signed in until ${longDate.format(new Date(until))}. ` : ''}PSL Factory renews its short pass by itself.`;
const books = (environment: string | null) => (environment === 'production' ? 'Live books (not a test company)' : environment === 'sandbox' ? 'Test books (sandbox)' : NOT_RECORDED);

const TAGS: Record<Status['status'], { tone: TagTone; label: string }> = {
  connected: { tone: 'done', label: 'Connected' },
  disconnected: { tone: 'neutral', label: 'Not connected' },
  reconnect_required: { tone: 'waiting', label: 'Reconnect needed' },
  revocation_pending: { tone: 'waiting', label: 'Reads paused' },
};

function Mark({ yes }: { yes: boolean }) {
  return (
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" className="qb-mark">
      <path d={yes ? 'M3 8.5l3.2 3.2L13 4.8' : 'M4 4l8 8M12 4l-8 8'} fill="none" stroke={yes ? 'var(--verified)' : 'var(--signal-ink)'} strokeWidth="2.2" strokeLinecap="square" />
    </svg>
  );
}

function Points({ items }: { items: { yes: boolean; text: ReactNode }[] }) {
  return (
    <ul className="qb-points">
      {items.map((item, i) => (
        <li key={i}><Mark yes={item.yes} /><span>{item.text}</span></li>
      ))}
    </ul>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="qb-rows">
      {rows.map(([label, value]) => (
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  );
}

const WhoCan = () => (
  <Panel as="aside" head="Who can do this" headingLevel={2} className="qb-side">
    <Points items={[
      { yes: true, text: <><b>A PSL Admin</b> connects, reconnects and disconnects.</> },
      { yes: true, text: <><b>A QuickBooks company administrator</b> approves access when Intuit asks. Use a login that can approve for the company.</> },
      { yes: false, text: 'Finance Lead and other staff cannot change the connection. They use it once it is connected.' },
    ]} />
    <p className="qb-note">Who the PSL Admin is: <b>{PSL_TO_CONFIRM}</b>.</p>
  </Panel>
);

const ReadOnlyNote = () => (
  <Panel as="aside" head="Read only" headingLevel={2} className="qb-side">
    <p className="qb-text">PSL Factory <b>never posts or changes</b> anything in QuickBooks. No invoices, journals, payments or refunds are created from here.</p>
    <p className="qb-note">Reading never replaces Finance’s own checks. What it finds is shown as a fact for a person to review.</p>
  </Panel>
);

const READS: { what: string; how: string; key: 'invoices' | 'company' | 'receivables' | null; covers?: string }[] = [
  { what: 'Invoices', how: 'One at a time, by invoice number', key: 'invoices', covers: 'On demand' },
  { what: 'Chart of accounts', how: 'All accounts, including inactive ones', key: 'company' },
  { what: 'Trial balance', how: 'Dated, for each month end', key: 'company' },
  { what: 'Profit and loss', how: 'Month by month', key: 'company' },
  { what: 'Balance sheet', how: 'At a chosen date', key: 'company' },
  { what: 'Cash flow and ageing', how: 'Cash movement; what is owed', key: 'receivables' },
  { what: 'Journals and sales counts', how: 'To check sales figures add up', key: 'company' },
  { what: 'Attached files', how: 'A few chosen files, shown briefly', key: null },
];

function ReadsTable({ reads }: { reads: NonNullable<Status['reads']> }) {
  return (
    <Panel head="What PSL Factory reads" headingLevel={2} className="qb-main">
      <p className="qb-note">Times are when it last looked. QuickBooks is read only when Finance asks, never on a schedule.</p>
      <Table
        caption="What PSL Factory reads"
        columns={[
          { key: 'what', header: 'What', cell: (r) => <b>{r.what}</b> },
          { key: 'how', header: 'How it is read', cell: (r) => r.how },
          { key: 'last', header: 'Last read', cell: (r) => { const last = r.key ? reads[r.key] : null; return last ? at(last.at) : r.key ? 'Not read yet' : NOT_RECORDED; } },
          { key: 'covers', header: 'Covers', cell: (r) => { const last = r.key ? reads[r.key] : null; return r.covers ?? (last?.through ? `To ${formatDate(last.through)}` : '—'); } },
        ]}
        rows={READS}
        rowKey={(r) => r.what}
        empty="Nothing read yet."
      />
    </Panel>
  );
}

function Head({ status, children }: { status: Status['status']; children?: ReactNode }) {
  const tag = TAGS[status];
  return (
    <div className="qb-head">
      <h2 className="qb-title">QuickBooks Online</h2>
      <span className="qb-tags"><Tag tone={tag.tone}>{tag.label}</Tag><SampleLabel show={undefined} /></span>
      {children}
    </div>
  );
}

function Footer() {
  return (
    <footer className="qb-foot">
      <span>Public pages Intuit links to:</span>
      <Link href="/legal/eula">End-User License Agreement</Link>
      <Link href="/legal/privacy">Privacy Policy</Link>
      <Link href="/integrations/quickbooks/connect">How to connect</Link>
      <Link href="/integrations/quickbooks/disconnect">How to disconnect</Link>
    </footer>
  );
}

const RESULTS: Record<string, { kind: 'info' | 'problem'; text: string }> = {
  cancelled: { kind: 'info', text: 'You cancelled at Intuit. Nothing was changed. You can start again whenever you are ready.' },
  invalid: { kind: 'problem', text: 'We could not confirm the company. Consent could not be verified. Check you picked PSL’s company, then start again from this page. Reads stay paused until it works.' },
  failed: { kind: 'problem', text: 'We could not confirm the company. Consent could not be verified. Check you picked PSL’s company, then start again from this page. Reads stay paused until it works.' },
};

function Connection() {
  const { state, retry } = useRead(read);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [problem, setProblem] = useState('');
  const result = useSearchParams().get('result') ?? '';
  useSetupRead(state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={retry} what="the accounting connection" />;
  const data = state.data;

  async function connect() {
    if (busy) return;
    setBusy(true);
    setProblem('');
    try {
      const reply = await call(liveApi.POST('/api/v1/setup/accounting-connection/authorize', { params: csrfHeader, body: {} }));
      const consent = destination(reply.authorize_url, 'consent');
      if (!consent) throw new Error('The accounting connection returned an invalid consent link.');
      setLeaving(true);
      window.location.assign(consent);
      return;
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The connection could not be started.');
    }
    await retry();
    setBusy(false);
  }
  async function disconnect() {
    if (busy) return;
    setBusy(true);
    setProblem('');
    try {
      await call(liveApi.POST('/api/v1/setup/accounting-connection/disconnect', { params: csrfHeader, body: {} }));
      setConfirm(false);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The connection could not be updated.');
    }
    await retry();
    setBusy(false);
  }

  const status = data.status;
  const alert = problem ? <Callout kind="problem">{problem}</Callout> : null;
  const outcome = RESULTS[result] && status !== 'connected' ? <Callout kind={RESULTS[result].kind}>{RESULTS[result].text}</Callout> : null;
  const company = data.company_name ?? NOT_RECORDED;
  const frame = (main: ReactNode, side: ReactNode) => (
    <div className="setup-page qb-page">
      <div className="qb-cols">
        <div className="qb-primary">{main}</div>
        <div className="qb-aside">{side}</div>
      </div>
      <Footer />
    </div>
  );

  // board 6: a member who is not an Admin sees the connection and cannot change it
  if (!data.can_manage) {
    return frame(
      <Panel className="qb-main">
        <Head status={status} />
        <p className="qb-text">You can see this connection but not change it. Only a PSL Admin can connect, reconnect or disconnect QuickBooks.</p>
        <Rows rows={[['Company', company], ['Books', books(data.environment)], ['Connected by', data.connected_by ? `${data.connected_by} · ${formatDate(data.connected_at)}` : NOT_RECORDED], ['Last read', at(latestRead(data))]]} />
        <h3 className="qb-sub">What this means for you</h3>
        <Points items={[
          { yes: true, text: 'You can use invoice checks and reports while it says Connected.' },
          { yes: false, text: 'You can’t connect, reconnect or disconnect.' },
        ]} />
        <div className="qb-actions">
          <Button kind="secondary" disabled reason="Only a PSL Admin can do this.">Connect to QuickBooks</Button>
          <Button kind="reject" disabled reason="Only a PSL Admin can do this.">Disconnect</Button>
        </div>
        <p className="qb-note">If it ever says <b>Reconnect needed</b>, ask a PSL Admin. Who that is: <b>{PSL_TO_CONFIRM}</b>.</p>
      </Panel>,
      <WhoCan />,
    );
  }

  // board 5: confirm, or finish a disconnect Intuit has not confirmed
  if (confirm || status === 'revocation_pending') {
    const stuck = status === 'revocation_pending';
    return frame(
      <>
        <Panel head={stuck ? 'Disconnect is waiting on Intuit' : 'Disconnect QuickBooks?'} headingLevel={2} className="qb-main">
          <p className="qb-text">This pauses Finance’s access and asks Intuit to remove PSL Factory’s permission for PSL’s company.</p>
          {alert}
          <div className="qb-two">
            <div>
              <h3 className="qb-sub">What stops</h3>
              <Points items={[{ yes: false, text: 'Invoice look-ups for Finance, right away.' }, { yes: false, text: 'Finance report reads and refreshes.' }, { yes: false, text: 'Chosen attached files.' }]} />
            </div>
            <div>
              <h3 className="qb-sub">What stays</h3>
              <Points items={[{ yes: true, text: 'Receipts, approvals and audit records already in PSL Factory.' }, { yes: true, text: 'Report versions Finance already reviewed and signed.' }, { yes: true, text: 'Nothing in QuickBooks changes. Your books are untouched.' }]} />
            </div>
          </div>
          <h3 className="qb-sub">Who is told</h3>
          <p className="qb-text">PSL Factory records who disconnected and when. No message is sent to anyone else. Whether Finance should be told: <b>{PSL_TO_CONFIRM}</b>.</p>
          <h3 className="qb-sub">Reconnecting later</h3>
          <p className="qb-text">A PSL Admin can connect again any time. It needs a fresh approval at Intuit.</p>
          <div className="qb-actions">
            <Button kind="reject" busy={busy} busyLabel="Disconnecting" onClick={() => void disconnect()}>{stuck ? 'Retry disconnect' : 'Confirm disconnect'}</Button>
            {!stuck && <Button kind="secondary" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>}
          </div>
        </Panel>
        {stuck && (
          <Panel head="If Intuit can’t be reached" headingLevel={2} className="qb-main">
            <p className="qb-text">Reads stay paused. Setup shows that disconnect is waiting on Intuit and offers <b>Retry disconnect</b>. Nothing is lost by waiting.</p>
          </Panel>
        )}
      </>,
      <Panel as="aside" head="QuickBooks Online" headingLevel={2} className="qb-side">
        <Tag tone={TAGS[status].tone}>{TAGS[status].label}</Tag>
        <Rows rows={[['Company', company], ['Connected by', data.connected_by ? `${data.connected_by} · ${at(data.connected_at)}` : NOT_RECORDED]]} />
      </Panel>,
    );
  }

  // board 2: handed to Intuit, waiting for the person to come back
  if (leaving || data.waiting_at_intuit) {
    const steps: [string, string][] = [['01', 'Go to Intuit'], ['02', 'Approve PSL’s company'], ['03', 'We check the company'], ['04', 'Connected']];
    return frame(
      <>
        <Panel className="qb-main">
          <Head status={status} />
          <ol className="qb-steps" aria-label="Steps">
            {steps.map(([n, label], i) => (
              <li key={n} aria-current={i === 1 ? 'step' : undefined}><span className="qb-step-n">{n}</span> {label} <b>{i === 0 ? 'Done' : i === 1 ? 'Waiting for you at Intuit' : 'Not yet'}</b></li>
            ))}
          </ol>
          <h3 className="qb-sub">Approve access at Intuit</h3>
          <p className="qb-text">You are at Intuit. Sign in with a QuickBooks company administrator login and approve access for PSL’s QuickBooks company. This tab waits for you.</p>
          <Points items={[
            { yes: true, text: <>You will be asked to allow <b>read access to accounting data</b>.</> },
            { yes: true, text: 'PSL Factory never sees your Intuit password.' },
            { yes: true, text: `You can only approve the company PSL has set up: ${company === NOT_RECORDED ? (data.company_ending ? `ID ending in ${data.company_ending}` : NOT_RECORDED) : company}. Any other company is turned away.` },
            { yes: true, text: 'The request stays open for 10 minutes. After that, start again.' },
          ]} />
          <div className="qb-actions"><Button kind="secondary" onClick={() => { setLeaving(false); void retry(); }}>Go back to Setup</Button></div>
        </Panel>
        <Panel head="When you come back" headingLevel={2} className="qb-main">
          <p className="qb-text"><b>You approved.</b> PSL Factory checks it can see the company. Then Setup shows Connected.</p>
          <p className="qb-text"><b>You cancelled at Intuit.</b> Nothing was changed. You can start again whenever you are ready.</p>
          <p className="qb-text"><b>We could not confirm the company.</b> Reads stay paused until it works; try again from this page.</p>
          <p className="qb-note">You always land back on this Setup page with a message. Nothing is connected until the company check passes.</p>
        </Panel>
      </>,
      <WhoCan />,
    );
  }

  // board 1b: connecting is off until the technical set-up is finished
  if (status === 'disconnected' && !data.configured) {
    const need = (name: string) => data.missing.includes(name);
    const items: [string, boolean][] = [
      ['Live or test books: chosen', !need('PSL_QBO_ENVIRONMENT') && Boolean(data.environment)],
      ['PSL’s company: entered', !need('PSL_QBO_REALM_ID') && Boolean(data.company_ending)],
      ['Return address: registered with Intuit', !need('PSL_QBO_REDIRECT_URI') && Boolean(data.redirect_uri)],
      ['Intuit app keys: entered', !need('PSL_QBO_CLIENT_ID') && !need('PSL_QBO_CLIENT_SECRET')],
    ];
    return frame(
      <>
        <Panel className="qb-main">
          <Head status={status}><span className="qb-flag"><Tag tone="waiting">Not set up yet</Tag></span></Head>
          <p className="qb-text">Connecting is switched off until PSL’s technical team finishes the set-up items below. This is done outside this page.</p>
          <ul className="qb-points">{items.map(([text, yes]) => <li key={text}><Mark yes={yes} /><span>{yes ? text : text.replace(/: .*/, ': not entered yet')}</span></li>)}</ul>
          <p className="qb-text">Ask PSL’s technical team to finish these, then come back.</p>
          <div className="qb-actions"><Button disabled reason="Switched off until the set-up is finished.">Connect to QuickBooks</Button></div>
          <p className="qb-note">The button turns on by itself once everything is in place.</p>
        </Panel>
        <Panel head="Why this matters" headingLevel={2} className="qb-main">
          <p className="qb-text">Intuit only sends people back to an address that was registered in advance. Until then, a sign-in could not return to PSL Factory.</p>
          <p className="qb-text">Finance work that does not need QuickBooks carries on as normal.</p>
        </Panel>
      </>,
      <WhoCan />,
    );
  }

  // board 1: not connected yet (or disconnected)
  if (status === 'disconnected') {
    return frame(
      <>
        {alert}
        {outcome}
        <Panel className="qb-main">
          <Head status={status} />
          <p className="qb-text">Connect PSL’s own QuickBooks company so Finance can check posted invoices and prepare reports. Nothing is read until you connect.</p>
          {data.disconnected_at && <p className="qb-note">Disconnected by {data.disconnected_by ?? NOT_RECORDED} on {at(data.disconnected_at)}. Reads stopped then; what was already saved in PSL Factory stays.</p>}
          <h3 className="qb-sub">What connecting does</h3>
          <Points items={[
            { yes: true, text: 'Gives PSL Factory read-only access to PSL’s QuickBooks company.' },
            { yes: true, text: 'Lets Finance look up an invoice by its number, and read the figures behind monthly reports.' },
            { yes: false, text: 'Never posts, edits or deletes anything in QuickBooks.' },
          ]} />
          <h3 className="qb-sub">How it works</h3>
          <ol className="qb-list">
            <li>Choose <b>Connect to QuickBooks</b>. PSL Factory takes you to Intuit.</li>
            <li>Sign in at Intuit as a QuickBooks company administrator and approve access for PSL’s company.</li>
            <li>You come back here. We check the company, then show <b>Connected</b>.</li>
          </ol>
          <h3 className="qb-sub">Checked before you start</h3>
          <Points items={[
            { yes: true, text: `Environment: ${books(data.environment).replace(' (not a test company)', '')}` },
            { yes: true, text: `Company: ${data.company_ending ? `ID ending in ${data.company_ending}` : NOT_RECORDED}` },
            { yes: true, text: 'Return address: set up' },
          ]} />
          <div className="qb-actions"><Button busy={busy} busyLabel="Opening Intuit" onClick={() => void connect()}>Connect to QuickBooks</Button></div>
        </Panel>
      </>,
      <WhoCan />,
    );
  }

  // boards 3 and 4: connected, or the link needs renewing
  const needs = status === 'reconnect_required';
  const last = latestRead(data);
  return frame(
    <>
      {alert}
      <Panel className="qb-main">
        <Head status={status} />
        {needs ? (
          <>
            <p className="qb-text">Finance can’t read QuickBooks right now. Invoice checks and reports are paused.</p>
            <h3 className="qb-sub">What happened</h3>
            <p className="qb-text">Intuit’s access for PSL Factory has run out, or was removed. This happens when access goes unused for a long time, when someone removes PSL Factory in QuickBooks under My Apps, or when the connection settings changed.</p>
            <h3 className="qb-sub">What to do</h3>
            <p className="qb-text">Reconnect. It takes about a minute and needs a QuickBooks company administrator login.</p>
            <Rows rows={[['Last good read', at(last)], ['Connected by', data.connected_by ? `${data.connected_by} · ${formatDate(data.connected_at)}` : NOT_RECORDED], ['Paused since', NOT_RECORDED]]} />
            <div className="qb-actions"><Button busy={busy} busyLabel="Opening Intuit" onClick={() => void connect()}>Reconnect to QuickBooks</Button></div>
          </>
        ) : (
          <>
            <Rows rows={[
              ['Company', company],
              ['Books', books(data.environment)],
              ['Connected by', data.connected_by ? `${data.connected_by} · ${at(data.connected_at)}` : NOT_RECORDED],
              ['Sign-in', signedIn(data.refresh_until)],
              ['Last checked', NOT_RECORDED],
            ]} />
            <div className="qb-actions">
              <Button kind="secondary" busy={busy} busyLabel="Opening Intuit" onClick={() => void connect()}>Reconnect</Button>
              <Button kind="reject" disabled={busy} onClick={() => setConfirm(true)}>Disconnect</Button>
            </div>
          </>
        )}
      </Panel>
      {needs && (
        <>
          <Panel head="Other problems you might see" headingLevel={2} className="qb-main">
            <p className="qb-text"><b>Intuit is not answering</b> (the connection stays Connected). A single read failed. The connection is fine. Try the read again in a few minutes. PSL Factory does not retry by itself.</p>
            <p className="qb-text"><b>Too many requests</b> (the connection stays Connected). Intuit asked us to slow down. Reads wait at least one minute.</p>
            <p className="qb-text"><b>Company check failed after approval</b> (needs attention). Reads stay paused. Disconnect, then connect again and pick PSL’s company.</p>
          </Panel>
          <Panel head="Still works while paused" headingLevel={2} className="qb-main">
            <Points items={[
              { yes: true, text: 'Everything already saved in PSL Factory: invoices, receipts, approvals, history.' },
              { yes: true, text: 'Finance work that does not read QuickBooks.' },
              { yes: false, text: 'New invoice look-ups and report reads.' },
            ]} />
          </Panel>
        </>
      )}
      {!needs && data.reads && <ReadsTable reads={data.reads} />}
    </>,
    needs ? (
      <>
        <WhoCan />
        <Panel as="aside" head="Can’t sign in at Intuit?" headingLevel={2} className="qb-side">
          <p className="qb-text">A QuickBooks company administrator can also remove PSL Factory in QuickBooks under <b>My Apps</b>, then connect again here.</p>
        </Panel>
      </>
    ) : (
      <>
        <ReadOnlyNote />
        <WhoCan />
        <Panel as="aside" head="If Disconnect is used" headingLevel={2} className="qb-side">
          <p className="qb-text">Reads stop at once. Everything already saved in PSL Factory stays.</p>
        </Panel>
      </>
    ),
  );
}

/** The newest time any kind of read finished, from the server's readings; none when nothing has been read. */
function latestRead(data: Status): string | null {
  const times = Object.values(data.reads ?? {}).flatMap((r) => (r ? [r.at] : []));
  return times.sort().at(-1) ?? null;
}

export function AccountingConnection() {
  return <Connection />;
}
