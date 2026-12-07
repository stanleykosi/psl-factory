'use client';

// 7 Dec 2026 (CON-SP-F): the Costing, Bid outcome and Client signs station pages in the shared station layout. The Costing station runs by
// itself (the platform calculates it from the confirmed estimate and PSL's costing rule), so its page is the working shown and nothing to press.
// The bid outcome and the client's signature are recorded outside this page (the RFP response line and the client's response); this page shows
// where the line stands and what the client will see, and the one action it does own (preparing the bid price from the approved proposal).
import type { ReactNode } from 'react';

import { UNKNOWN } from '@/components';
import { Receipt, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { amountOf, naira, rowCost } from './receipt';
import type { StationReads } from './stationReads';
import { IDS, type SowRead } from './sow';
import { ReferenceRow } from './ReferenceDrawer';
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

function CostingStation({ d, reads, daily }: Pick<Props, 'd' | 'reads' | 'daily'>) {
  const f = reads.figures?.figures_visible ? reads.figures.standard : null;
  const b = f?.breakdown;
  const rows = d.estimates?.roles ?? [];
  const known = reads.rates?.rates_visible === true;
  return (
    <StationLayout
      id={stationFormId('costing')}
      label="Costing"
      title="How the cost was worked out"
      badge={<span className="sl-was">Automatic · nothing to check in</span>}
      work={
        !f && !known ? (
          <p className="wr-hint">The working is shown to people who can read the costing.</p>
        ) : (
          <>
            <div className="sl-colhead">
              <span>Role · days × daily rate = cost</span>
              <span>From the estimate and the costing rule</span>
            </div>
            <ul className="sl-table" aria-label="Role, days times daily rate, cost">
              {rows.map((r) => {
                const rate = daily[r.role_key] ?? null;
                return (
                  <li key={r.role_key} className="sl-table__row">
                    <span>{r.role}</span>
                    <span>{rate === null ? `${r.total_days} d` : `${r.total_days} × ${naira(Math.round(rate * 100) / 100)} = ${naira(rowCost({ people: String(r.people), days_each: r.days_each }, rate))}`}</span>
                  </li>
                );
              })}
            </ul>
            <p className="wr-hint">The days come from the Estimates station and the rates from PSL’s costing rule. If the estimate changes, the platform recalculates.</p>
          </>
        )
      }
      receipt={
        <Receipt
          title="Three prices · from the costing rule"
          lines={
            f
              ? [
                  ...(b?.resource_cost ? [{ key: 'team', label: 'Team cost', value: money(b.resource_cost) }] : []),
                  ...(b?.operational_cost ? [{ key: 'run', label: 'Running costs', value: money(b.operational_cost) }] : []),
                  ...(b?.contingency ? [{ key: 'cont', label: `Contingency${b.contingency_percent ? ` · ${b.contingency_percent}%` : ''}`, value: money(b.contingency) }] : []),
                  { key: 'total', label: 'Total cost', value: money(f.project_cost), strong: true, sub: 'Internal. Never shown to the client.' },
                  { key: 'std', label: `Standard${f.bands ? ` · +${f.bands.standard}%` : ''}`, value: money(f.price_before), sub: 'Normal price target' },
                  { key: 'base', label: `Baseline${f.bands ? ` · +${f.bands.baseline}%` : ''}`, value: money(f.price_baseline), sub: 'Lowest the PM may offer alone' },
                  { key: 'floor', label: `Floor${f.bands ? ` · +${f.bands.floor}%` : ''}`, value: money(f.price_floor), sub: 'Below this is not offered' },
                ]
              : [{ key: 'none', label: 'Price', value: UNKNOWN, sub: 'Shown to people who can read the costing.' }]
          }
          reference={<ReferenceRow keys={['rule', 'estimate']} />}
          note="Calculated by the platform from PSL’s costing rule. This station runs by itself: it records the platform and the time, and no one has to approve it."
        >
          <p className="sl-receipt__note">
            <strong>✓ Calculated · no action needed here.</strong> Next: Price &amp; billing split, where the PM sets the billing steps.
          </p>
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
      title="What did the client decide?"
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
          title="The approved price"
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? UNKNOWN },
            { key: 'billing', label: 'Billing split', value: stagesText(d) },
            { key: 'len', label: 'Length', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          action={command ? primary(command, 'Prepare the bid price from the approved proposal', null, () => ({})) : undefined}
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
      title="What did the client do with the SOW?"
      work={
        <>
          <ul className="sl-table" aria-label="The SOW the client received">
            <li className="sl-table__row">
              <span>Price</span>
              <span>{d.total ?? UNKNOWN}</span>
            </li>
            {stages.map((s) => (
              <li key={s.name} className="sl-table__row">
                <span>{`Billing · ${s.name}`}</span>
                <span>{price !== null && /^\d+(\.\d+)?$/.test(s.percent) ? naira(Math.round(price * Number(s.percent)) / 100) : `${s.percent}%`}</span>
              </li>
            ))}
          </ul>
          <p className="wr-hint">{d.next_step?.text ?? 'Waiting for the SOW to be sent and signed by the client.'}</p>
        </>
      }
      receipt={
        <Receipt title="Client signs · what was sent" reference={<ReferenceRow keys={['estimate', 'approvals']} />} note="The client’s signature and the signed SOW are recorded on the client’s response, which stays in the project’s documents.">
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
