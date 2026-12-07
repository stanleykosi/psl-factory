'use client';

// 7 Dec 2026 (CON-SP-F): the Costing, Bid outcome and Client signs station pages in the shared station layout. The Costing station runs by
// itself (the platform calculates it from the confirmed estimate and PSL's costing rule), so its page is the working shown and nothing to press.
// The bid outcome and the client's signature are recorded outside this page (the RFP response line and the client's response); this page shows
// where the line stands and what the client will see, and the one action it does own (preparing the bid price from the approved proposal).
import type { ReactNode } from 'react';

import { Icon, Tag, UNKNOWN } from '@/components';
import { Receipt, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { amountOf, naira, rowCost } from './receipt';
import type { StationReads } from './stationReads';
import { IDS, type SowRead } from './sow';
import { PanelSlot, ReferenceRow } from './ReferenceDrawer';
import { stationFormId } from './stationPage';

type Props = {
  station: string;
  d: SowRead;
  reads: StationReads;
  find: (id: string) => CommandDescriptor | undefined;
  primary: (command: CommandDescriptor | undefined, label: string, held: string | null, body: () => Record<string, unknown>) => PrimaryAction;
  send: unknown;
  pdfLink: ReactNode;
  daily: Record<string, number | null>;
  confirmedBy: (who: string, at: string) => string;
};

const money = (v: string | null | undefined) => naira(amountOf(v));
const stagesText = (d: SowRead) => (d.split ? d.split.billing_stages.map((s) => s.percent).join(' / ') : 'Not proposed');

/** The Costing station's state: 'done' once the platform has worked out the three prices; else what it is doing or waiting for, in the
 *  read's own words (7 Dec 2026: never a bare "Waiting"). */
export function costingState(d: SowRead, calculated: boolean): { kind: 'done' | 'calculating' | 'blocked'; text: string } {
  if (calculated) return { kind: 'done', text: 'Calculated · no action needed here' };
  const text = d.current_station === 'costing' && d.next_step ? d.next_step.text : 'The cost is calculated once the estimate is confirmed.';
  return { kind: /^Calculating/.test(text) ? 'calculating' : 'blocked', text };
}

function CostingStation({ d, reads, daily }: Pick<Props, 'd' | 'reads' | 'daily'>) {
  const f = reads.figures?.figures_visible ? reads.figures.standard : null;
  const b = f?.breakdown;
  const rows = d.estimates?.roles ?? [];
  const known = reads.rates?.rates_visible === true;
  const state = costingState(d, f !== null);
  const team = rows.reduce<number | null>((sum, r) => {
    const c = rowCost({ people: String(r.people), days_each: r.days_each }, daily[r.role_key] ?? null);
    return sum === null || c === null ? null : sum + c;
  }, 0);
  const teamDays = rows.reduce((sum, r) => sum + Number(r.total_days), 0);
  return (
    <StationLayout
      id={stationFormId('costing')}
      label="Costing"
      title={<span className="sl-work__who"><Icon name="doc" />How the cost was worked out</span>}
      badge={<Tag tone="agent">{state.kind === 'done' ? 'AUTOMATIC · NOTHING TO CHECK IN' : state.kind === 'calculating' ? 'AUTOMATIC · CALCULATING' : 'AUTOMATIC · WAITING'}</Tag>}
      work={
        !f && !known ? (
          <p className="wr-hint">The working is shown to people who can read the costing.</p>
        ) : (
          <>
            <div className="sl-colhead">
              <span>Role · days × daily rate = cost</span>
              <span>From the estimate and the costing rule</span>
            </div>
            <ul className="sl-rows sl-rows--table" aria-label="Role, days times daily rate, cost">
              {rows.map((r) => {
                const rate = daily[r.role_key] ?? null;
                return (
                  <li key={r.role_key} className="sl-row sl-calc">
                    <span>
                      {r.role}
                      <span className="sl-calc__sub">{`${r.total_days} days × ${rate === null ? UNKNOWN : naira(Math.round(rate * 100) / 100)}`}</span>
                    </span>
                    <span className="sl-calc__num">{r.total_days}</span>
                    <span className="sl-est__x" aria-hidden="true">×</span>
                    <span className="sl-calc__num">{rate === null ? UNKNOWN : naira(Math.round(rate * 100) / 100)}</span>
                    <span className="sl-est__x" aria-hidden="true">=</span>
                    <strong className="sl-calc__num">{naira(rowCost({ people: String(r.people), days_each: r.days_each }, rate))}</strong>
                  </li>
                );
              })}
              <li className="sl-row sl-calc sl-calc--sub">
                <strong>Team cost</strong>
                <span className="sl-calc__num">{`${teamDays} days`}</span>
                <span />
                <span />
                <span />
                <strong className="sl-calc__num">{b?.resource_cost ? money(b.resource_cost) : naira(team)}</strong>
              </li>
              <li className="sl-row sl-calc">
                <span>Running costs</span>
                <span />
                <span />
                <span />
                <span />
                <strong className="sl-calc__num">{b?.operational_cost ? money(b.operational_cost) : naira(amountOf(Object.values(d.estimates?.running_costs ?? {}).reduce((t, v) => String(Number(t) + Number(v)), '0')))}</strong>
              </li>
              <li className="sl-row sl-calc">
                <span>{`Contingency${b?.contingency_percent ? ` · ${b.contingency_percent}% of team cost` : ''}`}</span>
                <span />
                <span />
                <span />
                <span />
                <strong className="sl-calc__num">{b?.contingency ? money(b.contingency) : 'Not yet'}</strong>
              </li>
            </ul>
            <p className="sl-calc__total">
              <span>Total cost</span>
              <strong>{f ? money(f.project_cost) : 'Not yet'}</strong>
            </p>
            <p className="wr-hint">The days come from the Estimates station. If they change, the platform recalculates. Nothing to do now.</p>
          </>
        )
      }
      receipt={
        <Receipt
          title="Three prices · from the costing rule"
          lines={[
            { key: 'total', label: 'Total cost', value: f ? money(f.project_cost) : 'Not yet' },
            { key: 'std', label: <><strong>{`Standard${f?.bands ? ` · +${f.bands.standard}%` : ''}`}</strong><br />Normal price target</>, value: f ? money(f.price_before) : 'Not yet' },
            { key: 'base', label: <><strong>{`Baseline${f?.bands ? ` · +${f.bands.baseline}%` : ''}`}</strong><br />Lowest the PM may offer alone</>, value: f ? money(f.price_baseline) : 'Not yet' },
            { key: 'floor', label: <><strong>{`Floor${f?.bands ? ` · +${f.bands.floor}%` : ''}`}</strong><br />Below this is not offered</>, value: f ? money(f.price_floor) : 'Not yet' },
          ]}
          reference={<ReferenceRow keys={['rule', 'estimate']} />}
          note="This station runs by itself. It records the platform and the time, and no one has to approve it."
          lead={<Tag tone="waiting">INTERNAL · NEVER SHOWN TO THE CLIENT</Tag>}
        >
          <p className={state.kind === 'done' ? 'sl-state sl-state--done' : 'sl-state'} role="status">
            {state.kind === 'done' ? `✓ ${state.text}` : state.text}
          </p>
          <p className="sl-receipt__note">{state.kind === 'done' ? 'Calculated by the platform from PSL’s costing rule.' : 'The platform calculates it from PSL’s costing rule.'} Price = total cost × (1 + margin).</p>
          <div>
            <p className="sl-label">Next</p>
            <p className="sl-receipt__note">
              <strong>Price &amp; billing split</strong> · the PM sets the billing steps.
            </p>
          </div>
        </Receipt>
      }
    />
  );
}

function BidStation({ d, find, primary }: Pick<Props, 'd' | 'find' | 'primary'>) {
  const command = find(IDS.bidPrice);
  return (
    <StationLayout
      id={stationFormId('bid')}
      label="Bid outcome"
      title={<span className="sl-work__who"><Icon name="doc" />What did the client decide?</span>}
      work={
        <>
          <p className="wr-hint">
            {d.path !== 'rfp'
              ? 'This is a direct proposal, so there is no bid outcome: this station is skipped and the line goes on to the SOW.'
              : command
              ? 'The approvals are in. Prepare the bid’s price and scope from the approved proposal, then send the bid response on the RFP response line.'
              : 'The client’s decision is recorded with the bid on the RFP response line. If the bid is won, this line opens the SOW; if it is lost, the project closes with the reason.'}
          </p>
          {d.bid && (
            <p className="wr-hint">
              {d.bid.differs
                ? `The price changed after the bid response was sent: ${d.bid.sent} sent, ${d.bid.approved ?? 'no approved price'} now. The new price needs its approvals and a revised bid response.`
                : `Bid response sent with the approved price, ${d.bid.sent}.`}
            </p>
          )}
        </>
      }
      receipt={
        <Receipt
          title="Bid outcome · what happens next"
          lead={
            <>
              <div>
                <p className="sl-label">If won</p>
                <p className="sl-receipt__note"><strong>SOW in PSL’s layout</strong>, drafted by Tola. The PM checks it next.</p>
              </div>
              <div>
                <p className="sl-label">If lost</p>
                <p className="sl-receipt__note"><strong>The project closes</strong> with the reason given. Nothing is deleted.</p>
              </div>
              <p className="sl-label">The approved price</p>
            </>
          }
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? UNKNOWN },
            { key: 'billing', label: 'Billing split', value: stagesText(d) },
            { key: 'len', label: 'Length', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          action={command ? primary(command, 'Prepare the bid price', null, () => ({})) : undefined}
          note="The outcome and the client’s award letter are recorded on the RFP response line."
          reference={<ReferenceRow keys={['bid', 'approvals']} />}
        />
      }
    />
  );
}

function SignsStation({ d, pdfLink }: Pick<Props, 'd' | 'pdfLink'>) {
  const stages = d.split?.billing_stages ?? [];
  const price = amountOf(d.total);
  return (
    <StationLayout
      id={stationFormId('signs')}
      label="Client signs"
      title={<span className="sl-work__who"><Icon name="doc" />What did the client do with the SOW?</span>}
      work={
        <>
          {/* the client's response form (its own panel) draws here; when there is nothing for this reader to record it says what the line waits for */}
          <PanelSlot name="signs-form" />
          <p className="wr-hint">{d.next_step?.text ?? 'Waiting for the SOW to be sent and signed by the client.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Client signs · what was signed"
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? UNKNOWN },
            ...stages.map((s) => ({ key: `stage-${s.name}`, label: `Billing · ${s.name}`, value: price !== null && /^\d+(\.\d+)?$/.test(s.percent) ? naira(Math.round(price * Number(s.percent)) / 100) : `${s.percent}%` })),
            { key: 'len', label: 'Timeline', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          reference={<ReferenceRow keys={['response', 'approvals']} />}
          note="Records your name and the time. The signed SOW stays in the project’s documents."
        >
          {pdfLink}
        </Receipt>
      }
    />
  );
}

export function StationsAfter(props: Props) {
  if (props.station === 'costing') return <CostingStation {...props} />;
  if (props.station === 'bid') return <BidStation {...props} />;
  if (props.station === 'signs') return <SignsStation {...props} />;
  return null;
}
