// SCR-03 decision content: the header and the version rows. Only values from the live task and work reads are
// shown; a board part with no live source is left out (D-182).
import Link from 'next/link';
import { useEffect, useRef, type ReactNode } from 'react';

import type { LiveTaskRead, LiveWork } from '@/api/types';
import { Breadcrumb, formatDayTime, Unknown } from '@/components';
import { showSampleLabel } from '@/shell/sample';
import { SampleLabel } from '@/shell/SampleLabel';

import { formatAmount, shortHash, type Packet } from './liveFormat';

type Station = { label: string; subjects: { id: number; status: string }[] };
type Change = NonNullable<LiveTaskRead['changes_from_previous']>['changes'][number];

// The boards write these as "12 Nov 10:30" (no year, no WAT); the shared formatter's "12 Nov 2026 10:30 WAT" stays for the screens whose boards do not draw one.
export function When({ at }: { at: string }) {
  return <time dateTime={at}>{formatDayTime(at)}</time>;
}

type HeaderProps = {
  work: LiveWork | null;
  title: string;
  /** The board's visible trail ("DECISIONS / 2 OF 5"); the Breadcrumb nav stays for screen readers. */
  trail?: ReactNode;
  /** The done view's banner line ("YOU APPROVED · 10:47"). */
  eyebrow?: ReactNode;
  sub?: string;
  banner?: 'success' | 'neutral';
  /** The stale phone board draws no title: the header stays for screen readers only below 720px. */
  quietOnPhone?: boolean;
  /** Move focus to the title on arrival (the done view, after a decision). */
  focusHeading?: boolean;
};

/** The common header: the trail, the title (in a banner on the done view) and the sub-line. */
export function DecideHeader({ work, title, trail, eyebrow, sub, banner, quietOnPhone, focusHeading }: HeaderProps) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focusHeading) ref.current?.focus();
  }, [focusHeading]);
  const heading = (
    <h1 ref={ref} tabIndex={focusHeading ? -1 : undefined} className="shell-title">
      {title}
    </h1>
  );
  const sample = work?.sample && showSampleLabel();
  return (
    <header className={`decide-header${quietOnPhone ? ' decide-header--quiet' : ''}`}>
      <div className="cmp-sr">
        <Breadcrumb items={[{ label: 'My work', href: '/my-work' }]} current={work?.title ?? 'Decision'} />
      </div>
      {trail && <p className="decide-trail">{trail}</p>}
      {banner ? (
        <div className={`decide-banner decide-banner--${banner}`}>
          {eyebrow && <p className="decide-eyebrow">{eyebrow}</p>}
          {heading}
        </div>
      ) : (
        <div className="decide-titleline">
          {heading}
          {(sub || sample) && (
            <p className="decide-sub">
              {sub && <span>{sub}</span>}
              {/* The shared frame label only (design engineer, 14 Nov 2026: no screen-level sample tags). */}
              {work?.sample && <SampleLabel />}
            </p>
          )}
        </div>
      )}
    </header>
  );
}

/** The actionable trail: "Decisions / 2 of 5" (the place only when the live list holds this work). */
export function DecisionTrail({ queue }: { queue?: string }) {
  return (
    <>
      <Link href="/my-work">Decisions</Link>
      {queue && ` / ${queue}`}
    </>
  );
}

/** An amount as the boards' value cells; a missing packet or amount reads Unknown (INV-UNKNOWN: never 0). */
export function AmountValue({ packet }: { packet: Pick<Packet, 'amount' | 'currency'> | null | undefined }) {
  const text = formatAmount(packet);
  if (text === null) return <Unknown />;
  return <span className="psl-amount">{text}</span>;
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="decide-row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** The recipient the task names now, and the earlier one when it changed. */
export function recipientOf(read: LiveTaskRead): { current: string | null; earlier: string | null } {
  const current = read.recipient_change?.current ?? read.invoice_packet?.recipient ?? null;
  const earlier = read.recipient_change?.earlier ?? null;
  return { current, earlier: earlier !== null && earlier !== current ? earlier : null };
}

const CHANGE_LABELS: Record<Change['field'], string> = { reference: 'Reference', amount: 'Amount', currency: 'Currency', amount_basis: 'Basis', due_date: 'Due date' };
const CHECKS = { A07:'Agreement and price approvals', A03:'Accepted usage and draft', A05:'Charges, tax and total' };

/** One served change, "before to after"; an empty side reads "Not given" and an amount is formatted from its decimal string. */
function ChangeLine({ change, currency }: { change: Change; currency: string | undefined }) {
  const show = (value: string | null) => (value === null ? 'Not given' : change.field === 'amount' ? (formatAmount({ amount: value, currency: currency ?? '' }) ?? value) : value);
  return (
    <li>
      {CHANGE_LABELS[change.field]}: {show(change.before)} to {show(change.after)}
    </li>
  );
}

/** The decision rows: amount, recipient (with a changed line), basis, the change list, version, preparer and the packet's sources, as served. */
export function DecisionRows({ read }: { read: LiveTaskRead }) {
  const packet = read.invoice_packet;
  const bill = packet?.billing;
  const currency = packet?.currency ?? '';
  const money = (amount: string | null) => amount === null ? <Unknown /> :
    formatAmount({amount, currency}) ?? `${currency} ${amount}`;
  const { current, earlier } = recipientOf(read);
  return (
    <dl className={bill ? 'decide-rows decide-invoice' : 'decide-rows'} aria-label="Decision">
      {packet?.reference && <Row label="Draft reference">{packet.reference}</Row>}
      {packet?.billing_reference && <Row label="Source billing reference">{packet.billing_reference}</Row>}
      {bill && <Row label="Customer">{bill.customer}</Row>}
      {bill && <Row label="Service">{bill.service} · {bill.contract}{bill.stage && <> · {bill.stage}</>}</Row>}
      {bill && <Row label="Due date">{bill.due_date ? <time dateTime={bill.due_date}>{bill.due_date}</time> : <Unknown />}</Row>}
      {bill && bill.charges.length > 0 && <Row label="Usage">
        <details open={bill.charges.length === 1}>
          <summary>{bill.charges.length === 1 ? 'Check the rate' : 'Check the rates by month'}</summary>
          <ul className="decide-list">
            {bill.charges.map(row => <li key={JSON.stringify([row.period,row.unit,row.rate])}>
              {row.period} · {row.quantity} × {currency} {row.rate} per {row.unit} · {row.count} {row.count === 1 ? 'record' : 'records'} · {money(row.total)} including tax
            </li>)}
          </ul>
        </details>
      </Row>}
      {bill?.amounts.basis === 'itemised' && <Row label="Before tax">
        {money(bill.amounts.net)}
      </Row>}
      {bill && bill.amounts.basis !== 'unitemised' && <Row label="Tax">
        {bill.amounts.basis === 'not_applied' ? 'Not applied' : money(bill.amounts.tax)}
      </Row>}
      <Row label="Amount">
        <AmountValue packet={packet} />
      </Row>
      {current && (
        <Row label={bill ? 'Register recipient' : 'To'}>
          {current}
          {earlier && <span className="decide-changed decide-recipient-changed"> Recipient changed. It was {earlier}.</span>}
        </Row>
      )}
      {packet && bill?.amounts.basis !== 'not_applied' && (
        <Row label="Basis">{packet.basis === 'gross_including_tax' ? 'Including tax'
          : packet.basis === 'net_excluding_tax' ? 'Excluding tax' : packet.basis}</Row>
      )}
      {bill?.check && <Row label="Source checks">
        <details>
          <summary>How this invoice was checked</summary>
          <div className="decide-checks">
            <ol>
              {bill.check.steps.map(step => <li key={step.role}>
                <strong>{CHECKS[step.role]}</strong> · {step.assessment === 'supported' ? 'Supported' :
                  step.assessment === 'conflicting' ? 'Figures disagree' : 'Evidence needed'}
                {step.focus.length > 0 && <details>
                  <summary>Priority records</summary>
                  {step.focus.map((text,i) => <p key={i}>{text}</p>)}
                </details>}
              </li>)}
            </ol>
            {!bill.check.findings.length && <p>The coordinator found no additional differences.</p>}
            {bill.check.findings.map((finding,i) => <div key={i}>
              <p>{finding.issue}</p>
              <p className="decide-muted">{finding.evidence}</p>
            </div>)}
            {bill.check.reviewed && <p>Finance reviewed the source findings before this decision.</p>}
          </div>
        </details>
      </Row>}
      {read.changes_from_previous && read.changes_from_previous.changes.length > 0 && (
        <Row label={`Changed since v${read.changes_from_previous.version}`}>
          <ul className="decide-list">
            {read.changes_from_previous.changes.map((change) => (
              <ChangeLine key={change.field} change={change} currency={packet?.currency} />
            ))}
          </ul>
        </Row>
      )}
      {packet && (
        <Row label="Version">
          {`Version ${packet.version}`} <span className="decide-muted decide-tech">· checksum {shortHash(packet.sha256)}</span>
        </Row>
      )}
      {packet && (
        <Row label="Prepared by">
          {packet.prepared_by} <span className="decide-muted">· <When at={packet.prepared_at} /></span>
        </Row>
      )}
      {packet && packet.sources.length > 0 && (
        <Row label="Sources">
          <ul className="decide-list">
            {packet.sources.map((source) => (
              <li key={source.id}>
                {source.kind === 'billing_coverage' ? 'Billing agreement' : source.kind.replaceAll('_', ' ')} version {source.version} <span className="decide-muted decide-tech">· {shortHash(source.sha256)}</span>
              </li>
            ))}
          </ul>
        </Row>
      )}
    </dl>
  );
}

/** The review steps exactly as the server lists them: each station's label and the status of its subjects. */
export function ReviewSteps({ stations }: { stations: Station[] }) {
  if (stations.length === 0) return null;
  return (
    <section className="decide-chain" aria-label="Review steps">
      <ol className="decide-steps">
        {stations.map((station, i) => (
          <li key={`${i}:${station.label}`} className="decide-step">
            <span className="decide-step__pos">{i + 1}</span>
            <span className="decide-step__who">
              <strong>{station.label}</strong>
            </span>
            <span className="decide-step__status">{station.subjects.map((s) => s.status.replace(/_/g, ' ')).join(', ') || 'Not started'}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
