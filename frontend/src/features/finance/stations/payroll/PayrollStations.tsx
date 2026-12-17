'use client';

// 14 Dec 2026 (FL6 Payroll costs boards): the payroll line's seven stations. Chidi has already done the work when a station opens; the
// person checks it, changes what is theirs, and presses the one button, with "Records <name> and the time" under it. The server decides
// what each reader sees: an admitted reader sees held rows by staff number and the totals; every other reader sees counts and row numbers
// only (the restricted view, board 3c) and is refused every decision.
import { useState, type ReactNode } from 'react';

import { Callout, formatDayTime, Tag, useIsPhone } from '@/components';
import { naira } from '@/features/finance/naira';
import { ChoiceGroup, ColHead, FieldRow, MoneyBox, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { Line, Money, Plain, Problem, ReasonBox, Steps, line, millions, press, PSL_TO_CONFIRM, PslMark, useReason, useStationSend, who } from '../FinanceStation';
import { decisionWords, headcountShares, IDS, isStation, koboText, type Held, type Read, type StationKey } from './model';

import '@/features/stations/stations.css';

const when = (at: string | null | undefined) => (at ? formatDayTime(at) : null);
const heldWord = (n: number) => `${n} ${n === 1 ? 'row' : 'rows'}`;

function HeldRows({ rows, admitted }: { rows: Held[]; admitted: boolean }) {
  return (
    <>
      {rows.map((h) => (
        <FieldRow
          key={h.row}
          label={`Row ${h.row}`}
          why={admitted ? 'The row stays out of every total, shown as Unknown and never as 0, until the source owner or HR fixes it.' : 'The row stays out of every total until it is fixed. Names and pay are for admitted readers.'}
        >
          <RowText label={`Row ${h.row}`}>
            {h.staff ? <span className="fs-rowno">{h.staff} · </span> : null}
            {h.finding}
          </RowText>
          <Tag tone="waiting">HELD</Tag>
        </FieldRow>
      ))}
    </>
  );
}

export function PayrollStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Read>) {
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const key: StationKey = r.view === 'recipient' ? 'publish' : isStation(viewed) ? viewed : 'combine';
  const { send, problem } = useStationSend(ctx, reload, onAccessLost);
  const reason = useReason();
  const [received, setReceived] = useState<'yes' | 'no' | null>(null);
  const [pool, setPool] = useState(r.saved.other_costs?.values.pool ? String(r.saved.other_costs.values.pool) : '');
  const [timing, setTiming] = useState<string | null>((r.saved.bu_costs?.values.timing as string | undefined) ?? null);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const admitted = r.view === 'admitted';
  const me = r.viewer;
  const reviewerName = r.reviewer ?? 'the payroll reviewer';
  const reference = useReference([
    { key: 'files', label: 'The files', body: <Plain>{r.files.map((f) => `${f.provider} · version ${f.version} · added by ${f.added_by}`).join('. ') || 'No files.'}</Plain> },
    ...(r.hr ? [{ key: 'hr', label: 'HR’s staff list', body: <Plain>Sent by HR {when(r.hr.sent_at)}{r.hr.people === null ? '' : ` · ${r.hr.people} people`}.</Plain> }] : []),
    ...(r.reviews.length > 0 ? [{ key: 'reviews', label: 'Decisions so far', body: <>{r.reviews.map((v, i) => <Line key={i} mark={v.verdict === 'approve' ? '✓' : '↩'} title={`${v.by} · ${v.verdict === 'approve' ? 'approved' : 'returned'} the ${v.purpose === 'input' ? 'files' : v.purpose}`} detail={v.note} when={when(v.at)} />)}</> }] : []),
  ]);

  // --- what Chidi is doing -------------------------------------------------------------------------------------------------
  const working = r.chidi_is !== null && ((key === 'combine' && r.stage === 'combine') || (key === 'match' && r.stage === 'match') || (key === 'totals_review' && r.stage === 'aggregate'));

  const title = (text: string) => who(phone ? text : text);
  const layout = (label: string, head: ReactNode, badge: ReactNode, work: ReactNode, receipt: ReactNode) => (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        <StationLayout id={`station-${key}`} label={label} title={head} badge={badge} work={work} receipt={receipt} />
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );

  if (working) {
    const steps =
      key === 'combine'
        ? [
            { label: 'Read both files', detail: `${r.files.length} files`, state: 'done' as const },
            { label: 'Check each file against its own control total', detail: r.files.every((f) => f.control_total_matches !== false) ? 'Both match' : 'One does not match', state: 'done' as const },
            { label: 'Line the two files up by staff number', detail: 'Chidi is lining them up', state: 'doing' as const },
            { label: 'Hold any row that does not line up', detail: 'Held rows are shown, never dropped', state: 'todo' as const },
          ]
        : key === 'match'
          ? [
              { label: 'Read HR’s staff list', detail: r.hr?.people === null || !r.hr ? 'HR’s list' : `${r.hr.people} people`, state: 'done' as const },
              { label: 'Match each person by staff number', detail: 'Chidi is matching', state: 'doing' as const },
              { label: 'Hold any row HR cannot confirm', detail: 'Held rows are shown, never dropped', state: 'todo' as const },
            ]
          : [
              { label: 'Take the approved match', detail: 'Matched staff only', state: 'done' as const },
              { label: 'Add up the staff cost by business unit', detail: 'Chidi is adding up', state: 'doing' as const },
              { label: 'Keep held staff apart', detail: 'Shown as Unknown, not 0', state: 'todo' as const },
            ];
    return layout(
      'Chidi is working',
      title(`Chidi is ${r.chidi_is}`),
      <Tag tone="agent">CHIDI IS WORKING</Tag>,
      <Steps steps={steps} />,
      <Receipt title="Not ready yet" lines={[line('wait', 'Where it stands', 'Chidi is working')]} note="Available when Chidi has finished. Nothing is recorded until you press it." reference={reference.links} />,
    );
  }

  // --- the decide block, where a review is the reader's -----------------------------------------------------------------------
  const decision = r.decision;
  const words = decision ? decisionWords[decision.purpose] : null;
  const deciding = !!(decision && words && decision.can_decide && admitted);
  const stationOfDecision: StationKey = decision?.purpose === 'match' ? 'match_review' : decision?.purpose === 'aggregate' ? 'totals_review' : 'combine';
  const decideTimeline = (
    <div className="fs-who">
      {r.files[0] && <Line mark="✓" title={`${r.files[0].added_by} · Finance`} detail="Handed the work on" when={when(r.saved.combine?.at)} />}
      <Line mark="●" title={`${me.name} · you`} detail={words?.title} />
    </div>
  );
  const decideReceipt = (lines: ReceiptLine[], nextText: string) => {
    const approve = press(send, cmd(IDS.decide), words?.approve ?? 'Approve', null, { verdict: 'approve' });
    const ret = press(send, cmd(IDS.decide), words?.ret ?? 'Return', reason.trimmed === '' ? 'Say why, so the preparer knows what to change.' : null, { verdict: 'return', note: reason.trimmed }, 'secondary');
    return (
      <Receipt
        title="Decide"
        lines={lines}
        action={approve}
        more={ret ? [ret] : undefined}
        problem={<Problem text={problem} />}
        note={`Records ${me.name} and the time. Return goes back to the preparer with your reason. There is no Reject.`}
        reference={reference.links}
      >
        {decideTimeline}
        <Plain>{nextText}</Plain>
        <ReasonBox value={reason.note} onChange={reason.setNote} placeholder="Tell the preparer what to change" />
      </Receipt>
    );
  };
  const waitingFor = (who_: string | null) => (who_ ? `Waiting for ${who_}.` : null);
  const remind = me.can_prepare && r.waiting ? [press(send, cmd(IDS.remind), `Let ${reviewerName} know it is waiting`, null, {}, 'secondary')!] : undefined;

  // --- 1 Combine the files ---------------------------------------------------------------------------------------------------
  if (key === 'combine') {
    const handed = r.saved.combine?.values.handed_on === true;
    const sheet = r.combined;
    const lines: ReceiptLine[] = [
      ...r.files.map((f) => line(`f${f.id}`, f.provider, f.people === null ? 'Unknown' : `${f.people} people`)),
      line('sheet', 'Combined sheet', sheet ? `${sheet.people} people` : 'Not yet'),
      line('held', 'Held', sheet ? heldWord(sheet.held) : 'None yet'),
    ];
    const work = (
      <>
        <ColHead title="The two files from the providers" />
        {r.period && <FieldRow label="Period"><RowText label="Period">{r.period}</RowText></FieldRow>}
        {r.files.map((f) => (
          <FieldRow key={f.id} label={f.provider} why="Pay and tax come from one provider and pension from another. Chidi lines them up by staff number and keeps both originals as received.">
            <RowText label={f.provider}>
              {f.people === null ? 'Unknown' : `${f.people} people`} · control total {f.control_total_matches === false ? 'does not match' : f.control_total_matches ? 'matches' : 'not checked'}
            </RowText>
            <Tag tone={f.control_total_matches === false || f.status === 'held' ? 'waiting' : 'done'}>{f.control_total_matches === false ? 'DIFFERS' : f.status === 'held' ? 'HELD' : 'MATCHES'}</Tag>
          </FieldRow>
        ))}
        <ColHead title="The combined sheet Chidi lined up" note={sheet ? `${sheet.people} · ${sheet.held} held` : undefined} />
        {sheet ? (
          <>
            <FieldRow label="Combined sheet" why="Every person in both files, once. A row that does not line up is held, shown and left out of every total; it is never dropped.">
              <RowText label="Combined sheet">{sheet.people} people · {sheet.complete} complete · {sheet.held} held</RowText>
            </FieldRow>
            <HeldRows rows={sheet.held_rows} admitted={admitted} />
          </>
        ) : (
          <Plain>The combined sheet appears once the files are approved and Chidi has lined them up.</Plain>
        )}
        <FieldRow label="Who can open rows" why="The payroll visibility setting names the readers who may open rows by person.">
          <RowText label="Who can open rows">{admitted ? `You can open rows by staff number. ${reviewerName} reviews the match and the totals.` : `Admitted readers only. ${reviewerName} can open rows by person; you see counts and row numbers.`}</RowText>
        </FieldRow>
      </>
    );
    const canHandOn = me.can_prepare && !handed && (r.stage === 'input_review' || r.stage === 'combine' || r.stage === 'combine_review');
    if (deciding && (decision?.purpose === 'input' || decision?.purpose === 'combine')) {
      return layout('Combine the files', title('Chidi’s combined sheet · what you are deciding'), <Tag tone="person">YOUR TURN · PAYROLL REVIEWER</Tag>, work, decideReceipt(lines, decision.purpose === 'input' ? 'Approve moves on to the combined sheet.' : 'Approve moves on to the match to HR.'));
    }
    const action = canHandOn ? press(send, cmd(IDS.combine), 'Combine the files', null) : undefined;
    return layout(
      'Combine the files',
      title('Chidi’s combined sheet · change anything'),
      <Tag tone={canHandOn ? 'person' : 'waiting'}>{canHandOn ? 'DRAFT' : handed ? 'WAITING FOR THE REVIEWER' : 'DRAFT'}</Tag>,
      work,
      <Receipt title="Payroll files · updates as you change" lines={lines} action={action} more={canHandOn ? undefined : remind} problem={<Problem text={problem} />} note={canHandOn ? `Records ${me.name} and the time. Both original files are kept as received. Matching to HR’s staff list comes next.` : (waitingFor(r.waiting) ?? 'Done.')} reference={reference.links} />,
    );
  }

  // --- 2 Match to HR ---------------------------------------------------------------------------------------------------------
  if (key === 'match') {
    const m = r.match;
    const sent = r.saved.match?.values.handed_on === true;
    const hrReceived = r.hr?.received === true;
    const canSend = me.can_prepare && !sent && (r.stage === 'match' || r.stage === 'match_review');
    const needsHr = !!r.hr && !hrReceived;
    const block = needsHr && received !== 'yes' ? 'Confirm that you received HR’s staff list.' : m === null ? 'Chidi has not matched yet.' : null;
    const lines: ReceiptLine[] = [
      line('pay', 'Staff on the pay file', m ? String(m.people) : 'Not yet'),
      line('matched', 'Matched to HR', m?.matched == null ? 'Not yet' : String(m.matched)),
      line('held', 'Held for HR', m ? heldWord(m.held) : 'None yet'),
      ...(admitted && (r.matched_by_unit?.length ?? 0) > 0 ? [line('units', 'Business units', String(r.matched_by_unit?.length))] : []),
    ];
    const work = (
      <>
        <ColHead title="HR’s staff list" note="Read-only, from HR" />
        {r.hr ? (
          <FieldRow label="HR’s list" why="HR owns staff facts. Chidi matches by staff number and never edits HR’s records.">
            <RowText label="HR’s list">Sent by HR {when(r.hr.sent_at)}{r.hr.people === null ? '' : ` · ${r.hr.people} people`}</RowText>
            {hrReceived ? (
              <Tag tone="done">RECEIVED</Tag>
            ) : r.hr.can_confirm ? (
              <ChoiceGroup label="Did you receive it" choices={[{ value: 'yes', label: 'Yes, I received it' }, { value: 'no', label: 'No' }]} value={received} onChange={(v) => setReceived(v as 'yes' | 'no')} />
            ) : (
              <Tag tone="waiting">NOT CONFIRMED</Tag>
            )}
          </FieldRow>
        ) : (
          <Plain>No HR staff list is chosen for this run, so matching can’t start. <PslMark /></Plain>
        )}
        <ColHead title="The match Chidi matched" note={m ? `${m.matched ?? 0} of ${m.people} · ${m.held} held` : undefined} />
        {m ? (
          <>
            <FieldRow label="Matched" why="Each matched person has one business unit from HR’s list.">
              <RowText label="Matched">{m.matched ?? 0} of {m.people} staff matched to HR</RowText>
            </FieldRow>
            <HeldRows rows={m.held_rows} admitted={admitted} />
          </>
        ) : (
          <Plain>The match appears once HR’s list is confirmed and Chidi has matched the people.</Plain>
        )}
        {m && m.held > 0 && (
          <FieldRow label="Until HR answers" why="HR makes any change in its own system; Chidi then re-matches the held rows.">
            <RowText label="Until HR answers">Held rows stay held. Their cost shows as Unknown and is left out of every total.</RowText>
          </FieldRow>
        )}
      </>
    );
    return layout(
      'Match to HR',
      title('Chidi’s match · change anything'),
      <Tag tone={sent ? 'waiting' : 'person'}>{sent ? 'SENT FOR REVIEW' : 'DRAFT'}</Tag>,
      work,
      <Receipt
        title="Match · updates as you change"
        lines={lines}
        action={canSend ? press(send, cmd(IDS.match), 'Send the match for review', block) : undefined}
        more={canSend ? undefined : remind}
        problem={<Problem text={problem} />}
        note={canSend ? `Records ${me.name} and the time, and that you received HR’s list. Sends an internal request only. ${reviewerName} reviews the match next.` : (sent ? `Sent for review. ${reviewerName} reviews the match next.` : 'Done.')}
        reference={reference.links}
      />,
    );
  }

  // --- 3 Review the match ----------------------------------------------------------------------------------------------------
  if (key === 'match_review') {
    const m = r.match;
    const lines: ReceiptLine[] = [line('matched', 'Matched', m?.matched == null ? 'Not yet' : `${m.matched} of ${m.people}`), line('held', admitted ? 'Held' : 'Held · by row number', m ? heldWord(m.held) : 'None yet')];
    if (!admitted) {
      return layout(
        'Review the match',
        title('The match · what you can see'),
        <Tag tone="waiting">TOTALS ONLY · WAITING FOR {reviewerName.toUpperCase()}</Tag>,
        <>
          <Callout kind="info" announce={false}>Payroll is restricted. You can see counts and held rows by number. Names and pay by person are for admitted readers only. {reviewerName} is the admitted reader for this run.</Callout>
          <ColHead title="The match · what you may see" />
          <FieldRow label="Matched"><RowText label="Matched">{m ? `${m.matched ?? 0} of ${m.people} staff` : 'Not yet'}</RowText></FieldRow>
          <FieldRow label="Held"><RowText label="Held">{m && m.held_rows.length > 0 ? m.held_rows.map((h) => `Row ${h.row}`).join(' · ') : 'None'}</RowText><span className="st-note">Shown by row number only</span></FieldRow>
          <FieldRow label="Name and pay"><RowText label="Name and pay">That isn’t available to you. Business-unit totals come at the next station.</RowText></FieldRow>
          <FieldRow label="Review"><RowText label="Review">Waiting for {reviewerName}. Only the payroll reviewer can approve or return the match.</RowText></FieldRow>
        </>,
        <Receipt title="Where this stands" lines={lines} note={`${reviewerName} decides. Nothing here changes a decision.`} reference={reference.links} />,
      );
    }
    const work = (
      <>
        <ColHead title="What you are deciding" note={m ? `${m.matched ?? 0} of ${m.people} matched` : undefined} />
        {m ? (
          <>
            <FieldRow label="Matched" why="Each matched person has one business unit from HR’s staff list.">
              <RowText label="Matched">{m.matched ?? 0} of {m.people} staff matched to HR</RowText>
            </FieldRow>
            <HeldRows rows={m.held_rows} admitted />
            <FieldRow label="Counted in totals" why="Held staff are not counted until HR confirms them. Their cost shows as Unknown, not 0.">
              <RowText label="Counted in totals">Held staff are not counted until HR confirms them.</RowText>
            </FieldRow>
          </>
        ) : (
          <Plain>The match is not ready yet.</Plain>
        )}
        <Plain>Approve moves to the totals. Return sends the match back to the preparer with your reason. There is no Reject.</Plain>
      </>
    );
    if (deciding && stationOfDecision === 'match_review') return layout('Review the match', title('The match · what you are deciding'), <Tag tone="person">YOUR TURN · PAYROLL REVIEWER</Tag>, work, decideReceipt(lines, 'Next · Review the totals. Built from the match you approve.'));
    return layout('Review the match', title('The match · what you are deciding'), <Tag tone="waiting">{r.stage === 'match_review' ? 'WAITING' : 'DONE'}</Tag>, work, <Receipt title="Where this stands" lines={lines} note={decision?.waiting_for ? `Waiting for ${decision.waiting_for}.` : (waitingFor(r.waiting) ?? 'Decided.')} reference={reference.links} />);
  }

  // --- 4 Review the totals ---------------------------------------------------------------------------------------------------
  if (key === 'totals_review') {
    const t = r.totals;
    const lines: ReceiptLine[] = t
      ? [...t.units.map((u) => line(u.unit, u.unit, <Money value={u.amount} />)), line('all', 'All units', <Money value={t.total} />, true), line('held', 'Held staff', t.held_staff === 0 ? 'None' : `${t.held_staff} · Unknown`)]
      : [line('wait', 'Totals', admitted ? 'Not yet' : 'Not available to you')];
    const work = (
      <>
        <ColHead title={`Staff cost by business unit${r.period ? ` · ${r.period}` : ''}`} note="From the approved match" />
        {t ? (
          <>
            {t.units.map((u) => (
              <FieldRow key={u.unit} label={u.unit} why="The matched staff of this unit, added up by Chidi from the approved match. A figure Chidi could not work out is shown as Unknown, never 0.">
                <RowText label={u.unit}><Money value={u.amount} />{u.staff === null ? '' : ` · ${u.staff} staff`}</RowText>
              </FieldRow>
            ))}
            <FieldRow label="All units" why="The units add up to this total.">
              <RowText label="All units"><Money value={t.total} />{` · ${t.staff} staff`}</RowText>
            </FieldRow>
            <FieldRow label="Held staff" why="Held staff are shown apart as Unknown. They join a unit only when HR confirms them.">
              <RowText label="Held staff">{t.held_staff === 0 ? 'None' : `${t.held_staff} people · Unknown, not 0`}</RowText>
            </FieldRow>
          </>
        ) : (
          <Plain>{admitted ? 'Chidi adds the totals up once the match is approved.' : 'Payroll is restricted. Business-unit totals are for admitted readers until they are published.'}</Plain>
        )}
        <Plain>Approve hands the totals to the publisher. Return sends them back to the preparer with your reason. There is no Reject. Only totals are published: no names or salaries.</Plain>
      </>
    );
    if (deciding && stationOfDecision === 'totals_review') return layout('Review the totals', title('The totals · what you are deciding'), <Tag tone="person">YOUR TURN · PAYROLL REVIEWER</Tag>, work, decideReceipt(lines, 'Next · Publish the totals. Only totals go out.'));
    return layout('Review the totals', title('The totals · what you are deciding'), <Tag tone="waiting">{r.stage === 'aggregate_review' ? 'WAITING' : 'NOT YET'}</Tag>, work, <Receipt title="Where this stands" lines={lines} note={waitingFor(r.waiting) ?? 'Decided.'} reference={reference.links} />);
  }

  // --- 5 Publish the totals --------------------------------------------------------------------------------------------------
  if (key === 'publish') {
    const p = r.publish;
    const total = p?.recipients.length ?? 0;
    const got = p?.recipients.filter((x) => x.received).length ?? 0;
    const canPublish = !!p?.can_publish && !p.published;
    const work = (
      <>
        <ColHead title="What will be sent" note={p?.published ? 'Sent' : canPublish ? 'Ready to send' : 'Not yet'} />
        <FieldRow label="Report" why="Only totals go out. Rows by person never leave the restricted run.">
          <RowText label="Report">Payroll totals by business unit{r.period ? `, ${r.period}` : ''}</RowText>
        </FieldRow>
        <FieldRow label="What is in it" why="Held staff are shown as a count, cost Unknown.">
          <RowText label="What is in it">Business-unit totals and staff counts. No names or salaries.</RowText>
        </FieldRow>
        {r.view === 'recipient' &&
          r.totals?.units.map((u) => (
            <FieldRow key={u.unit} label={u.unit}>
              <RowText label={u.unit}><Money value={u.amount} /></RowText>
            </FieldRow>
          ))}
        {p?.reviewed_by && (
          <FieldRow label="Reviewed by"><RowText label="Reviewed by">{p.reviewed_by}{p.reviewed_at ? ` · approved the totals ${when(p.reviewed_at)}` : ''}</RowText></FieldRow>
        )}
        <ColHead title={`Who receives it · ${total} recipient${total === 1 ? '' : 's'}`} note="Each confirms receipt" />
        {p?.recipients.map((x) => (
          <FieldRow key={x.name} label={x.name}><RowText label={x.name}>Receipt: {x.received ? `confirmed ${when(x.received_at) ?? ''}` : 'not yet'}</RowText></FieldRow>
        ))}
        {p && p.recipients.length === 0 && <Plain>No recipients are set. <PslMark /></Plain>}
        <Plain>Publishing is the payroll publisher’s step. The factory sends the report and checks each receipt. Chidi sends nothing.</Plain>
      </>
    );
    return layout(
      'Publish the totals',
      title('What will be sent'),
      <Tag tone={p?.published ? 'done' : canPublish ? 'person' : 'waiting'}>{p?.published ? 'PUBLISHED' : canPublish ? 'READY TO SEND' : 'NOT YET'}</Tag>,
      work,
      <Receipt
        title="Publish · payroll publisher"
        lines={[line('reviewed', 'Reviewed', p?.reviewed_by ?? 'Not yet'), line('rec', 'Recipients', String(total)), line('got', 'Receipts', `${got} of ${total}`)]}
        lead={<Tag tone="neutral">RESTRICTED</Tag>}
        action={canPublish ? press(send, cmd(IDS.publish), 'Publish the totals', null) : p?.can_receive ? press(send, cmd(IDS.receive), 'Confirm I received it', null) : undefined}
        problem={<Problem text={problem} />}
        note={canPublish ? `Records ${me.name} and the time. The factory sends it and checks each receipt. Staff costs go into the BU report afterwards.` : (p?.published ? 'Published. The factory checks each recipient’s receipt.' : (waitingFor(r.waiting) ?? 'Not ready.'))}
        reference={reference.links}
      />,
    );
  }

  // --- 6 BU staff costs and 7 Other staff costs ------------------------------------------------------------------------------
  const t = r.totals;
  if (key === 'bu_costs') {
    const saved = r.saved.bu_costs;
    const canSave = (me.finance_lead || me.can_review) && !saved;
    const lines: ReceiptLine[] = t
      ? [...t.units.map((u) => line(u.unit, `${u.unit}${u.staff === null ? '' : ` · ${u.staff} staff`}`, millions(u.amount) ?? 'Unknown')), line('all', 'Staff cost, all units', millions(t.total) ?? 'Unknown', true), ...(t.held_staff > 0 ? [line('held', 'Not yet allocated', `${t.held_staff} staff · Unknown`)] : [])]
      : [line('wait', 'Totals', 'Not available to you')];
    const work = (
      <>
        <ColHead title={`Staff cost for the BU report draft${r.period ? ` · ${r.period}` : ''}`} note="From the approved totals" />
        {t ? (
          <>
            {t.units.map((u) => (
              <FieldRow key={u.unit} label={u.unit} why="Ties to the approved totals. Nothing here changes a total.">
                <RowText label={u.unit}><Money value={u.amount} />{u.staff === null ? '' : ` · ${u.staff} staff`}</RowText>
              </FieldRow>
            ))}
            {t.held_staff > 0 && (
              <FieldRow label="Not yet allocated" why="Held staff join a unit only when HR confirms them.">
                <RowText label="Not yet allocated">{t.held_staff} staff · Unknown, waiting for HR</RowText>
                <Tag tone="waiting">HELD</Tag>
              </FieldRow>
            )}
          </>
        ) : (
          <Plain>The totals are not available to you. Individual pay stays restricted.</Plain>
        )}
        <FieldRow label="Timing" why="Your choice is recorded as yours.">
          <ChoiceGroup label="Timing" choices={[{ value: 'approved_totals', label: 'Use the approved totals' }, { value: 'wait_for_publishing', label: 'Wait for publishing' }]} value={timing} onChange={setTiming} readOnly={!canSave} />
        </FieldRow>
        <FieldRow label="Components counted" why="Which pay components count as staff cost is not set.">
          <RowText label="Components counted">Gross pay as approved</RowText><PslMark />
        </FieldRow>
        <FieldRow label="Small teams" why="No threshold is set for hiding a small team.">
          <RowText label="Small teams">No threshold is set</RowText><PslMark />
        </FieldRow>
        <FieldRow label="Who sees it"><RowText label="Who sees it">Finance only, until the small-team rule is set.</RowText></FieldRow>
        <Plain>You see totals only. Individual pay stays restricted. The Finance Lead decides which components count and approves the output.</Plain>
      </>
    );
    return layout(
      'BU staff costs',
      title('Chidi’s staff costs · change anything'),
      <Tag tone={saved ? 'done' : 'person'}>{saved ? 'ADDED' : 'DRAFT'}</Tag>,
      work,
      <Receipt
        title="BU report · staff cost"
        lines={lines}
        lead={<Tag tone="waiting">PSL TO CONFIRM · 2</Tag>}
        action={canSave ? press(send, cmd(IDS.buCosts), 'Add to the BU report draft', timing === null ? 'Choose to use the approved totals or to wait for publishing.' : null, { values: { timing } }) : undefined}
        problem={<Problem text={problem} />}
        note={saved ? `Added by ${saved.by} · ${when(saved.at)}.` : `Records ${me.name} and the time. Adds staff cost to the draft BU report. Nothing is published.`}
        reference={reference.links}
      />,
    );
  }

  // other_costs
  const saved = r.saved.other_costs;
  const canSave = (me.finance_lead || me.can_review) && !!r.saved.bu_costs && !saved;
  const staff = (t?.units ?? []).filter((u) => u.staff !== null).map((u) => ({ unit: u.unit, staff: u.staff as number }));
  const split = headcountShares(pool, staff);
  const work = (
    <>
      <ColHead title="Other staff costs · by headcount" note="Draft" />
      <FieldRow label="Pool" why="The pool is the other staff cost for the period. Leave it empty when it is not known: it is never counted as 0.">
        <MoneyBox label="Pool" value={pool} onChange={setPool} readOnly={!!saved || !canSave} />
      </FieldRow>
      <FieldRow label="Headcount used" why="Matched staff in each unit, from the approved totals.">
        <RowText label="Headcount used">{staff.length === 0 ? 'Not available to you' : `${staff.reduce((n, s) => n + s.staff, 0)} matched staff`}</RowText>
      </FieldRow>
      {split?.shares.map((s) => (
        <FieldRow key={s.unit} label={s.unit} why="The pool times this unit’s share of the matched staff, rounded down.">
          <RowText label={s.unit}>{s.staff} staff · {koboText(s.kobo)}</RowText>
        </FieldRow>
      ))}
      {split && split.leftover > 0n && (
        <FieldRow label="Left over" why="The shares add up to a little less than the pool. No rounding rule is set, so the rest is not given to any unit.">
          <RowText label="Left over">{koboText(split.leftover)} not allocated</RowText><PslMark />
        </FieldRow>
      )}
      <FieldRow label="Held staff" why="Whether held staff count once HR confirms them is not set.">
        <RowText label="Held staff">{t && t.held_staff > 0 ? `${t.held_staff} not counted` : 'None'}</RowText><PslMark />
      </FieldRow>
      <ColHead title="Held · these can’t be shared yet" note="Waiting for PSL" />
      <FieldRow label="Shared-service staff" why="No standard ratio is set. Chidi has not shared this pool and has not used 0.">
        <RowText label="Shared-service staff">Standard pool: Unknown</RowText><PslMark />
      </FieldRow>
      <FieldRow label="One executive" why="No named exception rule is on file, so nothing is allocated. Names and pay stay restricted.">
        <RowText label="One executive">Outside the standard pool · not allocated</RowText><PslMark />
      </FieldRow>
      <Plain>PSL sets the three rules: headcount, the standard shared-service ratio and the executive exception. Only those three are held.</Plain>
    </>
  );
  return layout(
    'Other staff costs',
    title('Chidi’s headcount split · draft'),
    <Tag tone={saved ? 'done' : 'person'}>{saved ? 'SAVED AS A DRAFT' : 'DRAFT'}</Tag>,
    work,
    <Receipt
      title="Other staff costs · draft"
      lines={[line('pool', 'Pool', naira(pool, 'Unknown')), line('shared', 'Shared by headcount', split ? koboText(split.shares.reduce((n, s) => n + s.kobo, 0n)) : 'Unknown'), line('ratio', 'Shared-service pool', 'No ratio set'), line('exec', 'Executive', 'No exception rule')]}
      lead={<Tag tone="waiting">PSL TO CONFIRM · 3</Tag>}
      action={canSave ? press(send, cmd(IDS.otherCosts), 'Save as a draft', pool.trim() === '' ? 'Enter the pool, or leave this draft until it is known.' : null, { values: { pool: pool.replace(/,/g, '') } }) : undefined}
      problem={<Problem text={problem} />}
      note={saved ? `Saved by ${saved.by} · ${when(saved.at)}. It can’t enter the BU report until PSL sets the headcount rule.` : `Records ${me.name} and the time. A draft only. It can’t enter the BU report until PSL sets the headcount rule. ${PSL_TO_CONFIRM}.`}
      reference={reference.links}
    />,
  );
}
