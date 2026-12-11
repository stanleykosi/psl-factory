'use client';

// L01 "Log a received bid" on the station boards (10 Dec 2026): the bid that was logged, read one station at a time. 1 Read the bid (what
// the record holds: client, title, reference, deadline, how to submit), 2 Confirm and start Costing (choose the Costing owner, start it).
// The reads are the assignment read and the receipt; the one write is the assignment, which starts Costing (useReceivedBidAssign, which
// never repeats it and tells the result from the re-read). The board's "Tola's reading" of contacts and requirements is not held by the
// server at this step, so those rows are not drawn: Costing's Scope station reads the requirements from the bid document.
import Link from 'next/link';
import { useEffect, useMemo, useState, type ReactNode } from 'react';

import { Breadcrumb, Button, Callout, EmptyState, ErrorState, formatDateTime, formatSize, Loading, Tag, TextArea, useIsPhone } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { StationBar } from '@/features/stations/StationBar';
import { useReference } from '@/features/stations/useReference';
import { useViewing } from '@/features/stations/viewing';
import { Receipt, ReceiptProblem, StationLayout } from '@/features/work-item/live/StationLayout';
import type { LinePage } from '@/features/work-item/live/LineStations';
import { usePhoneBack } from '@/shell/AppShell';
import { SignedOutState } from '@/shell/FrameStates';

import { ASSIGN_PM_TEXT } from './AssignPmDrawer';
import { fetchReceipt, REASON_MAX, type AssignmentRead, type Receipt as ReceiptRead } from './receivedBids';
import { deadlineText, NEEDS_ACCESS } from './UnassignedBids';
import { FORBIDDEN, GONE, useReceivedBidAssign } from './useReceivedBidAssign';

import '@/features/work-item/work-item.css';
import '@/features/stations/stations.css';

const METHODS: Record<string, string> = { email: 'By email', portal: 'Through a portal', by_hand: 'By hand', not_stated: 'Not stated' };
const NOT_STATED = 'Not stated in the bid';
const REVIEWING = 'Tola is still reviewing the RFP. Start Costing unlocks when it’s done.';
const first = (name: string) => name.split(' ')[0];

type Bid = AssignmentRead['bid'];

/** Whole days from now to the deadline, or null when there is none. */
const daysLeft = (bid: Bid, now: number): number | null => (bid.deadline ? Math.ceil((Date.parse(bid.deadline) - now) / 86_400_000) : null);
const daysWords = (days: number | null) => (days === null ? 'No deadline' : days < 0 ? 'Passed' : days === 1 ? '1 day' : `${days} days`);
/** The deadline check's words: a passed deadline is said once, not as "Passed left". */
const deadlineCheck = (bid: Bid, days: number | null) => `${formatDateTime(bid.deadline as string)} · ${days !== null && days < 0 ? 'Deadline passed' : `${daysWords(days)} left`}`;

/** What the bid does not say: each one is shown as not known, never filled in. */
function gaps(bid: Bid, receipt: ReceiptRead | null): string[] {
  const out: string[] = [];
  if (receipt && !receipt.customer_instructions?.prospect_name) out.push('Client');
  if (!bid.deadline) out.push('Deadline');
  if (receipt && (!receipt.customer_instructions?.submission_method || receipt.customer_instructions.submission_method === 'not_stated')) out.push('How to submit');
  return out;
}

export function ReceivedBidStations({ caseId }: { caseId: string }) {
  const phone = useIsPhone();
  const flow = useReceivedBidAssign(caseId, async () => null);
  const { view, notice, errors, busy } = flow;
  const [receipt, setReceipt] = useState<ReceiptRead | null>(null);
  // Until the receipt is read the client, method and document are not known to this page: that is not "not stated in the bid".
  const [receiptFailed, setReceiptFailed] = useState(false);
  const [now] = useState(() => Date.now());
  const [read, setRead] = useState(false);
  const [draft, setDraft] = useState<{ candidate: string | null; role: string | null; reason: string }>({ candidate: null, role: null, reason: '' });
  const [tried, setTried] = useState(false);

  const data = view.kind === 'ready' || view.kind === 'done' ? view.data : null;
  const intake = data?.bid.intake_id;
  useEffect(() => {
    if (intake === undefined) return;
    let live = true;
    fetchReceipt(caseId, intake)
      .then((r) => live && (setReceipt(r), setReceiptFailed(false)))
      .catch(() => live && (setReceipt(null), setReceiptFailed(true)));
    return () => {
      live = false;
    };
  }, [caseId, intake]);

  const assigned = data?.assignment !== null && data?.assignment !== undefined;
  const canStart = data !== null && !assigned && !data.setup_required && data.nominees.length > 0 && !data.bid.owner_access_required;
  // 11 Dec 2026 (finding 51): assigning is refused until the department's review of the RFP has reached the department.
  const reviewing = canStart && data?.review_reached === false;
  const page: LinePage | null = useMemo(() => {
    if (!data) return null;
    const stations: LinePage['stations'] = [
      { key: 'read', label: 'Read the bid', status: assigned || read ? 'done' : 'current' },
      { key: 'start', label: 'Confirm and start Costing', status: assigned ? 'done' : read ? 'current' : 'todo' },
    ];
    const current = assigned ? null : read ? 'start' : 'read';
    const text = assigned ? 'Done. Costing has started for this bid.' : reviewing ? REVIEWING : canStart ? (read ? 'Choose who costs it, then start Costing.' : 'Check the bid, then confirm it.') : 'Waiting for someone with access to start Costing.';
    return { stations, current, next: { text, for_you: canStart && !reviewing, target: null, button: null }, closed: false };
  }, [data, assigned, read, canStart, reviewing]);
  const [viewing, pick] = useViewing(page);
  usePhoneBack({ label: 'Queue', href: '/my-work?queue=unassigned' });

  const documentBody = receipt ? (
    <p>
      <a className="psl-link" href={receipt.original.download_url}>
        {receipt.original.filename}
      </a>{' '}
      · {formatSize(receipt.original.bytes)}
    </p>
  ) : (
    <p className="psl-hint">We couldn’t read the bid document’s details. Nothing was changed.</p>
  );
  const loggedBody = (
    <ul className="sl-table">
      {data && (
        <>
          <li className="sl-table__row"><span>Reference</span><span>{data.bid.reference}</span></li>
          <li className="sl-table__row"><span>Received</span><span>{formatDateTime(data.bid.received_at)}</span></li>
          <li className="sl-table__row"><span>Deadline</span><span>{deadlineText(data.bid)}</span></li>
        </>
      )}
      {receipt?.note && <li className="sl-table__row"><span>Note</span><span>{receipt.note}</span></li>}
    </ul>
  );
  const readRef = useReference([{ key: 'document', label: 'Bid document', body: documentBody }]);
  const startRef = useReference([
    { key: 'logged', label: 'The logged bid', body: loggedBody },
    { key: 'document', label: 'Bid document', body: documentBody },
  ]);


  if (view.kind === 'lost' && view.why === 'unauthenticated') return <SignedOutState pathname={`/received-bids/${caseId}`} />;
  if (view.kind === 'lost') {
    return (
      <EmptyState title={view.why === 'forbidden' ? FORBIDDEN : GONE}>
        <Link href="/my-work?queue=unassigned">Go to the bids waiting for a PM</Link>
      </EmptyState>
    );
  }
  if (view.kind === 'error') return <ErrorState title={ASSIGN_PM_TEXT.loadFailed} onRetry={() => void flow.load()} />;
  if (view.kind === 'loading' || !data || !page) return <Loading>Loading…</Loading>;

  const bid = data.bid;
  const unread = receipt ? null : receiptFailed ? 'Couldn’t read the bid’s details' : 'Reading the bid…';
  const client = receipt?.customer_instructions?.prospect_name ?? null;
  const missing = gaps(bid, receipt);
  const days = daysLeft(bid, now);
  const method = receipt?.customer_instructions?.submission_method ?? null;
  const target = receipt?.customer_instructions?.submission_target ?? null;
  const roles = data.roles;
  const role = roles.length === 1 ? roles[0] : draft.role;
  const chosen = data.nominees.find((n) => String(n.id) === draft.candidate);
  const unconfirmed = notice?.kind === 'unconfirmed';
  const done = view.kind === 'done';
  const sub = [bid.title, client, `Bid ${bid.reference}`].filter(Boolean).join(' · ');
  const state = assigned || done ? { tone: 'done' as const, text: 'DONE' } : page.next.for_you ? { tone: 'person' as const, text: 'YOUR TURN' } : { tone: 'waiting' as const, text: 'WAITING' };

  const problem = notice?.kind === 'problem' ? notice.message : notice?.kind === 'stale' ? ASSIGN_PM_TEXT.stale : unconfirmed ? ASSIGN_PM_TEXT.unconfirmed : notice?.kind === 'invalid' ? notice.general.join(' ') || null : null;
  const fieldProblem = tried ? ((!draft.candidate && 'Choose who costs it.') || (!role && 'Choose the role you are acting in.') || (!draft.reason.trim() && 'Say why this person.') || (draft.reason.length > REASON_MAX && `Use ${REASON_MAX} characters or fewer.`) || null) : null;
  const start = () => {
    if (unconfirmed) return void flow.checkAgain();
    setTried(true);
    if (!chosen || !role || !draft.reason.trim() || draft.reason.length > REASON_MAX) return;
    void flow.submit(data, { candidate: chosen.id, candidateLabel: chosen.label, role, reason: draft.reason.trim() });
  };

  const header = (
    <header className={phone ? 'work-header work-header--end sl-header sl-header--phone' : 'work-header work-header--end sl-header'}>
      {!phone && <Breadcrumb items={[{ label: 'My work', href: '/my-work?queue=unassigned' }, { label: 'Log a received bid' }]} current={<span>{bid.title}</span>} />}
      <div className="sl-header__row">
        <div className="sl-header__title">
          <h1 className="shell-title">Log a received bid</h1>
          <p className="sl-header__sub">{sub}</p>
        </div>
        <div className="sl-header__right">
          <Tag tone={state.tone} className="work-state">
            {state.text}
          </Tag>
        </div>
      </div>
    </header>
  );

  const readStation = (
    <StationLayout
      id="station-read"
      label="The bid as logged"
      title={<span className="sl-work__who">{phone ? <span><strong>The bid as logged.</strong></span> : 'The bid as logged'}</span>}
      badge={missing.length > 0 ? <Tag tone="waiting">{missing.length === 1 ? '1 THING NOT IN THE BID' : `${missing.length} THINGS NOT IN THE BID`}</Tag> : undefined}
      work={
        <>
          <ColHead title="The bid" note="From what was logged" />
          <FieldRow label="Client" why="Tola read the client from the bid document, and you confirmed it when you logged the bid." note={client || unread ? undefined : 'Not in the bid'}>
            <RowText label="Client">{client ?? unread ?? NOT_STATED}</RowText>
          </FieldRow>
          <FieldRow label="Bid title" why="This is the name the bid’s workspace was given when it was logged.">
            <RowText label="Bid title">{bid.title}</RowText>
          </FieldRow>
          <FieldRow label="Reference" why="The bid reference can’t be changed after the bid is logged.">
            <RowText label="Reference">{bid.reference}</RowText>
          </FieldRow>
          <FieldRow label="Received" why="The time the bid document arrived, as you logged it.">
            <RowText label="Received">{formatDateTime(bid.received_at)}</RowText>
          </FieldRow>
          <FieldRow label="Deadline" why="The deadline is recorded only when the bid document states it." note={bid.deadline ? undefined : 'Not in the bid'}>
            <RowText label="Deadline">{deadlineText(bid).replace(/^Deadline /, '')}</RowText>
          </FieldRow>
          <FieldRow label="How to submit" why="The submission method and place are recorded only when the bid document states them." note={(method && method !== 'not_stated') || unread ? undefined : 'Not in the bid'}>
            <RowText label="How to submit">{method && method !== 'not_stated' ? `${METHODS[method] ?? method}${target ? ` · ${target}` : ''}` : unread ?? NOT_STATED}</RowText>
          </FieldRow>
          <ColHead title="What the client asked for" note="Read at Scope" />
          <p className="st-foot">Costing’s Scope station reads the requirements from the bid document and proposes them for the PM to check. They are not listed here.</p>
        </>
      }
      receipt={
        <Receipt
          title="Bid · what was logged"
          card={phone}
          lines={[
            { key: 'client', label: 'Client', value: client ?? unread ?? NOT_STATED },
            { key: 'days', label: 'Days to the deadline', sub: bid.deadline ? 'From today' : undefined, value: days === null ? 'No deadline' : days < 0 ? 'Passed' : days },
            { key: 'gaps', label: 'Values the bid does not say', sub: missing.length > 0 ? missing.join(', ') : undefined, value: missing.length },
          ]}
          summary={{ label: 'Days to the deadline', value: daysWords(days) }}
          action={{ label: 'Confirm the bid', onClick: () => setRead(true), reason: canStart ? null : data.bid.owner_access_required ? NEEDS_ACCESS : assigned ? 'Costing has already started.' : data.setup_required ? ASSIGN_PM_TEXT.setup : ASSIGN_PM_TEXT.noNominees }}
          note="Nothing is saved at this step: the bid was recorded when it was logged. Starting Costing is the next station."
          reference={readRef.links}
        >
          <p className="sl-receipt__note">Costing reads these next. A value the bid does not give stays marked as not known, never zero.</p>
        </Receipt>
      }
    />
  );

  const check = (ok: boolean, title: string, text: string, why: string) => (
    <FieldRow key={title} label={title} bare why={why}>
      <span className="st-line" style={{ border: 0, padding: 0, minHeight: 0 }}>
        <span className={ok ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">{ok ? '✓' : '!'}</span>
        <span className="st-line__body">
          <strong>{title}</strong>
          <span>{text}</span>
        </span>
      </span>
    </FieldRow>
  );
  const checks: ReactNode[] = [
    check(Boolean(client), 'Client and bid reference', `${client ?? (unread ? 'Client not read yet' : 'Client not stated')} · ${bid.reference}`, 'Costing names the client and the bid by these.'),
    check(Boolean(bid.deadline), 'Deadline', bid.deadline ? deadlineCheck(bid, days) : 'Not in the bid', 'Costing shows the deadline beside the price.'),
    check(receipt !== null, 'Bid document', receipt ? receipt.original.filename : unread ?? 'Not read', 'Costing’s Scope station reads the requirements from this document.'),
  ];

  const extras = missing.filter((m) => m !== 'Client' && m !== 'Deadline');
  const rowCount = checks.length + (extras.length > 0 ? 1 : 0);

  const startStation = (
    <StationLayout
      id="station-start"
      label={reviewing ? 'Waiting for the review' : 'Ready to start Costing'}
      title={<span className="sl-work__who">{reviewing ? (phone ? <span><strong>Tola is still reviewing.</strong></span> : 'Tola is still reviewing the RFP') : phone ? <span><strong>Ready to start Costing.</strong> Check and go.</span> : 'Ready to start Costing · check and go'}</span>}
      badge={<Tag tone="done">BID LOGGED</Tag>}
      work={
        <>
          <ColHead title="What Costing will read" note={`${rowCount} checks`} />
          {checks}
          {extras.length > 0 && (
            <FieldRow label="Not in the bid" bare why="These values are not in the bid. They stay marked as not known in Costing and are never filled in.">
              <span className="st-line" style={{ border: 0, padding: 0, minHeight: 0 }}>
                <span className="st-line__mark st-line__mark--held" aria-hidden="true">!</span>
                <span className="st-line__body">
                  <strong>{extras.join(', ')}</strong>
                  <span>Not in the bid. Shown as not known in Costing.</span>
                </span>
              </span>
            </FieldRow>
          )}
          {assigned || done ? (
            <p className="st-foot">{done && view.kind === 'done' ? `Costing has started. ${view.label} costs this bid.` : 'Costing has started for this bid.'}</p>
          ) : reviewing ? (
            <p className="st-foot">{REVIEWING}</p>
          ) : canStart ? (
            <>
              <ColHead title="Who costs it" note="Choose one" />
              <FieldRow label="Costing owner" bare why="The PM you choose becomes this bid’s PM, and the bid’s scope, estimates and costing work starts for them.">
                <ChoiceGroup label="Costing owner" choices={data.nominees.map((n) => ({ value: String(n.id), label: n.open_projects === null || n.open_projects === undefined ? n.label : `${n.label} · ${n.open_projects} open` }))} value={draft.candidate} onChange={(candidate) => setDraft((d) => ({ ...d, candidate }))} />
              </FieldRow>
              {roles.length > 1 && (
                <FieldRow label="Acting as" bare>
                  <ChoiceGroup label="Acting as" choices={roles.map((r) => ({ value: r, label: r }))} value={draft.role} onChange={(r) => setDraft((d) => ({ ...d, role: r }))} />
                </FieldRow>
              )}
              <div className="st-add">
                <TextArea label="Why this person?" limit={REASON_MAX} value={draft.reason} readOnly={busy} error={errors.reason} onChange={(e) => setDraft((d) => ({ ...d, reason: e.target.value }))} />
              </div>
              <p className="st-foot">{missing.length > 0 ? 'A value the bid does not give does not stop Costing. It stays marked as not known there.' : 'Starting Costing creates the Costing work for the chosen PM.'}</p>
            </>
          ) : (
            <p className="st-foot">{data.bid.owner_access_required ? NEEDS_ACCESS : data.setup_required ? ASSIGN_PM_TEXT.setup : ASSIGN_PM_TEXT.noNominees}</p>
          )}
        </>
      }
      receipt={
        <Receipt
          title="Starts · updates as you change"
          card={phone}
          lines={[
            { key: 'work', label: 'Work that starts', sub: 'Scope is the first station', value: 'Costing' },
            { key: 'owner', label: 'Owner', value: chosen ? first(chosen.label) : assigned ? 'Assigned' : 'Choose one' },
            { key: 'closes', label: 'Bid closes', value: bid.deadline ? formatDateTime(bid.deadline) : 'No deadline' },
            { key: 'open', label: 'Open questions', sub: missing.length > 0 ? missing.join(', ') : undefined, value: missing.length },
          ]}
          summary={{ label: 'Owner', value: chosen ? first(chosen.label) : 'Choose one' }}
          action={assigned || done ? undefined : { label: unconfirmed ? ASSIGN_PM_TEXT.checkAgain : 'Start Costing', onClick: start, reason: reviewing ? REVIEWING : canStart ? fieldProblem : 'Costing cannot be started from here yet.', busy, busyLabel: 'Starting…' }}
          note={assigned || done ? 'Costing has started. You will see it in My work.' : `Records you and the time. Creates the Costing work for ${bid.title}. Nothing to upload.`}
          back={
            <Button kind="link" onClick={() => pick('read')}>
              Back to the bid
            </Button>
          }
          reference={startRef.links}
        >
          <p className="sl-receipt__note">Next: Tola starts reading the requirements into a scope list. You will see it in My work.</p>
        </Receipt>
      }
    />
  );

  return (
    <ReceiptProblem.Provider value={problem}>
      {header}
      <div className="work-columns work-columns--lone">
        <div className="work-column">
          {done && (
            <Callout kind="info" announce={false}>
              Costing has started for {bid.title}. <Link href="/my-work">Open My work</Link>
            </Callout>
          )}
          <StationBar page={page} label="Bid stations in order" viewing={viewing} onSelect={pick} />
          {viewing === 'start' ? startStation : readStation}
          {viewing === 'start' ? startRef.drawer : readRef.drawer}
        </div>
      </div>
    </ReceiptProblem.Provider>
  );
}
