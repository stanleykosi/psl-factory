'use client';

// 14 Dec 2026 (FL8 Cash forecast boards 1 to 6): the cash forecast line's work page, one station on screen at a time. Money in and out and Opening
// cash: Chidi has read the sources and the person checks what it found and records that they did. Review the forecast: the months, the lowest
// month and what is still owed; the reviewer approves or returns it with a reason. Internal and group versions: what was released and the group
// disclosure. Record the actuals: the existing actuals forms. Roll forward: what would be carried, read only. The calculation method, currency
// scope and group recipients read "PSL to confirm" until Setup holds them. Unknown stays Unknown, never 0.
import { useState } from 'react';

import { Tag, useIsPhone, useToastWhen } from '@/components';
import { ActualsForms } from '@/features/forecast/ActualsForms';
import { DisclosureForm } from '@/features/forecast/DisclosureForm';
import { IDS as FC, reviewHeld, reviewInputs, showsActuals } from '@/features/forecast/forecastCommands';
import { ReviewForm } from '@/features/forecast/ReviewForm';
import { useForecastEvidence } from '@/features/forecast/useForecastEvidence';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';
import { Select, TextArea } from '@/components';

import { buildAction, Chain, chidi, dayOf, Fact, Figures, Foot, Handover, NOTE_LIMIT, naira, plain, plural, PSL_TO_CONFIRM, Steps, ToConfirm, UNKNOWN, when, type ChainRow } from '../line-stations/common';
import { monthsOf, SAVE_INPUTS, SAVE_OPENING, STATIONS, stationOf, type FcStation, type Readback } from './model';

const lines = (...rows: [string, React.ReactNode, React.ReactNode?][]): ReceiptLine[] => rows.map(([label, value, sub]) => ({ key: label, label, value, sub }));
const monthWord = (m: string) => {
  const d = new Date(`${m}-01T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? m : d.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
};
const day = (d: string | null) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : UNKNOWN);
const KIND: Record<string, string> = { receivable: 'Customer money owed', other_inflow: 'Other money in', outflow: 'Money out' };

export function ForecastStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const st = r.st;
  const f = r.forecast;
  const station: FcStation = STATIONS.find((s) => s === viewed) ?? stationOf(st);
  const [pressed, setPressed] = useState('');
  const [role, setRole] = useState('');
  const [chosen, setChosen] = useState('');
  const [note, setNote] = useState('');
  const byId = (id: string) => commands.find((c) => c.id === id);
  const evidence = useForecastEvidence(ctx.workId, !!f && ((f.review_roles.length > 0 && f.audience !== 'group') || showsActuals(f)), r);
  useToastWhen(send.notice?.kind === 'success' ? 'Recorded.' : null);
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const problem = notice ? [notice.text, notice.detail].filter(Boolean).join(' ') : null;
  const ids = [SAVE_INPUTS, SAVE_OPENING, ...Object.values(FC)];
  const act = (id: string, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction | undefined => {
    const c = byId(id);
    return c ? buildAction(send, ids, pressed, setPressed, c, label, kind, held, onClick) : undefined;
  };
  const records = useReference([
    { key: 'method', label: 'Forecast method', body: <p className="st-line">{st.method === 'confirmed' ? 'The calculation chain is set in Setup.' : `The calculation chain (what counts when) is ${PSL_TO_CONFIRM}. The factory calculates with the rule Setup holds.`}</p> },
    { key: 'sources', label: 'Sources', body: <p className="st-line">{st.inputs ? `${plural(st.inputs.items.length, 'item', 'items')} and ${plural(st.inputs.openings.length, 'account', 'accounts')} · as of ${st.inputs.as_of}.` : 'The sources are not shown to you.'}</p> },
  ]);
  const toConfirm = [
    ...(st.method === 'confirmed' ? [] : [{ what: 'Forecast calculation chain', state: 'Not confirmed. It blocks only the calculation.' }]),
    { what: 'Currencies other than the forecast’s own', state: 'Scope not confirmed.' },
  ];
  const months = monthsOf(f);
  const inp = st.inputs;
  const returned = st.stage === 'rework';
  const reference = records.links;
  const prep = st.header.preparer ?? 'The preparer';

  const working = (title: string, steps: Parameters<typeof Steps>[0]['steps']) => (
    <>
      <Steps label={title} steps={steps} />
      <Foot>Chidi reads and checks. Nothing is needed from you until it has finished.</Foot>
    </>
  );

  return (
    <ReceiptProblem.Provider value={problem}>
      <div className="wr-actions fls">
        {station === 'inputs' && (
          <StationLayout
            id="station-inputs"
            label="Money in and out"
            title={chidi(phone ? 'Chidi’s read of money in and out' : 'Chidi’s read of money in and out · check it', !st.investigated)}
            badge={<Tag tone={st.investigated ? 'neutral' : 'agent'} pulse={!st.investigated}>{st.investigated ? 'Draft' : 'WORKING'}</Tag>}
            work={
              !st.investigated || !inp ? (
                working('What Chidi is reading', [{ text: 'Reading the receivables and payables', state: 'Working' }, { text: 'Placing each item in its month', state: 'Not yet' }, { text: 'Listing what is not known', state: 'Not yet' }])
              ) : (
                <>
                  {returned && st.review && (
                    <Fact tone="held" lead={<strong>The reviewer sent the forecast back</strong>} mark="!">
                      <span className="fls-aside">“{st.review.note || 'No reason given.'}” · {st.review.by}, {dayOf(st.review.at)}</span>
                    </Fact>
                  )}
                  <Handover lead={`${prep}, here is what Chidi found for ${st.header.period ?? 'the period'}.`}>
                    Chidi read the sources and placed each item. Amounts it could not read stay unknown, not zero. Check it, then save the inputs.
                  </Handover>
                  <ColHead title="What is coming in and going out" note={`${plural(inp.items.length, 'item', 'items')} · ${inp.currency}`} />
                  <Figures
                    label="Money in and out"
                    head={['Group', 'Items', 'Unknown', 'Known total']}
                    rows={(['receivable', 'other_inflow', 'outflow'] as const).map((k) => [KIND[k], inp[k].count, inp[k].unknown, naira(inp[k].known_total)])}
                  />
                  <ColHead title="Items" note="From the sources" />
                  {inp.items.map((i) => (
                    <FieldRow key={i.key} label={i.key} agent="Chidi" whyHeading="why this amount." why={`${KIND[i.kind] ?? i.kind} from ${i.owner}. ${i.amount === null ? 'The source gives no amount, so it stays unknown and is left out of the totals.' : 'The amount is as the source gives it.'}${i.original_due ? ` It was due ${day(i.original_due)}.` : ''}${i.uncertainty ? ` ${i.uncertainty}` : ''}`}>
                      <RowText label={`${i.key}, amount`}>
                        <strong>{naira(i.amount)}</strong> <span className="fls-aside">{KIND[i.kind] ?? i.kind} · {i.owner} · expected {day(i.expected_on)}</span>
                      </RowText>
                    </FieldRow>
                  ))}
                  {inp.omissions.length > 0 && (
                    <Fact tone="held" lead={<strong>Left out on purpose</strong>}>
                      <span className="fls-aside">{inp.omissions.join('; ')}</span>
                    </Fact>
                  )}
                  <Foot>Chidi reads and places. The sources are kept as given; to change a figure, correct the source and start the forecast again.</Foot>
                </>
              )
            }
            receipt={
              <Receipt
                title="Inputs · updates as you change"
                lines={inp ? lines(['Money in, known', naira(inp.money_in_known)], ['Money out, known', naira(inp.money_out_known)], ['Net, known', naira(inp.net_known), 'Before the unknown amounts'], ['Unknown amounts', inp.receivable.unknown + inp.other_inflow.unknown + inp.outflow.unknown]) : []}
                card={phone}
                action={act(SAVE_INPUTS, 'Save the inputs', 'primary', st.investigated ? null : 'Chidi has not finished reading the sources.', () => void send.run(byId(SAVE_INPUTS)!))}
                note={st.inputs_saved ? `Saved by ${st.inputs_saved.by} on ${when(st.inputs_saved.at)}.` : 'Records you and the time. Next: opening cash.'}
                reference={reference}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'opening' && (
          <StationLayout
            id="station-opening"
            label="Opening cash"
            title={chidi(phone ? 'Chidi’s opening cash' : 'Chidi’s opening cash · check it', false)}
            badge={<Tag tone="neutral">Draft</Tag>}
            work={
              <>
                <Handover lead="Here is the cash the forecast starts from.">Each account’s balance is as the source gives it, on the day it was observed.</Handover>
                <ColHead title="Accounts" note={inp ? plural(inp.openings.length, 'account', 'accounts') : ''} />
                {(inp?.openings ?? []).map((o) => (
                  <FieldRow key={o.account} label={o.account} agent="Chidi" whyHeading="why this balance." why={`The balance observed on ${day(o.observed_on)}, as the source gives it. Chidi does not estimate balances.`}>
                    <RowText label={`${o.account}, balance`}>
                      <strong>{naira(o.amount)}</strong> <span className="fls-aside">Observed {day(o.observed_on)}</span>
                    </RowText>
                  </FieldRow>
                ))}
                <FieldRow label="Currency scope" bare agent="Chidi" whyHeading="why I leave this to you." why="Whether balances in other currencies are in or out of this forecast is a PSL decision. Chidi does not choose it.">
                  <RowText label="Currency scope">
                    <strong>{inp?.currency ?? UNKNOWN} only</strong> <span className="fls-aside">Other currencies are left out until PSL sets the scope.</span>
                  </RowText>
                  <span className="st-note">{PSL_TO_CONFIRM}</span>
                </FieldRow>
                <Foot>Chidi reads the balances; it does not move or estimate cash.</Foot>
              </>
            }
            receipt={
              <Receipt
                title="Opening cash · updates as you change"
                lines={lines(['Opening cash', naira(inp?.opening_total), inp ? plural(inp.openings.length, 'account', 'accounts') : undefined], ['Currency', inp?.currency ?? UNKNOWN, 'Other currencies: PSL to confirm'])}
                card={phone}
                action={act(SAVE_OPENING, 'Save the opening cash', 'primary', st.inputs_saved ? null : 'Save the inputs first.', () => void send.run(byId(SAVE_OPENING)!))}
                note={st.opening_saved ? `Saved by ${st.opening_saved.by} on ${when(st.opening_saved.at)}.` : 'Records you and the time. The forecast is then worked out.'}
                reference={reference}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'review' && (
          <ReviewStation
            st={st}
            months={months}
            phone={phone}
            reference={reference}
            toConfirm={toConfirm}
            prep={prep}
            decide={
              f && f.review_roles.length > 0 && f.audience !== 'group' && byId(FC.review)
                ? (() => {
                    const command = byId(FC.review)!;
                    const roleNow = f.review_roles.length === 1 ? f.review_roles[0] : role;
                    const held = reviewHeld({ role: roleNow, evidence: chosen, note }, false);
                    const go = (verdict: string) => void send.run(command, reviewInputs({ role: roleNow, verdict, evidence: chosen, note }, false)).then((o) => o === 'sent' && (setChosen(''), setNote('')));
                    return {
                      form: (
                        <section className="fls-decide" aria-label="Your decision">
                          {f.review_roles.length > 1 && <Select label="Role" placeholder="Choose your role" options={f.review_roles.map((x) => ({ value: x, label: x }))} value={role || undefined} onChange={setRole} />}
                          {evidence.status === 'ready' && evidence.choices.length > 0 ? <Select label="Evidence" placeholder="Choose the evidence" options={evidence.choices.map((c) => ({ value: String(c.id), label: c.label }))} value={chosen || undefined} onChange={setChosen} /> : <p className="st-foot">{evidence.status === 'loading' ? 'Loading the evidence…' : 'There is no evidence on file to attach to a decision yet.'}</p>}
                          <TextArea label="Reason, needed for every decision" limit={NOTE_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
                        </section>
                      ),
                      approve: act(FC.review, 'Approve the forecast', 'primary', held, () => go('approve')),
                      back: act(FC.review, `Return to ${prep}`, 'secondary', held, () => go('return')),
                    };
                  })()
                : null
            }
            st_f={f}
          />
        )}
        {station === 'versions' && (
          <StationLayout
            id="station-versions"
            label="Internal and group versions"
            title={plain('Internal and group versions')}
            badge={st.review?.verdict === 'approve' ? <Tag tone="done">APPROVED</Tag> : <Tag tone="waiting">WAITING</Tag>}
            work={
              <>
                <Handover lead={st.review?.verdict === 'approve' ? `${st.review.by} approved the forecast on ${when(st.review.at)}.` : 'The forecast has not been approved yet.'}>
                  {st.audience === 'group' ? 'This is the group’s version.' : 'The internal version goes to its reviewers; the group sees only the rows and fields chosen below.'}
                </Handover>
                <ColHead title="Delivery" note={`${st.receipts} delivery ${st.receipts === 1 ? 'receipt' : 'receipts'}`} />
                <FieldRow label="Internal version" bare>
                  <RowText label="Internal version">
                    <strong>{st.review?.verdict === 'approve' ? 'Released' : 'Not released'}</strong> <span className="fls-aside">{st.receipts > 0 ? `${plural(st.receipts, 'receipt', 'receipts')} on file` : 'No delivery receipt yet'}</span>
                  </RowText>
                </FieldRow>
                <FieldRow label="Group version" bare agent="Chidi" whyHeading="why this is held." why="The group sees only what the disclosure chooses and the group reviewer approves. The recipients and fields come from Setup.">
                  <RowText label="Group version">
                    <strong>{st.audience === 'group' ? 'In review' : 'Not sent'}</strong> <span className="fls-aside">{st.recipients.length > 0 ? `To ${st.recipients.join(', ')}` : 'Recipients not set'}</span>
                  </RowText>
                  {st.recipients.length === 0 && <span className="st-note">{PSL_TO_CONFIRM}</span>}
                </FieldRow>
                {f && byId(FC.disclosure) && f.disclosure && (
                  <DisclosureForm key={JSON.stringify([f.disclosure.configuration_id, f.disclosure.selected_rows, f.disclosure.selected_fields, f.disclosure.selected_metadata])} forecast={f} send={send} command={byId(FC.disclosure)!} />
                )}
                {f && byId(FC.groupReview) && f.review_roles.length > 0 && <ReviewForm send={send} command={byId(FC.groupReview)!} roles={f.review_roles} group evidence={evidence} />}
                <Foot>Chidi drafts what the group would see; people approve it. Nothing goes to the group until its reviewer approves.</Foot>
              </>
            }
            receipt={
              <Receipt title="Versions" lines={lines(['Internal', st.review?.verdict === 'approve' ? 'Approved' : 'Not approved'], ['Group', st.audience === 'group' ? 'In review' : 'Not sent'], ['Delivery receipts', st.receipts])} card={phone} note="The buttons for each version are in the forms on this page." reference={reference}>
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {station === 'actuals' && (
          <StationLayout
            id="station-actuals"
            label="Record the actuals"
            title={plain('Record the actuals')}
            work={
              f && showsActuals(f) ? (
                <>
                  <Handover lead="Match what happened to what was forecast.">Record the month’s actuals from evidence, then match each to its forecast item.</Handover>
                  <ActualsForms forecast={f} workId={ctx.workId} readback={r} send={send} commands={commands} evidence={evidence} />
                </>
              ) : (
                <Fact lead={<strong>No month is open for actuals</strong>}>
                  <span className="fls-aside">{st.can_actuals ? 'Actuals open once the forecast is released.' : 'You can’t record actuals on this forecast.'}</span>
                </Fact>
              )
            }
            receipt={<Receipt title="Actuals" lines={lines(['Months', months.length])} card={phone} note="Each form on this page records its own step." reference={reference} />}
          />
        )}
        {station === 'roll' && (
          <StationLayout
            id="station-roll"
            label="Roll forward"
            title={plain('Roll forward')}
            work={
              <>
                <Handover lead="What would be carried into the next forecast.">Rolling forward needs a new forecast from the sources; it can’t be started from this page yet.</Handover>
                <ColHead title="Still owed after its month" note={plural(st.unsettled.length, 'item', 'items')} />
                {st.unsettled.length === 0 && <Fact lead={<strong>Nothing is carried</strong>} />}
                {st.unsettled.map((u) => (
                  <FieldRow key={u.key} label={u.key} bare>
                    <RowText label={`${u.key}, still owed`}>
                      <strong>{naira(u.residual)}</strong> <span className="fls-aside">{KIND[u.kind] ?? u.kind} · expected {day(u.expected_on)}</span>
                    </RowText>
                  </FieldRow>
                ))}
                <FieldRow label="Roll forward" bare>
                  <RowText label="Roll forward">
                    <strong>Not available from this page yet</strong>
                  </RowText>
                  <span className="st-note">{PSL_TO_CONFIRM}</span>
                </FieldRow>
              </>
            }
            receipt={<Receipt title="Roll forward" lines={lines(['Carried', plural(st.unsettled.length, 'item', 'items')])} card={phone} note="Nothing is carried until a new forecast is started." reference={reference} />}
          />
        )}
        {records.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Decide = { form: React.ReactNode; approve?: PrimaryAction; back?: PrimaryAction } | null;

function ReviewStation({ st, months, phone, reference, toConfirm, prep, decide, st_f }: { st: Readback['st']; months: ReturnType<typeof monthsOf>; phone: boolean; reference: React.ReactNode; toConfirm: { what: string; state: string }[]; prep: string; decide: Decide; st_f: Readback['forecast'] }) {
  const calculating = st.stage === 'calculate' || st.stage === 'source';
  const approved = st.review?.verdict === 'approve';
  const peak = Math.max(0, ...months.map((m) => Math.abs(Number(m.closing ?? 0))));
  const chain: ChainRow[] = [
    { key: 'prep', mark: 'done', who: <>Prepared by · {prep}</>, what: st.opening_saved ? `Inputs saved · ${when(st.opening_saved.at)}` : '' },
    { key: 'rev', mark: approved ? 'done' : decide ? 'you' : 'next', who: <>Reviewer of the forecast{decide ? ' · you' : ''}</>, what: approved ? `Approved · ${st.review?.by}, ${dayOf(st.review!.at)}` : decide ? 'Your review is needed' : 'Waiting for the reviewer' },
    { key: 'rel', mark: 'next', who: 'The factory', what: 'Releases the approved forecast' },
  ];
  return (
    <StationLayout
      id="station-review"
      label="Review the forecast"
      title={plain(phone ? 'The cash forecast' : 'What you are reviewing · the cash forecast')}
      badge={calculating ? <Tag tone="agent" pulse>CALCULATING</Tag> : approved ? <Tag tone="done">APPROVED</Tag> : undefined}
      work={
        calculating ? (
          <>
            <Steps label="What the factory is doing" steps={[{ text: 'Placing each item in its month', state: 'Done' }, { text: 'Working out each month’s closing cash', detail: st.method === 'confirmed' ? 'With the calculation chain in Setup' : `Calculation chain: ${PSL_TO_CONFIRM}`, state: 'Working' }, { text: 'Finding the lowest month', state: 'Not yet' }]} />
            <Foot>You can leave this page. The forecast reviewer is told when it is ready.</Foot>
          </>
        ) : (
          <>
            <Handover lead={`${prep} saved the inputs and Chidi worked out the forecast.`}>Chidi explains the calculation; the factory does it. Unknown amounts are left out of the totals and listed.</Handover>
            <ColHead title="Closing cash by month" note="Naira · read only" />
            {months.length > 0 && (
              <div className="fls-chart" role="img" aria-label={`Closing cash by month. Lowest: ${st.lowest ? `${monthWord(st.lowest.month)}, ${naira(st.lowest.closing)}` : UNKNOWN}`}>
                {months.map((m) => (
                  <div key={m.month} className="fls-chart__bar" data-low={st.lowest?.month === m.month}>
                    <div className="fls-chart__fill" style={{ height: `${peak > 0 && m.closing !== null ? Math.round((Math.abs(Number(m.closing)) / peak) * 100) : 0}%` }} />
                    <span>{monthWord(m.month).slice(0, 3)}</span>
                  </div>
                ))}
              </div>
            )}
            <Figures label="The months" head={['Month', 'Opening', 'In', 'Out', 'Closing']} rows={months.map((m) => [monthWord(m.month), naira(m.opening), naira(m.inflow), naira(m.outflow), naira(m.closing)])} />
            <FieldRow label="Lowest month" agent="Chidi" whyHeading="why this month." why="The month with the smallest closing cash among the months that have a known closing figure.">
              <RowText label="Lowest month">
                <strong>{st.lowest ? monthWord(st.lowest.month) : UNKNOWN}</strong> <span className="fls-aside">{st.lowest ? `Closing ${naira(st.lowest.closing)}` : ''}</span>
              </RowText>
            </FieldRow>
            {st.unsettled.length > 0 && (
              <FieldRow label="Still owed after its month" agent="Chidi" whyHeading="what is carried." why="These items had an amount still owed, or unknown, after their expected date.">
                <RowText label="Still owed">
                  <strong>{plural(st.unsettled.length, 'item', 'items')}</strong> <span className="fls-aside">{st.unsettled.map((u) => u.key).join(', ')}</span>
                </RowText>
              </FieldRow>
            )}
            <FieldRow label="Calculation" bare>
              <RowText label="Calculation">
                <strong>{st.method === 'confirmed' ? 'Set in Setup' : 'Calculation chain not confirmed'}</strong>
              </RowText>
              {st.method !== 'confirmed' && <span className="st-note">{PSL_TO_CONFIRM}</span>}
            </FieldRow>
            {decide?.form}
            {!decide && st_f === null && <Foot>The forecast’s review controls are not shown to you.</Foot>}
            <Foot>Chidi explains; the factory calculates; you decide.</Foot>
          </>
        )
      }
      receipt={
        <Receipt
          title="Review · the cash forecast"
          lines={lines(['Opening cash', naira(st.opening_cost)], ['Closing cash', naira(st.closing)], ['Lowest month', st.lowest ? monthWord(st.lowest.month) : UNKNOWN, st.lowest ? naira(st.lowest.closing) : undefined])}
          card={phone}
          action={decide?.approve}
          more={decide?.back ? [decide.back] : undefined}
          note={decide ? 'Records you and the time. Returning goes to the preparer with your reason.' : approved ? 'The forecast is approved.' : 'Only the forecast reviewer decides this. This page changes nothing for you.'}
          reference={reference}
        >
          <ToConfirm items={toConfirm} />
          <Chain rows={chain} />
        </Receipt>
      }
    />
  );
}
