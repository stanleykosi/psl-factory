'use client';

// 7 Dec 2026 (CON-SP-F): the Costing, Bid outcome and Client signs station pages in the shared station layout. The Costing station runs by
// itself (the platform calculates it from the confirmed estimate and PSL's costing rule), so its page is the working shown and nothing to press.
// The client's decision on the bid is recorded here (7 Dec 2026, STATION-f-bidoutcome) on the RFP's own records; the client's signature is the
// client's response panel's form, drawn on the Client signs station.
import { useState, type ReactNode } from 'react';

import { DateField, formatDate, formatDayMonth, formatDayTime, Icon, Tag, TextArea, UNKNOWN, useIsPhone } from '@/components';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { Receipt, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { amountOf, naira, rowCost } from './receipt';
import type { StationReads } from './stationReads';
import { IDS, LEVEL_NAMES, type SowRead } from './sow';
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
  caseId: string;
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

const OUTCOME_HELD_WON = 'The date and the award letter are needed to record Won.';

/** 7 Dec 2026 (STATION-f-bidoutcome): what the client decided. Won or Lost; Won needs the date and the client's award letter (outside proof,
 *  uploaded here), Lost needs only the reason the project closes with (unless a bid response was sent: its outcome keeps the client's message). The RFP services record it: Won opens the SOW, Lost closes the line. */
function BidStation({ d, find, primary, caseId }: Pick<Props, 'd' | 'find' | 'primary' | 'caseId'>) {
  const phone = useIsPhone();
  const prepare = find(IDS.bidPrice);
  const command = find(IDS.bidOutcome);
  const outcome = d.bid_outcome;
  const [result, setResult] = useState<'won' | 'lost' | null>(null);
  const [day, setDay] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [note, setNote] = useState('');
  const [reason, setReason] = useState('');
  const recorded = outcome?.recorded ?? null;
  const level = d.split?.price_level ?? 'standard';
  // a bid sent outside the factory records Lost with the reason alone; one with a recorded response keeps the client's message as proof
  const lostNeedsFile = Boolean(outcome?.sent_at);
  const showProof = result !== 'lost' || lostNeedsFile;
  const held =
    result === null
      ? 'Choose Won or Lost.'
      : result === 'won'
        ? !day || !file ? OUTCOME_HELD_WON : null
        : !reason.trim()
          ? 'The reason is needed to record Lost: the project closes with it.'
          : lostNeedsFile && (!day || !file) ? 'The date and the client’s message are needed to record Lost.' : null;
  const approvedBy = (outcome?.approved_by ?? []).map((a) => `${a.role} ${a.by}`).join(', ');
  const lastAt = (outcome?.approved_by ?? []).map((a) => a.at).sort().at(-1);
  const choice = (key: 'won' | 'lost', title: string, hint: string) => (
    <label className={result === key || recorded?.result === key ? 'sl-choice sl-choice--on' : 'sl-choice'}>
      {/* eslint-disable-next-line no-restricted-syntax -- the board's Won/Lost cards keep the outcome receipt state on the card; the shared RadioGroup cannot show a recorded, locked choice */}
      <input type="radio" name="bid-outcome" value={key} checked={result === key || recorded?.result === key} disabled={!command} onChange={() => setResult(key)} />
      <span>
        <strong>{title}</strong>
        <span>{hint}</span>
      </span>
    </label>
  );
  // the phone board draws each part as its own card, in this order: the choice, what the client sent, the lost reason, what happens next
  const phoneCard = (label: string, body: ReactNode) => (phone ? <section className="sl-card"><span className="sl-label">{label}</span>{body}</section> : body);
  const work =
    d.path !== 'rfp' ? (
      <p className="wr-hint">This is a direct proposal, so there is no bid outcome: this station is skipped and the line goes on to the SOW.</p>
    ) : prepare && !command && !outcome?.sent_at ? (
      <p className="wr-hint">The approvals are in. Prepare the bid’s price and scope from the approved proposal, then send the bid response on the RFP response line.</p>
    ) : (
      <>
        {!phone && (
          <div className="sl-colhead">
            <span>Choose one</span>
            <span>Won opens the SOW · Lost closes the project</span>
          </div>
        )}
        {phoneCard(
          'What did the client decide?',
          <fieldset className="sl-ro sl-choices" disabled={!command}>
            <legend className="cmp-sr">What did the client decide?</legend>
            {choice('won', 'Won', 'The client chose PSL')}
            {choice('lost', 'Lost', 'The client chose someone else')}
          </fieldset>,
        )}
        {recorded ? (
          <p className="wr-hint">
            {`${recorded.result === 'won' ? 'Won' : 'Lost'} · decided ${formatDate(recorded.decided_at)} · recorded by ${recorded.by}, ${formatDayTime(recorded.at)}.`}
            {recorded.file && ` ${recorded.result === 'won' ? 'Award letter' : 'The client’s message'}: ${recorded.file}.`}
            {recorded.note && ` ${recorded.result === 'lost' ? 'Reason' : 'Note'}: ${recorded.note}`}
          </p>
        ) : (
          command && (
            <>
              {showProof && (
                <>
                  {!phone && (
                    <div className="sl-colhead">
                      <span>{result === 'lost' ? 'What the client sent' : 'If won · what the client sent'}</span>
                      <span>Outside proof · upload it here</span>
                    </div>
                  )}
                  {phoneCard(
                    result === 'lost' ? 'What the client sent' : 'If won · what the client sent',
                    <div className="sl-outcome">
                      <DateField label="Date the client decided" value={day} onChange={setDay} unavailable={(iso) => (iso > new Date().toISOString().slice(0, 10) ? 'The client cannot have decided in the future.' : undefined)} />
                      <EvidencePicker caseId={caseId} value={file} onChange={setFile} accept={['.pdf']} label={result === 'lost' ? 'The client’s message (PDF)' : 'The client’s award letter'} />
                      {result !== 'lost' && <TextArea label="Note" optional limit={4000} value={note} onChange={(e) => setNote(e.target.value)} />}
                    </div>,
                  )}
                </>
              )}
              {phone ? (
                <details className="sl-card sl-card--fold" open={result === 'lost'}>
                  <summary>
                    <strong>If lost: reason (required) — the project closes with this reason</strong>
                    <svg aria-hidden="true" width="10" height="7" viewBox="0 0 12 8"><path d="M1 1.5l5 5 5-5" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
                  </summary>
                  <div>
                    <TextArea label="Reason" limit={4000} value={reason} onChange={(e) => setReason(e.target.value)} />
                  </div>
                </details>
              ) : (
                <div className={result === 'lost' ? 'sl-lost sl-lost--open' : 'sl-lost'}>
                  <p className="sl-lost__head">
                    <strong>If lost: reason (required) — the project closes with this reason</strong>
                    <Tag tone="neutral">ONLY IF YOU CHOOSE LOST</Tag>
                  </p>
                  {result === 'lost' && <TextArea label="Reason" limit={4000} value={reason} onChange={(e) => setReason(e.target.value)} />}
                </div>
              )}
            </>
          )
        )}
        {!command && !recorded && outcome?.record_reason && <p className="wr-hint">{outcome.record_reason}</p>}
      </>
    );
  return (
    <StationLayout
      id={stationFormId('bid')}
      label="Bid outcome"
      cards={phone}
      title={<span className="sl-work__who"><Icon name="doc" />What did the client decide?</span>}
      badge={command && <Tag tone="person">YOUR TURN</Tag>}
      work={work}
      receipt={
        <Receipt
          title={phone ? 'What happens next' : 'Bid outcome · what happens next'}
          card
          held
          lead={
            phone ? (
              <>
                <p><strong>Won →</strong> SOW in PSL’s layout, drafted by Tola.</p>
                <p><strong>Lost →</strong> the project closes with the reason.</p>
                <p className="sl-label">The approved price that was sent</p>
              </>
            ) : (
              <>
                <div>
                  <p className="sl-label">If won</p>
                  <p className="sl-receipt__note"><strong>SOW in PSL’s layout</strong>, drafted by Tola. You check it next.</p>
                </div>
                <div>
                  <p className="sl-label">If lost</p>
                  <p className="sl-receipt__note"><strong>The project closes</strong> with the reason you give. Nothing is deleted.</p>
                </div>
                <p className="sl-label">The approved price that was sent</p>
              </>
            )
          }
          lines={[
            { key: 'price', label: `Price · ${LEVEL_NAMES[level]}`, value: d.bid?.sent ?? d.total ?? UNKNOWN },
            { key: 'billing', label: 'Billing split', value: stagesText(d) },
            { key: 'len', label: 'Length', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          action={command ? primary(command, 'Record outcome', held, () => ({ result, ...(showProof ? { decided_on: day, upload_id: file?.upload_id } : {}), note: result === 'lost' ? reason.trim() : note.trim() })) : prepare ? primary(prepare, 'Prepare the bid price', null, () => ({})) : undefined}
          note={command ? (phone ? 'Records your name and the time.' : 'Records your name and the time. The choice and the award letter stay in the history.') : undefined}
          reference={<ReferenceRow keys={['bid', 'approvals']} />}
        >
          {approvedBy && !phone && (
            <div>
              <p className="sl-label">Approved by</p>
              <p className="sl-receipt__note">{`${approvedBy}${lastAt ? ` · ${formatDayMonth(lastAt)}` : ''}`}</p>
            </div>
          )}
        </Receipt>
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
