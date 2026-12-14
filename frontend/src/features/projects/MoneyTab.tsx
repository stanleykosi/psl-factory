'use client';

// F01 Money tab (the PM's view): the billing record made when the client signed the SOW, read only. Each stage shows its
// milestone, planned due date and the plain invoice state the backend sends, and a summary sits beside it. Reads only:
// nothing here totals, rounds, infers or decides (INV-ACCESS, INV-UNKNOWN); a figure the API does not send reads Unknown.
// The stages come from the project read (the PM can read them without Finance); the money read adds due dates, completion
// and the printable invoice, and a refusal of it leaves the stages as they are.
import type { ReactNode } from 'react';

import type { ApiError } from '@/api/errors';
import { EmptyState, Link, Unknown, When } from '@/components';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';

import { clientOf, type Journey } from './model';
import { signedSource, stageAmount, stageRows, stateTag, weekdayDate, type MoneyItem, type StageRow } from './moneyModel';
import { useMoney } from './useMoney';

import './money.css';

const refused = (error: ApiError) => error.kind === 'forbidden' || error.kind === 'not_found';

function Amount({ row }: { row: StageRow }) {
  const text = stageAmount(row.amount, row.currency);
  return text ? <span className="money__amount">{text}</span> : <Unknown />;
}

function StateTag({ row }: { row: StageRow }) {
  const { tone, text } = stateTag(row.state);
  return <span className={`money__tag money__tag--${tone}`}>{text}</span>;
}

/** "Met Mon 7 Dec 2026" on the stage billed at signing, "Completed Wed 14 Apr 2027" once done, else "Planned". */
function MilestoneStatus({ row }: { row: StageRow }) {
  const done = weekdayDate(row.completedAt);
  if (!done) return <span className="money__sub">Planned</span>;
  return <span className="money__met">{row.onSigning ? 'Met' : 'Completed'} {done}</span>;
}

function Stage({ row }: { row: StageRow }) {
  const due = weekdayDate(row.due);
  const milestone = row.milestone ?? (row.onSigning ? 'Signed SOW received' : undefined);
  const reference = row.reference && (row.document ? <Link href={row.document}>{row.reference}</Link> : row.reference);
  return (
    <li className="money__stage">
      <span className="money__title">
        <strong className="money__name">{row.name}</strong>
        <span className="money__pct">{row.percent}%</span>
      </span>
      <Amount row={row} />
      <span className="money__milestone">
        {milestone ? <span className="money__ms">{milestone}</span> : <Unknown />}
        <MilestoneStatus row={row} />
      </span>
      <span className="money__due">
        <span className="money__label">Planned due </span>
        {due ? <strong>{due}</strong> : <Unknown />}
      </span>
      <span className="money__invoice">
        <StateTag row={row} />
        <span className="money__sub">
          {reference}
          {reference && row.state.detail && ' · '}
          {row.state.detail}
        </span>
      </span>
    </li>
  );
}

function RecordLine({ client, signedAt }: { client: string | undefined; signedAt: string | null | undefined }) {
  return (
    <p className="money__note">
      <strong>
        From the signed SOW · created automatically when {client ?? 'the client'} signed{signedAt ? <> on <When value={signedAt} show="date" /></> : ''}.
      </strong>{' '}
      The price and the billing split were approved at Costing, so nothing is typed in again and no one checks it here. A change to the contract goes through Request a change.
    </p>
  );
}

function Fact({ term, detail, children }: { term: string; detail?: string; children?: ReactNode }) {
  return (
    <div className="money__fact">
      <span className="money__factterm">
        <span>{term}</span>
        {detail && <span className="money__sub">{detail}</span>}
      </span>
      <span className="money__factval">{children}</span>
    </div>
  );
}

const names = (rows: StageRow[]) => rows.map((r) => r.name).join(', ');

/** The summary beside the stages: counts of stages and each stage's own figure; no amount is added to another. */
function Summary({ title, rows, asOf }: { title: string; rows: StageRow[]; asOf: string | undefined }) {
  const invoiced = rows.filter((r) => ['sent', 'part_paid', 'overdue', 'paid'].includes(r.state.code));
  const paid = rows.filter((r) => r.state.code === 'paid');
  const overdue = rows.filter((r) => r.state.code === 'overdue');
  const left = rows.filter((r) => r.state.code === 'waiting' || r.state.code === 'ready');
  const next = left[0];
  return (
    <aside aria-label="Summary" className="money__summary">
      <div className="money__summaryhead">MONEY · {title.toUpperCase()}</div>
      <div className="money__summarybody">
        <Fact term="Invoiced so far" detail={`${invoiced.length} of ${rows.length} stages`} />
        {paid.length > 0 && <Fact term="Paid so far" detail={names(paid)} />}
        {overdue.map((row) => (
          <Fact key={row.position} term="Overdue" detail={`${row.name} · due ${weekdayDate(row.due) ?? 'date unknown'}`}>
            {row.state.days_overdue !== null && <span className="money__tag money__tag--overdue money__tag--small">{row.state.days_overdue} {row.state.days_overdue === 1 ? 'day' : 'days'}</span>}{' '}
            {stageAmount(row.state.owed, row.currency) ?? <Unknown />}
          </Fact>
        ))}
        {left.length > 0 && <Fact term="Left to invoice" detail={names(left)} />}
        {next && (
          <>
            <div className="money__next">
              <strong>Next stage</strong>
              <span className="money__nextdate">{weekdayDate(next.due)?.split(' ').slice(1, 3).join(' ') ?? <Unknown />}</span>
            </div>
            <p className="money__sub money__nextnote">
              {next.name} · {stageAmount(next.amount, next.currency) ?? 'amount unknown'}{next.milestone ? `, when ${next.milestone} is done` : ''}.
            </p>
          </>
        )}
      </div>
      <div className="money__summaryfoot">
        <span className="money__sub">
          From Finance’s invoices for {title}. {asOf && <>Updated <When value={asOf} show="daytime" />.</>}
        </span>
      </div>
    </aside>
  );
}

/** What happens next, in the PM's and Finance's words: the next stage's milestone and any overdue invoice. */
function Next({ rows }: { rows: StageRow[] }) {
  const next = rows.find((r) => r.state.code === 'waiting' || r.state.code === 'ready');
  const overdue = rows.filter((r) => r.state.code === 'overdue');
  if (!next && overdue.length === 0) return null;
  const due = weekdayDate(next?.due);
  return (
    <>
      <div className="money__strip">
        <span>WHAT HAPPENS NEXT</span>
        <span>YOU AND FINANCE</span>
      </div>
      <p className="money__note">
        {next && next.milestone && (
          <>
            {next.milestone} is planned to end {due ? <strong>{due}</strong> : <Unknown />}. When you mark it complete, Finance is alerted at once to prepare the {next.name} invoice.{' '}
          </>
        )}
        {overdue.map((row) => `${row.name}’s invoice is overdue.`).join(' ')}
      </p>
    </>
  );
}

function BillingRecord({ journey, rows, items, base }: { journey: Journey; rows: StageRow[]; items: MoneyItem[]; base: string }) {
  const client = clientOf(journey.title);
  const source = signedSource(items);
  return (
    <section aria-label="Billing record" className="money__record">
      <div className="money__recordhead">
        <strong>Billing record · read only</strong>
        <span className="money__tag money__tag--paid">FROM THE SIGNED SOW</span>
      </div>
      <RecordLine client={client} signedAt={source?.at} />
      {client && <Row term="Client">{client}</Row>}
      <Row term="Contract" action={<Link href={`${base}/documents`}>Open SOW</Link>}>
        Signed SOW{weekdayDate(source?.at) && <span className="money__sub">Signed {weekdayDate(source?.at)}</span>}
      </Row>
      <div className="money__stageshead">
        <span className="money__stagestitle">
          <strong>Billing stages</strong>
          <span className="money__sub">Each is invoiced when its milestone is complete. Due at the milestone’s planned end, or when sent if later.</span>
        </span>
        <span className="money__tag money__tag--draft">{rows.length} {rows.length === 1 ? 'STAGE' : 'STAGES'}</span>
      </div>
      <div className="money__cols" aria-hidden="true">
        {['STAGE', 'SHARE', 'AMOUNT', 'MILESTONE', 'PLANNED DUE', 'INVOICE'].map((c) => (
          <span key={c}>{c}</span>
        ))}
      </div>
      <ol className="money__stages" aria-label="Billing stages">
        {rows.map((row) => (
          <Stage key={row.position} row={row} />
        ))}
      </ol>
      <Next rows={rows} />
      <p className="money__foot">Read only for the PM. Finance prepares, sends and marks invoices paid; you see each state here as it changes.</p>
    </section>
  );
}

function Row({ term, action, children }: { term: string; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="money__row">
      <strong>{term}</strong>
      <span className="money__rowval">{children}</span>
      <span className="money__rowaction">{action}</span>
    </div>
  );
}

/** /projects/<case_id>/money inside the project page's tab panel. */
export function MoneyTab({ journey, base }: { journey: Journey; base: string }) {
  const { money, retryMoney } = useMoney(journey.case_id);
  const billing = journey.facts.finance?.billing ?? [];

  if (money.status === 'loading') return <LoadingState />;
  if (money.status === 'error' && money.error.kind === 'unauthenticated') return <SignedOutState pathname={`${base}/money`} />;
  const noAccess = money.status === 'error' && refused(money.error);
  if (money.status === 'error' && !noAccess && billing.length === 0) {
    return <WorkErrorCard message="We couldn’t load this project’s money. Your work is safe; nothing was changed." error={money.error} onRetry={() => void retryMoney()} />;
  }
  if (billing.length === 0) {
    if (noAccess) {
      return (
        <section className="psl-panel money__noaccess" aria-label="No access">
          <div className="psl-panel__body">
            <p className="money__plain">You can&rsquo;t see this project&rsquo;s money.</p>
          </div>
        </section>
      );
    }
    return (
      <EmptyState level={2} title="No billing record yet." className="money__empty">
        It&apos;s created when the client signs the SOW.
      </EmptyState>
    );
  }

  const items = money.status === 'ready' ? money.money.items : [];
  const rows = stageRows(billing, items);
  return (
    <div className="money__body">
      <BillingRecord journey={journey} rows={rows} items={items} base={base} />
      <Summary title={journey.title} rows={rows} asOf={money.status === 'ready' ? money.money.as_of : undefined} />
    </div>
  );
}
