'use client';

// F-85 SCR-02 on the live API: /work/[id] and /work/[id]/history for an integer work id (GET /work/{id}, GET /work/{id}/history).
// F-91: the station track, six facts, agent card, reference and started line come from GET /work/{id}/tracking (item.tracking_url);
// history pages older events by the next_before cursor. Only what the API serves is drawn: no agent steps, no placeholder where a part is absent.
// Writes: the controls row (ItemControls, F-87) and a line's own `Actions` slot; both send through useWorkCommand. Access is the backend's answer (404 = missing or not yours).
import Link from 'next/link';
import { createPortal } from 'react-dom';
import { usePathname } from 'next/navigation';
import { Component, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { expectResponse, positiveId } from '@/api/validate';
import { PanelRefreshing } from '@/features/workspace/useWorkCommand';
import { shareReadStamp } from '@/features/workspace/useWriteLock';
import { ApiError } from '@/api/errors';
import {
  AgentAvatar,
  agentKey,
  Breadcrumb,
  buttonClass,
  Button,
  Callout,
  EmptyState,
  FactsStrip,
  formatDayTime,
  GateSlot,
  Money,
  Table,
  PageGate,
  PersonAvatar,
  Segmented,
  Skeleton,
  StationSkeleton,
  StationTrack,
  Tabs,
  Tag,
  useIsPhone,
} from '@/components';
import { DRAWER_PANELS, ReferenceProvider, useReference } from '@/features/costing/ReferenceDrawer';
import { panelFor, panelOf, pslPageOf, PslStationBar, StationViewContext } from '@/features/costing/stationPage';
import { accountsHeading } from '@/features/finance/accounts-stations/AccountsHeader';
import type { Back as AccountsRead } from '@/features/finance/accounts-stations/model';
import { correctItem, invoiceHeading, type InvoiceHeading } from '@/features/finance/invoice-stations/InvoiceHeader';
import { ledgerHeading } from '@/features/finance/ledger-stations/LedgerHeader';
import type { Readback as LedgerReadback } from '@/features/ledger-source/labels';
import { financeHeading, FINANCE_LINES, isFinanceLine } from '@/features/finance/line-stations/heading';
import type { Readback as InvoiceReadback } from '@/features/finance/invoice-stations/model';
import { InvoiceViewContext, useInvoiceView } from '@/features/finance/invoice-stations/view';
import { StationBar } from '@/features/stations/StationBar';
import { StationPickContext, useViewing } from '@/features/stations/viewing';
import type { LineAdapter, LineContext, PanelRef } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';
import { SectionView } from '@/features/workspace/Sections';
import { hasAdapter, loadAdapter } from '@/features/workspace/lines';
import { usePhoneBack } from '@/shell/AppShell';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';
import { SampleLabel } from '@/shell/SampleLabel';
import type { LiveTracking, LiveWorkItem } from '@/api/types';
import { documentHref } from '@/features/projects/moneyModel';

import { ACTOR_TAGS, nextStepKind, STATE_TAGS } from '../labels';
import { NoAccessState, WorkErrorCard } from '../WorkItemStates';
import { DeliveryObservationPanel } from './DeliveryObservationPanel';
import { ItemControls } from './ItemControls';
import { ReplaceBidDocument } from '@/features/rfp/ReplaceBidDocument';
import type { BidDocument } from '@/features/rfp/receivedBids';
import { LineNextStep, LineStationBar, linePageOf, stationFormId } from './LineStations';
import { InvoiceSourceReview } from './InvoiceSourceReview';
import { decisionHref, activityOf, factsOf, historyCaption, historyLine, HISTORY_FILTERS, lineName, safeHref, stationsOf, words } from './model';
import { useLiveHistory } from './useLiveHistory';
import { useLiveTracking } from './useLiveTracking';
import { useLiveWorkItem, type VerifyItem } from './useLiveWorkItem';

import '../work-item.css';

const COSTING_LINE = 'commercial/v1';
// 10 Dec 2026: the Engagement line draws the same station page as Costing (the L04 boards), from the tracking read's stations
const ENGAGEMENT_LINE = 'engagement/v1';
// 10 Dec 2026: Planning (the L05 boards), Log an issue (L06) and Request a change (L07) draw the same station page, each from its own boards
const PLANNING_LINE = 'planning/v1';
// and the Leadership report (the L11 boards)
const LEADERSHIP_LINE = 'pmo-leadership-report/v1';
// and the weekly client report (the L10 boards)
const WEEKLY_LINE = 'pmo-weekly-report/v1';
// 14 Dec 2026: the invoice line (the F01 · Invoicing boards): Prepare, Send and Paid
const INVOICE_LINE = 'pmo-finance/v1';
const STATION_LINES: Record<string, string> = {
  [INVOICE_LINE]: 'Invoice stations in order',
  [ENGAGEMENT_LINE]: 'Engagement stations in order',
  [PLANNING_LINE]: 'Planning stations in order',
  [LEADERSHIP_LINE]: 'Leadership report stations in order',
  [WEEKLY_LINE]: 'Weekly report stations in order',
  'pmo-issues/v1': 'Issue stations in order',
  'pmo-change/v1': 'Change stations in order',
  'pmo-minutes/v1': 'Minutes stations in order',
  'pmo-escalation/v1': 'Escalation stations in order',
  'pmo-emergency/v1': 'Emergency stations in order',
  'delivery-release/v1': 'Release readiness stations in order',
  'delivery-go-live/v1': 'Go-live acceptance stations in order',
  'delivery-hypercare/v1': 'Hypercare stations in order',
  'delivery-handover/v1': 'Support handover stations in order',
  'delivery-archive/v1': 'Project archive stations in order',
  'delivery-closure/v1': 'Project closure stations in order',
  'finance-ledger/v1': 'Ledger stations in order',
  'finance-accounts/v1': 'Management accounts stations in order',
  // 14 Dec 2026: the Finance lines of the FL4, FL5 and FL8 boards
  'finance-ppe/v1': 'Fixed asset stations in order',
  'finance-schedules/v1': 'Schedule stations in order',
  'finance-forecast/v1': 'Cash forecast stations in order',
  // 14 Dec 2026 (FL6 and FL7 boards): the payroll line's seven stations and the business-unit report's eight
  'finance-payroll/v1': 'Payroll stations in order',
  'finance-bu/v1': 'Business-unit report stations in order',
};
// 14 Dec 2026 (FL2 and FL3 boards): the panels whose station pages draw their own records, so the plain sections are left out beside them
const STATION_RECORDS = new Set(['weekly-report', 'incumbent-reference', 'accounting', 'ledger-stations']);
/** The engine panels the two Finance lines' station panels replace; they come back only for a run that was stopped (recovery). */
const ENGINE_PANELS: Record<string, string[]> = { 'finance-payroll/v1': ['payroll-operations'], 'finance-bu/v1': ['business-units'] };
const stationLine = (line: string) => Object.hasOwn(STATION_LINES, line);
const UNAVAILABLE = 'This record is unavailable.';
const PANEL_NOT_YOURS = 'Some details on this work aren’t available to your role.';

/** The page's error words (spec): 404 and 403 say one thing; a 403 that is a stale session token is not "no access". */
function ErrorState({ error, pathname, onRetry, what }: { error: ApiError; pathname: string; onRetry: () => void; what: string }) {
  if (error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
  if (error.kind === 'not_found') {
    return (
      <section className="psl-panel work-noaccess" aria-labelledby="work-unavailable">
        <div className="psl-panel__body">
          <Tag tone="neutral" className="work-noaccess__tag">
            NO ACCESS
          </Tag>
          <h1 id="work-unavailable" className="shell-title">
            {UNAVAILABLE}
          </h1>
          <p>
            <Link className={buttonClass('dark', 'lg')} href="/my-work">
              Back to my queue
            </Link>
          </p>
        </div>
      </section>
    );
  }
  if (error.kind === 'forbidden') return <NoAccessState />;
  const message =
    error.kind === 'csrf'
      ? 'Refresh your session and try again.'
      : error.kind === 'rate_limited' || error.kind === 'read_limited' || error.status === 503
        ? 'Try again shortly.'
        : error.kind === 'network'
          ? error.message
          : `We couldn’t load ${what}. Your work is safe; nothing was changed.`;
  return <WorkErrorCard message={message} error={error} onRetry={onRetry} />;
}

function Tabs2({ base, tab }: { base: string; tab: 'overview' | 'history' }) {
  return (
    <Tabs
      label="Work item"
      className="work-tabs"
      selected={tab}
      tabs={[
        { key: 'overview', label: 'Overview', href: base },
        { key: 'history', label: 'History', href: `${base}/history` },
      ]}
    />
  );
}

/** What the read says in the owner's place when no one holds the step: not a person's name. */
const NO_PERSON = new Set(['Unassigned', 'No action required']);

/** 10 Dec 2026: the project and its client, then the project's own PM; the person the work waits on is named as that, never as PM. */
export function headerSubtitle(item: LiveWorkItem): string {
  const project = item.project;
  const waiting = item.owner && !NO_PERSON.has(item.owner) && item.owner !== project?.pm ? `Waiting on ${item.owner}` : null;
  return [project?.title ?? item.reference, project?.client, project?.pm ? `PM ${project.pm}` : null, waiting].filter(Boolean).join(' · ');
}

/** The reason a work is held, without a code such as STALE_VERSION in front of it. */
export const plainBlocker = (text: string): string => {
  const words = text.replace(/^[A-Z][A-Z_]{3,}:\s*/, '');
  return HOLD_WORDS[words] ?? words;
};
/** Hold sentences the line's engine words for itself, said the way a person would (never a raw hold code). */
const HOLD_WORDS: Record<string, string> = {
  'Current configured supplied evidence required': 'Chidi needs a current, checked source for this month before the line can move on.',
  'Current configured intake evidence required': 'The records this started from are missing or too old, so they have to be read again.',
};
/** A finished line is not stuck: its hold text is never shown once the work is verified (Done). */
const showsBlocker = <T extends { blocker: string | null; state: string }>(item: T): item is T & { blocker: string } => !!item.blocker && item.state !== 'verified';

/** "With Ada Okafor"; when nobody has taken the step yet, the role the line says does it ("With the PMO Lead"), never "With Unassigned". */
export function withWhom(owner: string, tracking: LiveTracking | null): string {
  if (owner === 'No action required') return owner;
  if (owner !== 'Unassigned') return `With ${owner}`;
  const line = tracking?.line;
  const role = line?.stations.find((s) => s.key === line.current_station)?.role;
  return role ? `With ${role}` : 'Not assigned yet';
}

function Header({ item, tracking, base, tab, controls, turn, automatic = null, heading = null }: { item: LiveWorkItem; tracking: LiveTracking | null; base: string; tab: 'overview' | 'history'; /** The More actions button, drawn in the header on a page in the Live receipt layout. */ controls?: ReactNode; /** On the Costing line: whether it is this reader's turn (null until the line has been read). */ turn?: boolean | null; /** The automatic Costing station's own tag. */ automatic?: string | null; /** 14 Dec 2026: a line's own title, subtitle, breadcrumb and tag (the invoice line's "Invoice"). */ heading?: InvoiceHeading | null }) {
  const phone = useIsPhone();
  const tag = STATE_TAGS[item.state];
  const tagEl = (
    <Tag tone={tag.tone} className="work-state">
      {tag.text}
    </Tag>
  );
  const sub = (
    <div className="work-sub">
      <span>{item.status_label}</span>
      {item.owner !== null && <span>{withWhom(item.owner, tracking)}</span>}
      {tracking && (
        <span>
          Started by {tracking.started_by} · <time dateTime={tracking.started_at}>{formatDayTime(tracking.started_at)}</time>
        </span>
      )}
      <span>
        Updated <time dateTime={item.updated_at}>{formatDayTime(item.updated_at)}</time>
      </span>
      {/* INV-SAMPLE: the record says it is sample data (tag shown only when switched on) */}
      <SampleLabel show={item.sample} />
    </div>
  );
  const tabs = heading && !heading.tabs ? null : <Tabs2 base={base} tab={tab} />;
  if (controls) {
    // 7 Dec 2026 (Live receipt): the title and its subtitle on the left; the badge, Overview | History and More actions on the right
    const subtitle = heading ? heading.subtitle : headerSubtitle(item);
    const title = heading ? heading.title : item.title;
    const badge = heading ? heading.badge : automatic ? <Tag tone={automatic.endsWith('DONE') ? 'done' : 'waiting'} className="work-state">{automatic}</Tag> : turn !== null && turn !== undefined && <Tag tone={turn ? 'person' : 'waiting'} className="work-state">{turn ? 'YOUR TURN' : 'WAITING'}</Tag>;
    const more = heading && !heading.tabs ? null : controls;
    if (phone) {
      // the phone board: title with the three-dot button at its right, the subtitle, the badges, then Overview | History as a full-width toggle
      return (
        <header className="work-header work-header--end sl-header sl-header--phone">
          <div className="sl-header__row">
            <h1 className="shell-title">{title}</h1>
            {more}
          </div>
          {subtitle && <p className="sl-header__sub">{subtitle}</p>}
          <div className="sl-header__right">
            <SampleLabel show={item.sample} />
            {badge}
          </div>
          {tabs}
        </header>
      );
    }
    return (
      <header className="work-header work-header--end sl-header">
        {!phone && (heading ? <Breadcrumb items={heading.crumbs} current={<span>{heading.current}</span>} /> : <Breadcrumb items={[{ label: 'My work', href: '/my-work' }, { label: lineName(item.line) }]} current={<span>Work {item.id}{item.reference ? ` · ${item.reference}` : ''}</span>} />)}
        <div className="sl-header__row">
          <div className="sl-header__title">
            <h1 className="shell-title">{title}</h1>
            {subtitle && <p className="sl-header__sub">{subtitle}</p>}
          </div>
          <div className="sl-header__right">
            <SampleLabel show={item.sample} />
            {badge}
            {tabs}
            {more}
          </div>
        </div>
      </header>
    );
  }
  return (
    <header className="work-header work-header--end">
      {!phone && (
        <div className="work-crumbrow">
          <Breadcrumb items={[{ label: 'My work', href: '/my-work' }, { label: lineName(item.line) }]} current={<span>Work {item.id}{item.reference ? ` · ${item.reference}` : ''}</span>} />
          <div className="work-crumbright">{tabs}{controls}</div>
        </div>
      )}
      <div className="work-titleline">
        <h1 className="shell-title">{item.title}</h1>
        {!phone && tagEl}
      </div>
      {phone && (
        <div className="work-tagline">
          {tagEl}
          {tabs}
          {controls}
        </div>
      )}
      {sub}
    </header>
  );
}

/** One panel through its adapter; a key with no adapter has nothing to draw and is left out.
 *  A failed re-read keeps the last good readback on screen with a warning above it: the line's `Actions` stays mounted, so a
 *  command lock it holds (an uncertain result at this revision) survives the failed read and Try again. */
/** The panels of the Costing line that only back the drawer: the rates, the discount and the client's response. */
const REFERENCE_ONLY = new Set(['project-rates', 'proposal-discount', 'commercial-response']);

type PanelData = { adapter: LineAdapter; sections: Section[]; readback: unknown };
type ReloadItem = (verify?: VerifyItem) => Promise<LiveWorkItem | null>;

async function fetchPanel(panel: PanelRef, ctx: LineContext): Promise<PanelData> {
  const adapter = await loadAdapter(panel.key);
  if (!adapter) throw new Error('Unavailable panel.');
  const readback = await adapter.read(panel, ctx);
  // The read-only invoice adapter deliberately omits an unavailable invoice.
  expectResponse(readback != null || (panel.key === 'invoice' && readback === null && !adapter.Actions));
  const sections = adapter.sections(readback, ctx);
  expectResponse(Array.isArray(sections));
  return { adapter, readback, sections };
}

// Each GET yields new panel objects. Share only that response's post-write read with its rendering effect.
const verification = new WeakMap<PanelRef, Promise<PanelData>>();
function contextOf(item: LiveWorkItem): LineContext {
  const context = { workId: item.id, caseId: item.case_id, revision: item.revision, caseRevision: item.case_revision, state: item.state };
  shareReadStamp(item, context);
  return context;
}

/** What a panel's read belongs to: the same text means the same tokens for a save. */
const recordOf = (ctx: LineContext) => JSON.stringify([ctx.revision, ctx.caseRevision, ctx.state]);
/** A panel read still unanswered after this long no longer holds back the next one. */
const PANEL_STUCK_MS = 60_000;

function PanelView({ panel, ctx, reloadItem, onAccessLost, onRead, onFail, pending = false, lead = false }: { panel: PanelRef; ctx: LineContext; reloadItem: ReloadItem; onAccessLost: (error: ApiError) => void; onRead?: (key: string, readback: unknown) => void; /** The panel's read failed or is not this reader's. */ onFail?: (key: string) => void; /** 7 Dec 2026: the Costing line's page before its SOW read says which layout it is in: nothing is drawn on the page yet (no card, no skeleton card). */ pending?: boolean; lead?: boolean }) {
  const ref = useReference();
  const viewing = useContext(StationViewContext);
  // The parent keys this component by case and panel route. A revision change is a
  // refresh of the same form: keep its draft, but never pair old data with new tokens.
  const [ready, setReady] = useState<(PanelData & { ctx: LineContext }) | null>(null);
  const adapter = ready?.adapter;
  const [failed, setFailed] = useState(false);
  // A newer read of the same revision and state says nothing the forms must wait for; a failed one, or a newer record, does.
  const refreshing = ready !== null && ready.ctx !== ctx && (failed || recordOf(ready.ctx) !== recordOf(ctx));
  // 404 and 403 on a panel read are the backend's access answer for this reader ("missing or not yours"): not an error to retry
  const [notYours, setNotYours] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const { caseId } = ctx;
  const commands = useMemo(() => (adapter && ready ? (adapter.commands?.(ready.readback, ready.ctx) ?? []) : []), [adapter, ready]);
  // Panel adapters may not support cancellation. Discard superseded answers even
  // when the most recent read was a refusal or the panel has been unmounted.
  const generation = useRef(0);
  // The read still on its way: a refresh of the same record lets it finish and is read once after it.
  const running = useRef<{ record: string; since: number; again: boolean } | null>(null);
  useEffect(() => () => { generation.current++; running.current = null; }, []);
  const readPanel = useCallback(async () => {
    if (!hasAdapter(panel.key)) return;
    const shared = verification.get(panel);
    const record = recordOf(ctx);
    const current = running.current;
    // a save's own re-read, a newer record and a read that never came back each start afresh
    if (!shared && current?.record === record && Date.now() - current.since < PANEL_STUCK_MS) {
      current.again = true;
      return;
    }
    const own = { record, since: Date.now(), again: false };
    running.current = own;
    const ticket = ++generation.current;
    const readOwed = () => {
      if (running.current !== own) return;
      running.current = null;
      if (own.again) setAttempt((n) => n + 1);
    };
    try {
      const { adapter, readback, sections } = await (shared ?? fetchPanel(panel, ctx));
      if (ticket !== generation.current) return;
      verification.delete(panel);
      generation.current++;
      setReady({ adapter, sections, readback, ctx });
      onRead?.(panel.key, readback);
      setFailed(false);
      setNotYours(false);
      readOwed();
    } catch (error: unknown) {
      if (ticket !== generation.current) return;
      generation.current++;
      verification.delete(panel);
      const kind = (error as Partial<ApiError> | null)?.kind;
      if (kind === 'not_found' || kind === 'forbidden' || kind === 'unauthenticated') {
        running.current = null;
        setReady(null);
        setFailed(false);
        setNotYours(true);
        onRead?.(panel.key, undefined);
        if (kind === 'unauthenticated') onAccessLost(error as ApiError);
      } else {
        setFailed(true);
        readOwed();
      }
      onFail?.(panel.key);
      return;
    }
  }, [panel, ctx, onRead, onFail, onAccessLost]);
  const reloadPanel = useCallback(() => reloadItem(async fresh => {
    const next = fresh.panels.find(p => p.key === panel.key && p.url === panel.url);
    if (!next || fresh.case_id !== caseId) return false;
    const read = fetchPanel(next, contextOf(fresh));
    verification.set(next, read);
    try {
      await read;
      return true;
    } catch {
      return false;
    }
  }), [reloadItem, panel, caseId]);

  // 13 Dec 2026 (finding 59): a reference panel (the drawer's records) that fails to read is tried once more by itself and, if it still
  // fails, left out; the reader never sees "We couldn’t load this part of the page" for a record they only look things up in.
  const reference = REFERENCE_ONLY.has(panel.key);
  const retried = useRef(false);
  useEffect(() => {
    if (!failed || !reference || retried.current) return;
    retried.current = true;
    const timer = setTimeout(() => void readPanel(), 3000);
    return () => clearTimeout(timer);
  }, [failed, reference, readPanel]);

  useEffect(() => {
    // a new item read (poll), a Try again or a read owed from while one was running reads the panel again
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void readPanel();
  }, [readPanel, attempt]);

  if (!hasAdapter(panel.key)) return null;
  const Actions = adapter?.Actions;
  // the first read holds the page's gate; a panel still waiting after the ceiling keeps a placeholder card in its place
  const settled = ready !== null || failed || notYours;
  // the station page's own panel, still waiting after the gate opened, keeps the station layout's shape (never a skeleton card)
  const station = ref !== null && viewing !== null && panelOf(viewing) === panel.key;
  if (!settled) return (
    <>
      <GateSlot />
      {/* a station page's own records (the ledger's two panels) draw nothing of their own while a station is on screen, so a panel still reading
          keeps no grey card under the station bar (21 Dec 2026) */}
      {station ? <StationSkeleton bar={false} /> : ref === null && !(viewing !== null && STATION_RECORDS.has(panel.key)) && <Skeleton widths={[40, 90, 70]} />}
    </>
  );
  if (pending && panel.key !== 'sow') return null;
  // the client's response panel joins the drawer only on a page in PSL's layout (a station is on screen); elsewhere it draws as it always did
  const drawn = ref !== null && DRAWER_PANELS.has(panel.key) && (panel.key !== 'commercial-response' || viewing !== null);
  const drawer = drawn ? (ref?.target(panel.key) ?? null) : null;
  // 7 Dec 2026: on the Costing line's page a panel this reader may not see says so in the reference drawer, not as a line on the page
  if (notYours) return drawn ? drawer && createPortal(<p className="work-panel-hidden">{PANEL_NOT_YOURS}</p>, drawer) : <p className="work-panel-hidden">{PANEL_NOT_YOURS}</p>;
  // the weekly report's station pages draw its records themselves
  const sections = viewing !== null && STATION_RECORDS.has(panel.key) ? [] : ready?.sections.map((section) => <SectionView key={section.key} section={section} level={2} />);
  const actions = ready && Actions && (
    <PanelBoundary>
      <PanelRefreshing.Provider value={refreshing}>
        <Actions
          readback={ready.readback}
          ctx={ready.ctx}
          commands={commands}
          onAccessLost={onAccessLost}
          reload={reloadPanel}
        />
      </PanelRefreshing.Provider>
    </PanelBoundary>
  );
  if (ref && drawn) {
    // the Costing line's page: the station's own panels draw their form on the page, everything else sits in the reference drawer
    const onPage = panel.key === 'sow' || panel.key === 'commercial-decisions';
    // the client's response form draws on the Client signs station when it is on screen; its records stay in the drawer
    const slot = panel.key === 'commercial-response' ? (ref.target('signs-form') ?? null) : null;
    const notice = failed && !reference && (
      <Callout kind="warning">
        We couldn’t load this part of the page.{' '}
        <Button kind="secondary" size="sm" onClick={() => { setFailed(false); setAttempt((n) => n + 1); }}>
          Try again
        </Button>
      </Callout>
    );
    return (
      <>
        {onPage && notice}
        {onPage && actions}
        {slot && createPortal(actions, slot)}
        {drawer && createPortal(<div className="work-panel">{!onPage && notice}{sections}{!onPage && !slot && actions}</div>, drawer)}
      </>
    );
  }
  return (
    // the panel's own box, so a line's Next step button can take the reader to it (6 Dec 2026)
    <div id={stationFormId(panel.key)} className="work-panel">
      {failed && !reference && (
        <Callout kind="warning">
          We couldn’t load this part of the page.{' '}
          <Button
            kind="secondary"
            size="sm"
            onClick={() => {
              setFailed(false);
              setAttempt((n) => n + 1);
            }}
          >
            Try again
          </Button>
        </Callout>
      )}
      {/* the current station's panel draws its form first, then its reference cards (6 Dec 2026) */}
      {!lead && sections}
      {actions}
      {lead && sections}
    </div>
  );
}

/** A line's write form that fails to draw takes only itself down: the page and the panel's sections stay. */
class PanelBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <Callout kind="warning">We couldn’t show these controls. Reload the page to try again.</Callout> : this.props.children;
  }
}

const BUSY = new Set<ApiError['kind']>(['rate_limited', 'read_limited']);
const isBusy = (error: ApiError) => BUSY.has(error.kind) || error.status === 503;

/** The station track with who holds each station, and the six facts. Nothing when the item has no tracking_url; one callout when the read failed and there is no earlier read. */
function TrackingBlock({ item, tracking, error, onRetry }: { item: LiveWorkItem; tracking: LiveTracking | null; error: ApiError | null; onRetry: () => void }) {
  if (item.tracking_url === null) return null;
  if (!tracking) {
    return error === null ? (
      <>
        <GateSlot />
        <Skeleton widths={[90, 60]} />
      </>
    ) : (
      <Callout kind="warning">
        We couldn’t load where this work is held.{isBusy(error) && ' Try again shortly.'}{' '}
        <Button kind="secondary" size="sm" onClick={onRetry}>
          Try again
        </Button>
      </Callout>
    );
  }
  const stations = stationsOf(tracking, item);
  return (
    <>
      {stations.length > 0 && (
        <section className="work-track" aria-label="Stations">
          <StationTrack stations={stations} />
        </section>
      )}
      <FactsStrip facts={factsOf(tracking)} label="Facts" className="work-facts" paidNote={null} />
    </>
  );
}

/** The agent on this item: its name and picture, what it is doing (the activity line, else progress) and its last recorded activity. No steps. */
function AgentCard({ item, tracking }: { item: LiveWorkItem; tracking: LiveTracking | null }) {
  const activity = activityOf(item);
  const last = tracking?.last_activity ?? null;
  if (!item.agent && !activity && !last) return null;
  const key = agentKey(item.agent);
  return (
    <section className="psl-agent work-agent" aria-label="Agent at work">
      {item.agent && (
        <div className="psl-agent__head">
          {key ? <AgentAvatar agent={key} working={item.current_activity?.watching === true} /> : <PersonAvatar name={item.agent} />}
          <span>
            <strong>{item.agent}</strong>
          </span>
        </div>
      )}
      {(activity || last) && (
        <div className="work-agent__body">
          {activity && (
            <p className="work-plain">
              {activity.text}
              {activity.updatedAt && (
                <>
                  {' '}
                  <span className="work-note">
                    Updated <time dateTime={activity.updatedAt}>{formatDayTime(activity.updatedAt)}</time>
                  </span>
                </>
              )}
            </p>
          )}
          {last && (
            <p className="work-note">
              Last activity: {/^act ?03$/i.test(last.kind) ? 'Coordinator' : words(last.kind)} · {words(last.status)} · <time dateTime={last.at}>{formatDayTime(last.at)}</time>
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function RecipientAggregate({ workId, report, reload, lose }: {
  workId: number;
  report: NonNullable<LiveWorkItem['aggregate']>;
  reload: ReloadItem;
  lose: (error: ApiError) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const confirm = async () => {
    if (busy || report.receipt_id !== null) return;
    setBusy(true);
    setError('');
    try {
      const receipt = await call(liveApi.POST('/api/v1/work/{work_id}/aggregate-receipt', {
        params: { path: { work_id: workId }, ...csrfHeader }, body: { publication_id: report.report_id },
      }));
      expectResponse(receipt.publication_id === report.report_id && positiveId(receipt.receipt_id));
      const fresh = await reload();
      if (fresh?.aggregate?.receipt_id !== receipt.receipt_id) setError('Refresh the report to check your receipt.');
    } catch (caught) {
      if (caught instanceof ApiError && ['unauthenticated', 'forbidden', 'not_found'].includes(caught.kind)) lose(caught);
      else setError('We could not confirm your receipt. Refresh the report and try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="psl-panel" aria-labelledby="aggregate-title">
      <h2 className="psl-panel__head" id="aggregate-title">Business unit totals for {report.period}</h2>
      <div className="psl-panel__body ws-section__body">
        <Table
          caption="Published totals by business unit"
          rows={Object.entries(report.values)}
          rowKey={([unit]) => unit}
          empty="No totals were published."
          wrapClassName="ws-tablewrap"
          tableClassName="ws-table"
          columns={[
            { key: 'unit', header: 'Business unit', cell: ([unit]) => unit },
            { key: 'value', header: `Amount (${report.currency})`, num: true, cell: ([, value]) => <Money value={String(value)} sign={false} /> },
          ]}
        />
        {report.receipt_id === null ? (
          <div className="wr-buttons">
            <Tag tone="waiting">Awaiting your receipt</Tag>
            <Button busy={busy} disabled={busy} onClick={() => void confirm()}>Confirm receipt</Button>
          </div>
        ) : <Tag tone="done">Receipt confirmed (#{report.receipt_id})</Tag>}
        {error && <Callout kind="problem">{error}</Callout>}
      </div>
    </section>
  );
}

function Overview({
  item,
  ctx,
  reload,
  lose,
  tracking,
  trackingError,
  retryTracking,
  reads,
  onRead,
  onReadFailed,
}: {
  reads: Record<string, unknown>;
  onRead: (key: string, readback: unknown) => void;
  onReadFailed: (key: string) => void;
  item: LiveWorkItem;
  ctx: LineContext;
  reload: ReloadItem;
  lose: (error: ApiError) => void;
  tracking: LiveTracking | null;
  trackingError: ApiError | null;
  retryTracking: () => void;
}) {
  const outputHref = item.line === 'pmo-finance/v1' ? documentHref(item.output_url ?? '') : safeHref(item.output_url);
  // 6 Dec 2026 ("Yes, all lines"): every line's own stations and one real next step replace the generic five steps and figures
  // (the tracking read's `line`). On PSL's Costing line the SOW read (psl_layout) says more, and its current station's form comes
  // first. A line that serves no stations keeps the generic top.
  const costing = pslPageOf(reads.sow);
  // 7 Dec 2026 (Live receipt): the station page on screen is the current one until the reader picks another in the block bar
  const [picked, setPicked] = useState<string | null>(null);
  // when a press moves the line on (Record outcome), the page follows to the new current station instead of staying on the one picked (9 Dec 2026)
  const [seenCurrent, setSeenCurrent] = useState<string | null>(costing?.current ?? null);
  if (costing && (costing.current ?? null) !== seenCurrent) {
    setSeenCurrent(costing.current ?? null);
    setPicked(null);
  }
  // Remember only the selected station during a refresh, never its old permissions or header data.
  const viewing = costing ? (picked ?? costing.current ?? costing.stations[costing.stations.length - 1]?.key ?? null)
    : (reads.sow === undefined && item.panels.some(p => p.key === 'sow') ? picked ?? seenCurrent : null);
  // the Costing line draws its More actions button in the header
  const inHeader = item.line === COSTING_LINE;
  const sourceCheck = item.line === 'pmo-finance/v1' && (item.invoice_check === 'review' ||
    item.invoice_check === 'paused' || (!item.invoice_check && item.blocker?.includes('source findings')));
  // the SOW read says whether this Costing line is in PSL's layout; until it answers (or fails) nothing else is drawn on the page
  const [sowFailed, setSowFailed] = useState(false);
  const onFail = useCallback((key: string) => {
    if (key === 'sow') setSowFailed(true);
    onReadFailed(key);
  }, [onReadFailed]);
  const pending = inHeader && reads.sow === undefined && !sowFailed && item.panels.some((p) => p.key === 'sow');
  const sowBid = (reads.sow as { bid_document?: BidDocument | null } | undefined)?.bid_document ?? null;
  const page = costing ?? linePageOf(tracking);
  const engage = stationLine(item.line) ? page : null;
  const waitingForTrack = stationLine(item.line) && !!item.tracking_url && !tracking && !trackingError;
  // The last row of stations read stays while tracking is read again or fails: its names and progress, never its "your turn" or next step.
  const [seenTracking, setSeenTracking] = useState(tracking);
  if (tracking && tracking !== seenTracking) setSeenTracking(tracking);
  const last = !tracking && stationLine(item.line) ? linePageOf(seenTracking) : null;
  const held = last && { ...last, next: { ...last.next, for_you: false, target: null, button: null } };
  const bar = engage ?? held;
  // Whose turn it is hides the "stuck" banner; once tracking has failed nobody is told it is their turn, so the reason stays.
  const yours = engage ? engage.next.for_you : !trackingError && !!last?.next.for_you;
  const [engageViewing, setEngageViewing] = useViewing(engage, waitingForTrack || held !== null);
  // 14 Dec 2026: the invoice line's station words come from its own read; while "Correct this invoice" is open there is no station row
  const invoice = item.line === INVOICE_LINE ? (reads['invoice-stations'] as InvoiceReadback | undefined) : undefined;
  const financeTexts = isFinanceLine(item.line) ? (reads[FINANCE_LINES[item.line].panel] as { st?: { texts?: Record<string, string | null> } } | undefined)?.st?.texts : undefined;
  const { correcting } = useInvoiceView();
  const first = costing ? panelFor(costing, picked) : (page?.next.target ?? null);
  const panels = first ? [...item.panels.filter((p) => p.key === first), ...item.panels.filter((p) => p.key !== first)] : item.panels;
  const controls = <ItemControls item={item} reload={reload} onAccessLost={lose} />;
  const invoiceReview = item.line===INVOICE_LINE && item.tasks.find(t=>t.kind==='factory_review' && t.status==='open');
  const reviewHref = invoiceReview ? decisionHref(item.id,invoiceReview) : null;
  if (item.aggregate && item.panels.length === 0) {
    return <RecipientAggregate key={item.aggregate.report_id} workId={item.id} report={item.aggregate} reload={reload} lose={lose} />;
  }
  // A line with stations keeps one page from its first read: a slow or failed tracking read never moves the panel a person is typing in.
  if (bar || waitingForTrack) {
    // 10 Dec 2026 (L04 boards): the station bar, then the one station on screen (the engagement panel draws it); the engagement's records are behind Reference
    return (
      <div className="work-columns work-columns--lone">
        <div className="work-column">
          {bar ? !(item.line === INVOICE_LINE && correcting) && <StationBar page={bar} label={STATION_LINES[item.line]} viewing={engageViewing} onSelect={setEngageViewing} texts={invoice?.texts ?? financeTexts} /> : (
            <>
              <GateSlot />
              <div className="cmp-pageskel__stations" aria-hidden="true">
                {Array.from({ length: 9 }, (_, i) => <span key={i} className="psl-skel" />)}
              </div>
            </>
          )}
          {held && trackingError && <TrackingBlock item={item} tracking={null} error={trackingError} onRetry={retryTracking} />}
          {/* on the person's own turn the station is the instruction, so no "stuck" banner (except the PM's own "No owner yet"); the weekly report says "sources changed" itself, with its button, on the station; its other holds read plainly */}
          {/* 10 Dec 2026: while the factory hands Planning's plan to delivery by itself there is nothing stuck and nothing for the person to do */}
          {/* the invoice line says why it is held on its Prepare station, in words, with what to do */}
          {bar && showsBlocker(item) && item.line !== INVOICE_LINE && !(item.line === PLANNING_LINE && bar.current === 'handoff') && !(yours && !item.blocker.startsWith('No owner yet')) && !(item.line === WEEKLY_LINE && (reads['weekly-report'] as { sources_changed?: boolean } | undefined)?.sources_changed) && (
            <Callout kind="warning" announce={false} className="work-next">
              {item.line === WEEKLY_LINE ? <strong>On hold.</strong> : <strong>Why it is stuck.</strong>} {plainBlocker(item.blocker)}
            </Callout>
          )}
          {sourceCheck && <InvoiceSourceReview key={`${item.id}-${item.revision}-${item.invoice_check}`} id={item.id}
            paused={item.invoice_check === 'paused'} reload={reload} />}
          {!correcting && reviewHref && <Link className="psl-link cmp-target" href={reviewHref}>
            Review the billing reference, return or reject this invoice
          </Link>}
          {!correcting && item.line===INVOICE_LINE && outputHref && <Link className="psl-link cmp-target" href={outputHref}>
            Open issued invoice and delivery history
          </Link>}
          <StationPickContext.Provider key="panels" value={setEngageViewing}>
            <StationViewContext.Provider value={engageViewing}>
              {item.panels
                .filter((panel) => !(ENGINE_PANELS[item.line]?.includes(panel.key) && item.state !== 'cancelled' && item.state !== 'followup_needed'))
                .map((panel) => (
                  <PanelView key={JSON.stringify([panel.key, panel.url])} panel={panel} ctx={ctx} reloadItem={reload} onAccessLost={lose} onRead={onRead} onFail={onFail} lead={false} />
                ))}
            </StationViewContext.Provider>
          </StationPickContext.Provider>
          <DeliveryObservationPanel key="delivery" item={item} tracking={tracking} reload={reload} onAccessLost={lose} />
        </div>
      </div>
    );
  }
  if (inHeader) {
    // 7 Dec 2026 (Live receipt): the Costing line's page is the station bar and the station's two panels; the rest is in the reference drawer
    return (
      <div className="work-columns work-columns--lone">
        <div className="work-column">
          {/* 7 Dec 2026: header, station bar, the work and the receipt only. What the line waits for is the current station's receipt line;
              the agent, the observation and the bid document are behind Reference. */}
          {/* 7 Dec 2026: the bar is drawn only from the SOW read (never a guessed current station from the tracking read); until it is in, a
              neutral bar and the two columns' shapes stand in. A line not in PSL's layout keeps the shared bar from its tracking read. */}
          {costing ? <PslStationBar page={costing} viewing={viewing} onSelect={setPicked} /> : pending ? <StationSkeleton /> : page ? <LineStationBar page={page} /> : null}
          {!costing && !pending && showsBlocker(item) && (
            <Callout kind="warning" announce={false} className="work-next">
              <strong>Why it is stuck.</strong> {plainBlocker(item.blocker)}
            </Callout>
          )}
          <StationViewContext.Provider value={viewing}>
            <ReferenceProvider
              extra={
                <>
                  {costing && sowBid && <ReplaceBidDocument doc={sowBid} reload={reload} />}
                  <AgentCard item={item} tracking={tracking} />
                  <DeliveryObservationPanel item={item} tracking={tracking} reload={reload} onAccessLost={lose} />
                </>
              }
            >
              {item.panels.map((panel) => (
                <PanelView key={JSON.stringify([panel.key, panel.url])} panel={panel} ctx={ctx} reloadItem={reload} onAccessLost={lose} onRead={onRead} onFail={onFail} pending={pending && viewing === null} lead={false} />
              ))}
            </ReferenceProvider>
          </StationViewContext.Provider>
        </div>
      </div>
    );
  }
  return (
    <div className="work-columns work-columns--lone">
      <div className="work-column">
        {costing ? <PslStationBar page={costing} viewing={viewing} onSelect={setPicked} /> : page ? <LineStationBar page={page} /> : <TrackingBlock item={item} tracking={tracking} error={trackingError} onRetry={retryTracking} />}
        {sourceCheck && <InvoiceSourceReview key={`${item.id}-${item.revision}-${item.invoice_check}`} id={item.id}
          paused={item.invoice_check === 'paused'} reload={reload} />}
        {sourceCheck && controls}
        {!sourceCheck && page && !(costing?.next.for_you) && <LineNextStep page={costing ? { ...costing, next: { ...costing.next, target: null, button: null } } : page} more={inHeader ? undefined : controls} />}
        {costing && sowBid && <ReplaceBidDocument doc={sowBid} reload={reload} />}
        <AgentCard item={item} tracking={tracking} />
        {!sourceCheck && !page && !inHeader && !stationLine(item.line) && controls}
        <DeliveryObservationPanel key="delivery" item={item} tracking={tracking} reload={reload} onAccessLost={lose} />
        {!sourceCheck && showsBlocker(item) && (
          <Callout kind="warning" announce={false} className="work-next">
            <strong>Why it is stuck.</strong> {plainBlocker(item.blocker)}
          </Callout>
        )}
        {!sourceCheck && !page && item.next_step && (
          <Callout kind={nextStepKind(item.state)} announce={false} icon={false} className="work-next">
            <strong>Next step.</strong> {item.next_step}
          </Callout>
        )}
        {item.tasks.length > 0 && (
          <section className="psl-panel" aria-labelledby="live-decisions">
            <h2 id="live-decisions" className="psl-panel__head">
              {item.tasks.some(task => task.status === 'open') ? 'Decisions waiting' : 'Decision history'}
            </h2>
            <div className="psl-panel__body ws-section__body">
              <ul className="ws-rows">
              {item.tasks.map((task) => {
                const href = decisionHref(item.id, task);
                return (
                  <li key={task.id} className="ws-row">
                    <span>
                      {task.kind === 'factory_review' ? 'Review' : words(task.kind)} · {task.role} · {words(task.status)}
                    </span>{' '}
                    {href && (
                      <Link className="psl-link cmp-target" href={href}>
                        Open decision
                      </Link>
                    )}
                  </li>
                );
              })}
              </ul>
            </div>
          </section>
        )}
        {outputHref && (
          <p>
            <a className="psl-link cmp-target" href={outputHref}>
              {item.line === 'pmo-finance/v1' ? 'Open invoice' : 'Open the output'}
            </a>
          </p>
        )}
        {/* the same two providers as a line with stations, so a panel stays mounted when the page moves between the two */}
        <StationPickContext.Provider key="panels" value={null}>
          <StationViewContext.Provider value={viewing}>
            {panels.map((panel) => (
              <PanelView key={JSON.stringify([panel.key, panel.url])} panel={panel} ctx={ctx} reloadItem={reload} onAccessLost={lose} onRead={onRead} onFail={onFail} lead={panel.key === first} />
            ))}
          </StationViewContext.Provider>
        </StationPickContext.Provider>
      </div>
    </div>
  );
}

function History({ id }: { id: number }) {
  const { state, kind, setKind, retry, loadOlder } = useLiveHistory(id);
  const list = useRef<HTMLOListElement>(null);
  // the row to focus once older events arrive: the first new one
  const focusFrom = useRef<number | null>(null);
  const count = state.status === 'ready' ? state.items.length : 0;
  useEffect(() => {
    if (focusFrom.current === null || count <= focusFrom.current) return;
    (list.current?.children[focusFrom.current] as HTMLElement | undefined)?.focus();
    focusFrom.current = null;
  }, [count]);

  let body: ReactNode;
  if (state.status === 'loading') body = <LoadingState />;
  else if (state.status === 'error') body = <ErrorState error={state.error} pathname={`/work/${id}/history`} onRetry={() => void retry()} what="this item’s history" />;
  else if (state.items.length === 0) body = <EmptyState title="No changes recorded yet.">Changes appear here as the work moves.</EmptyState>;
  else {
    const failed = typeof state.older === 'object' ? state.older.error : null;
    body = (
      <>
        <ol ref={list} className="work-hcards" aria-label="History, newest first">
          {state.items.map((row) => {
            const line = historyLine(row);
            const tag = ACTOR_TAGS[line.actorKind === 'worker' ? 'agent' : 'person'];
            return (
              <li key={line.entryId} className="work-hcard" tabIndex={-1}>
                <span className="work-hcard__when">
                  <time dateTime={line.at}>{formatDayTime(line.at)}</time>
                </span>
                <span className="work-who">
                  <Tag tone={tag.tone}>{tag.text}</Tag>
                  {line.actor && <span>{line.actor}</span>}
                </span>
                <span className="work-eventline">
                  <strong className="work-event">{line.station}</strong> {line.status}
                </span>
                {line.reason && <span className="work-line">{line.reason}</span>}
                {line.evidenceId !== null && <span className="work-line">Evidence {line.evidenceId}</span>}
              </li>
            );
          })}
        </ol>
        {failed && (
          <Callout kind="warning">{isBusy(failed) ? 'Try again shortly.' : 'We couldn’t load older events. Your work is safe; nothing was changed.'}</Callout>
        )}
        {state.nextBefore !== null && (
          <p>
            <Button
              kind="secondary"
              busy={state.older === 'loading'}
              busyLabel="Loading…"
              onClick={() => {
                focusFrom.current = state.items.length;
                void loadOlder();
              }}
            >
              {failed ? 'Try again' : 'Older events'}
            </Button>
          </p>
        )}
        <p className="work-note">
          {historyCaption(state.items.length, state.nextBefore !== null)} As of <time dateTime={state.asOf}>{formatDayTime(state.asOf)}</time>.
        </p>
      </>
    );
  }
  return (
    <div className="work-column">
      <div className="work-historybar">
        <Segmented label="Show" className="work-filter" value={kind} onChange={setKind} options={HISTORY_FILTERS.map((f) => ({ value: f.kind, label: f.label }))} />
      </div>
      {body}
    </div>
  );
}

/** The frame and the tab's content for a live work id (one item read for both tabs). */
export function LiveWorkItemView({ id, tab }: { id: string; tab: 'overview' | 'history' }) {
  return <WorkItem key={id} workId={Number.parseInt(id, 10)} tab={tab} />;
}

/** A Finance line's title before its own read answers: the line's name, no period, no one named and no state tag. */
function financeLoadingHeading(line: string): InvoiceHeading {
  const own = FINANCE_LINES[line];
  return { title: own.title, subtitle: own.what, crumbs: [{ label: 'Finance', href: '/finance/reports' }], current: own.crumb, badge: null, tabs: true };
}

function WorkItem({ workId, tab }: { workId: number; tab: 'overview' | 'history' }) {
  const { state, retry, reload, lose } = useLiveWorkItem(workId);
  // a new object per read, made here (the frame outlives the tab) so a line's unread lock still matches after History and back
  const readItem = state.status === 'ready' ? state.item : null;
  const ctx: LineContext | null = useMemo(
    () => (readItem ? contextOf(readItem) : null),
    [readItem],
  );
  const tracking = useLiveTracking(workId, readItem?.tracking_url ?? null, state.status === 'ready' ? state.loadedAt : null, lose, readItem?.revision, readItem?.case_id);
  const stamp = readItem && JSON.stringify([readItem.id, readItem.case_id, readItem.line, readItem.revision, readItem.case_revision,
    readItem.state, readItem.panels.map(p => [p.key, p.url])]);
  // `entries` are this record's reads; `kept` are the last ones answered, used only for a page's title while it is read again.
  // A panel in `failed` did not answer: the item's own title stands then, not the line's.
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set());
  const onReadFailed = useCallback((key: string) => setFailed((current) => new Set(current).add(key)), []);
  const [cache, setCache] = useState<{ stamp: string | null; entries: Record<string, unknown>; kept: Record<string, unknown> }>({ stamp, entries: {}, kept: {} });
  if (cache.stamp !== stamp) setCache({ stamp, entries: {}, kept: cache.kept });
  const reads = cache.stamp === stamp ? cache.entries : {};
  const titled = { ...cache.kept, ...reads };
  const onRead = useCallback((key: string, readback: unknown) => setCache(current => {
    if (current.stamp !== stamp || (current.entries[key] === readback && current.kept[key] === readback)) return current;
    const entries = { ...current.entries }, kept = { ...current.kept };
    if (readback === undefined) {
      delete entries[key];
      delete kept[key];
    } else entries[key] = kept[key] = readback;
    return { stamp, entries, kept };
  }), [stamp]);
  const pslPage = pslPageOf(reads.sow) ?? (readItem && (stationLine(readItem.line)) ? linePageOf(tracking.tracking) : null);
  const turn = pslPage?.next.for_you ?? null;
  // the Costing station runs by itself: the header says so (STATION-f-costing: "AUTOMATIC · DONE"), never a bare WAITING
  // a finished Costing says DONE (or CLOSED when it was closed), never "Waiting" or "No action required"
  const finished = pslPage !== null && pslPage.current === null && pslPage.closed ? 'CLOSED' : pslPage !== null && pslPage.current === null ? 'DONE' : null;
  const automatic = finished ?? (readItem?.line === COSTING_LINE && pslPage?.current === 'costing' ? (/^Calculating/.test(pslPage.next.text) ? 'AUTOMATIC · CALCULATING' : /^The cost is calculated/.test(pslPage.next.text) ? 'AUTOMATIC · DONE' : 'AUTOMATIC · WAITING') : null);
  const base = `/work/${workId}`;
  const [correcting, setCorrecting] = useState(false);
  const invoiceView = useMemo(() => ({ correcting, setCorrecting }), [correcting, setCorrecting]);
  const invoiceRead = readItem?.line === INVOICE_LINE ? (reads['invoice-stations'] as InvoiceReadback | undefined) : undefined;
  const accountsRead = readItem?.line === 'finance-accounts/v1' ? (titled['accounting'] as AccountsRead | undefined) : undefined;
  const ledgerRead = readItem?.line === 'finance-ledger/v1' ? (titled['incumbent-reference'] as LedgerReadback | undefined) : undefined;
  const financeRead = readItem && isFinanceLine(readItem.line) ? (titled[FINANCE_LINES[readItem.line].panel] as { st?: Parameters<typeof financeHeading>[1] } | undefined)?.st : undefined;
  const heading = invoiceRead ? invoiceHeading(invoiceRead, correcting, turn, pslPage !== null && pslPage.current === null) : readItem?.line === 'finance-ledger/v1' ? ledgerHeading(ledgerRead, turn, pslPage !== null && pslPage.current === null, readItem.state === 'cancelled') : readItem?.line === 'finance-accounts/v1' ? accountsHeading(accountsRead, turn, pslPage !== null && pslPage.current === null) : financeRead && readItem ? financeHeading(readItem.line, financeRead, turn, pslPage !== null && pslPage.current === null) : tab === 'overview' && readItem && isFinanceLine(readItem.line) && readItem.panels.some(p => p.key === FINANCE_LINES[readItem.line].panel) && !failed.has(FINANCE_LINES[readItem.line].panel) ? financeLoadingHeading(readItem.line) : null;
  const correct = invoiceRead ? correctItem(invoiceRead, () => setCorrecting(true)) : null;
  usePhoneBack(tab === 'history' ? { label: 'Work item', href: base } : { label: 'Queue', href: '/my-work' });

  if (state.status === 'error') return <ErrorState error={state.error} pathname={tab === 'history' ? `${base}/history` : base} onRetry={() => void retry()} what="this work item" />;
  // One gate for the page: the skeleton stays until the item, its tracking and every panel have answered, then all of it is drawn together.
  const ready = state.status === 'ready';
  return (
    <PageGate key={workId} hold={!ready}>
      {ready && (
        <InvoiceViewContext.Provider value={invoiceView}>
          <Header
            item={state.item}
            tracking={tracking.tracking}
            base={base}
            tab={tab}
            controls={state.item.line === COSTING_LINE || stationLine(state.item.line) ? <ItemControls item={state.item} reload={reload} onAccessLost={lose} iconMore extra={correct ? [correct] : undefined} /> : undefined}
            turn={turn}
            automatic={automatic}
            heading={heading}
          />
          {state.refreshFailed && <Callout kind="warning">We couldn’t refresh this item. Showing what we had at {formatDayTime(state.loadedAt)}.</Callout>}
          {tab === 'overview' ? (
            ctx && <Overview key={JSON.stringify([ctx.caseId, state.item.line, state.item.tracking_url])} item={state.item} ctx={ctx} reload={reload} lose={lose} tracking={tracking.tracking} trackingError={tracking.error} retryTracking={() => void tracking.retry()} reads={reads} onRead={onRead} onReadFailed={onReadFailed} />
          ) : (
            <History id={workId} />
          )}
        </InvoiceViewContext.Provider>
      )}
    </PageGate>
  );
}

/** The tab is the path under /work/<id>/: History, else the Overview. */
export function LiveWorkItemLayoutFrame({ id }: { id: string }) {
  const tab = usePathname().split('/')[3] === 'history' ? 'history' : 'overview';
  return <LiveWorkItemView id={id} tab={tab} />;
}
