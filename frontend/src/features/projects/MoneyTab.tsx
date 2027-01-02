'use client';

// F01 Money tab (the PM's view): the billing record made when the client signed the SOW, read only. Each stage shows its
// milestone, planned due date and the plain invoice state the backend sends, and a summary sits beside it. Reads only:
// nothing here totals, rounds, infers or decides (INV-ACCESS, INV-UNKNOWN); a figure the API does not send reads Unknown.
// The stages come from the project read (the PM can read them without Finance); the money read adds due dates, completion
// and the printable invoice, and a refusal of it leaves the stages as they are.
import type { ReactNode } from 'react';

import type { ApiError } from '@/api/errors';
import { EmptyState, formatDate, formatDayMonth, Link, Unknown, When } from '@/components';
import { PrepareInvoiceButton } from '@/features/finance/PrepareInvoiceButton';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';

import { clientOf, type Journey } from './model';
import { approverList, contractBasis, documentHref, signedSource, stageAmount, stageRows, stateTag, weekdayDate, type BillingRecord, type MoneyInvoice, type MoneyItem, type StageRow } from './moneyModel';
import { useMoney } from './useMoney';

import './money.css';

const refused = (error: ApiError) => error.kind === 'forbidden' || error.kind === 'not_found';

function Amount({ row }: { row: StageRow }) {
  const text = stageAmount(row.amount, row.currency);
  return text ? <span className="money__amount">{text}</span> : <Unknown />;
}

function StateTag({ row }: { row: StageRow }) {
  const { tone, text } = stateTag(row.state, row.paidOn);
  return <span className={`money__tag money__tag--${tone}`}>{text}</span>;
}

/** "Met Mon 7 Dec 2026" on the stage billed at signing, "Completed Wed 14 Apr 2027" once done, else "Planned". */
function MilestoneStatus({ row, signedOn }: { row: StageRow; signedOn: string | undefined }) {
  // The signed SOW is what the stage billed on signing waits for, so it is met from the day the client signed.
  const done = weekdayDate(row.completedAt) ?? (row.onSigning ? signedOn : undefined);
  if (!done) return <span className="money__sub">Planned</span>;
  return <span className="money__met">{row.onSigning ? 'Met' : 'Completed'} {done}</span>;
}

function Stage({ row, caseId, signedOn }: { row: StageRow; caseId: string; signedOn: string | undefined }) {
  const due = weekdayDate(row.due);
  const milestone = row.milestone ?? (row.onSigning ? 'Signed SOW received' : undefined);
  const reference = row.reference && (row.document ? <Link href={row.document}>{row.reference}</Link> : row.reference);
  // The tag already says paid or overdue, so a sent day replaces the state's sentence.
  const detail = row.sentOn ? `sent ${formatDayMonth(row.sentOn)}` : row.state.detail;
  return (
    <li className="money__stage">
      <span className="money__title">
        <strong className="money__name">{row.name}</strong>
        <span className="money__pct">{row.percent}%</span>
      </span>
      <Amount row={row} />
      <span className="money__milestone">
        {milestone ? <span className="money__ms">{milestone}</span> : <Unknown />}
        {milestone && <MilestoneStatus row={row} signedOn={signedOn} />}
      </span>
      <span className="money__due">
        <span className="money__label">Planned due </span>
        {due ? <strong>{due}</strong> : <Unknown />}
      </span>
      <span className="money__invoice">
        <StateTag row={row} />
        <span className="money__sub">
          {reference}
          {reference && detail && ' · '}
          {detail}
        </span>
        {row.state.code === 'ready' && <PrepareInvoiceButton caseId={caseId} stage={row.name} />}
      </span>
    </li>
  );
}

function RecordLine({ client, signedAt, approvers }: { client: string | undefined; signedAt: string | null | undefined; approvers: readonly string[] }) {
  return (
    <p className="money__note">
      <strong>
        From the signed SOW · created automatically when {client ?? 'the client'} signed{signedAt ? <> on <When value={signedAt} show="date" /></> : ''}.
      </strong>{' '}
      The price and the billing split were approved at Costing{approvers.length > 0 && ` by ${approverList(approvers)}`}, so nothing is typed in again and no one checks it here. A change to the contract goes through Request a change.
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
function Summary({ title, rows, asOf, record, base }: { title: string; rows: StageRow[]; asOf: string | undefined; record: BillingRecord | null; base: string }) {
  // A total shows only when the API sends it; a null one adds nothing, and nothing is worked out here.
  const total = (amount: string | null | undefined) => (record && amount ? stageAmount(amount, record.currency) : undefined);
  const invoiced = rows.filter((r) => ['issued', 'sent', 'part_paid', 'overdue', 'paid'].includes(r.state.code));
  const paid = rows.filter((r) => r.state.code === 'paid');
  const overdue = rows.filter((r) => r.state.code === 'overdue');
  const left = rows.filter((r) => r.state.code === 'waiting' || r.state.code === 'ready');
  const next = left[0];
  return (
    <aside aria-label="Summary" className="money__summary">
      <div className="money__summaryhead">MONEY · {title.toUpperCase()}</div>
      <div className="money__summarybody">
        {total(record?.contract) && <Fact term="Contract" detail={`Signed SOW ${record?.reference}`}>{total(record?.contract)}</Fact>}
        <Fact term="Invoiced so far" detail={`${invoiced.length} of ${rows.length} stages`}>{total(record?.invoiced)}</Fact>
        {paid.length > 0 && (
          <Fact term="Paid so far" detail={paid.map((r) => (r.paidOn ? `${r.name} · paid ${formatDate(r.paidOn)}` : r.name)).join(', ')}>
            {total(record?.paid)}
          </Fact>
        )}
        {overdue.map((row) => (
          <Fact key={row.position} term="Overdue" detail={`${row.name} · due ${weekdayDate(row.due) ?? 'date unknown'}`}>
            {row.state.days_overdue !== null && <span className="money__tag money__tag--overdue money__tag--small">{row.state.days_overdue} {row.state.days_overdue === 1 ? 'day' : 'days'}</span>}{' '}
            {stageAmount(row.state.owed, row.currency) ?? <Unknown />}
          </Fact>
        ))}
        {left.length > 0 && <Fact term="Left to invoice" detail={names(left)}>{total(record?.left_to_invoice)}</Fact>}
        {next && (
          <>
            <div className="money__next">
              <strong>Next stage</strong>
              <span className="money__nextdate">{weekdayDate(next.due)?.split(' ').slice(1, 3).join(' ') ?? <Unknown />}</span>
            </div>
            <p className="money__sub money__nextnote">
              {next.name} · {stageAmount(next.amount, next.currency) ?? 'amount unknown'}{next.state.code === 'ready' ? ', ready to invoice now' : next.milestone ? `, when ${next.milestone} is done` : ''}.
            </p>
          </>
        )}
      </div>
      <div className="money__summaryfoot">
        <span className="money__sub">
          From Finance’s invoices for {title}. {asOf && <>Updated <When value={asOf} show="daytime" />.</>}
        </span>
        {record && (
          <span className="money__refs">
            <span className="money__reflabel">REFERENCE</span>
            <Link href={`${base}/documents`}>Signed SOW</Link>
            {record.plan_version !== null && <Link href={`${base}/milestones`}>Plan version {record.plan_version}</Link>}
            {record.approvers.length > 0 && <Link href={`${base}/documents`}>Costing approval</Link>}
          </span>
        )}
      </div>
    </aside>
  );
}

/** What happens next, in the PM's and Finance's words: the next stage's milestone and any overdue invoice. */
function Next({ rows }: { rows: StageRow[] }) {
  const ready = rows.filter((r) => r.state.code === 'ready');
  const next = rows.find((r) => r.state.code === 'waiting' && r.milestone);
  const overdue = rows.filter((r) => r.state.code === 'overdue');
  if (!next && ready.length === 0 && overdue.length === 0) return null;
  const due = weekdayDate(next?.due);
  return (
    <>
      <div className="money__strip">
        <span>WHAT HAPPENS NEXT</span>
        <span>YOU AND FINANCE</span>
      </div>
      <p className="money__note">
        {ready.length > 0 && `${new Intl.ListFormat('en-GB').format(ready.map((row) => row.name))} ${ready.length === 1 ? 'is' : 'are'} ready to invoice. Finance prepares ${ready.length === 1 ? 'the invoice' : 'the invoices'} next. `}
        {next && (
          <>
            {next.milestone} is planned to end {due ? <strong>{due}</strong> : <Unknown />}. When you mark it complete, Finance is alerted at once to prepare the {next.name} invoice.{' '}
          </>
        )}
        {overdue.map((row) => `${row.name}’s invoice is overdue.`).join(' ')}
      </p>
    </>
  );
}

function BillingRecord({ journey, rows, items, base, record }: { journey: Journey; rows: StageRow[]; items: MoneyItem[]; base: string; record: BillingRecord | null }) {
  const client = clientOf(journey.title);
  const source = signedSource(items);
  const signedOn = weekdayDate(source?.at ?? record?.signed_on);
  const contract = record?.contract ? stageAmount(record.contract, record.currency) : undefined;
  return (
    <section aria-label="Billing record" className="money__record">
      <div className="money__recordhead">
        <strong>Billing record · read only</strong>
        <span className="money__tag money__tag--paid">FROM THE SIGNED SOW</span>
      </div>
      <RecordLine client={client} signedAt={source?.at ?? record?.signed_on} approvers={record?.approvers ?? []} />
      {client && (
        <Row term="Client">
          {client}
          {record?.contact && <span className="money__sub">Contact for invoices: {[record.contact.name, record.contact.role].filter(Boolean).join(', ')}</span>}
        </Row>
      )}
      <Row term="Contract" action={<Link href={`${base}/documents`}>Open SOW</Link>}>
        Signed SOW{record && ` ${record.reference}`}
        {signedOn && (
          <span className="money__sub">
            Signed {signedOn}
            {record?.recorded_by && ` · recorded by ${record.recorded_by}`}
          </span>
        )}
      </Row>
      {record && contract && (
        <Row term="Contract value">
          <span className="money__value">{contract}</span>
          <span className="money__sub">{contractBasis(record)}</span>
        </Row>
      )}
      <div className="money__stageshead">
        <span className="money__stagestitle">
          <strong>Billing stages</strong>
          <span className="money__sub">Each is invoiced when its milestone is complete. Due at the milestone’s planned end, or on issue if later.</span>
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
          <Stage key={row.position} row={row} caseId={journey.case_id} signedOn={signedOn} />
        ))}
      </ol>
      {contract && (
        <div className="money__total">
          <strong>Total · {rows.length} {rows.length === 1 ? 'stage' : 'stages'}</strong>
          <span className="money__value">{contract}</span>
          <span className="money__sub">The signed SOW’s total fee</span>
        </div>
      )}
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

/** Service work and prior versions have their own invoice records, outside the signed-stage summary. */
function ProjectInvoices({ invoices, limited }: { invoices: MoneyInvoice[]; limited: boolean }) {
  if (!invoices.length && !limited) return null;
  return (
    <section className="money__record money__register" aria-label="Project invoices">
      <div className="money__recordhead">
        <strong>Project invoices</strong>
        <Link href="/finance/payments">Invoices and payments</Link>
      </div>
      {limited && <p className="money__note" role="status">Only part of this project’s records could be checked. Search Invoices and payments for a specific bill.</p>}
      {invoices.length > 0 && (
        <ul className="money__stages">
          {invoices.map((invoice) => {
            const document = documentHref(invoice.api_url);
            const state = invoice.state;
            const tag = state && stateTag(state);
            return (
              <li className="money__bill" key={invoice.id}>
                <div className="money__billname">
                  {document ? <Link href={document}>{invoice.reference}</Link> : <strong>{invoice.reference}</strong>}
                  <span className="money__sub">Created {weekdayDate(invoice.at) ?? <Unknown />}</span>
                </div>
                <div className="money__billstate">
                  {tag ? <span className={`money__tag money__tag--${tag.tone}`}>{tag.text}</span> : invoice.status}
                  {state?.code === 'issued' && <span className="money__sub">No client send confirmed</span>}
                </div>
                <div className="money__billvalue"><span className="money__sub">Paid</span>{stageAmount(invoice.paid, invoice.currency) ?? <Unknown />}</div>
                <div className="money__billvalue"><span className="money__sub">Still owed</span>{stageAmount(invoice.owed, invoice.currency) ?? <Unknown />}</div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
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
  // The two reads can straddle a change of permission. Keep the narrower
  // view until they agree. Older project responses omit the explicit grant.
  const grant = journey.facts.finance?.can_read_invoices;
  const restricted = noAccess || grant === false || (grant === undefined && billing.length > 0 &&
    billing.every((stage) => stage.amount === null && stage.invoice_reference === null));
  const items = !restricted && money.status === 'ready' ? money.money.items : [];
  const limited = !restricted && money.status === 'ready' && money.money.limited;
  const record = restricted ? null : journey.facts.finance?.record ?? null;
  const rows = stageRows(billing, items).map((row) => restricted ? {
    ...row, amount: null, reference: null, document: undefined, paidOn: null, sentOn: null,
    state: { ...row.state, paid: null, owed: null, detail: '' },
  } : row);
  const linked = new Set(rows.map((row) => row.document).filter(Boolean));
  const invoices = items.flatMap((item) => item.invoices).filter((invoice) => {
    const href = documentHref(invoice.api_url);
    return !href || !linked.has(href);
  });
  const register = <ProjectInvoices invoices={invoices} limited={limited} />;
  if (billing.length === 0) {
    if (invoices.length || limited) return register;
    if (restricted) {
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

  return (
    <>
      <div className="money__body">
        <BillingRecord journey={journey} rows={rows} items={items} base={base} record={record} />
        <Summary title={journey.title} rows={rows} asOf={money.status === 'ready' ? money.money.as_of : undefined} record={record} base={base} />
      </div>
      {register}
    </>
  );
}
