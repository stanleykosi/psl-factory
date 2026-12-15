'use client';

// 14 Dec 2026 (FL7 Business-unit report boards): the business unit report's eight stations. Chidi has already done the work when a station opens; the
// person checks it and presses the one button with "Records <name> and the time" under it. Stations 1 to 3 and 7 sit on the native BU
// services. Year to date, Chart and commentary, the report's review and Scope change are saved by people. Whatever PSL has not set
// (the budget prorating method, a tolerance, who else agrees to a reporting change, profit before tax) says "PSL to confirm" and holds
// only the step that needs it. A reader without private BU access sees no figure.
import { useState, type ReactNode } from 'react';

import { Callout, formatDayTime, Tag, useIsPhone } from '@/components';
import { naira } from '@/features/finance/naira';
import { AddLineRow, RowDate } from '@/features/stations/rows';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { Line, Money, Plain, Problem, ReasonBox, Steps, line, millions, press, PslMark, useReason, useStationSend, who } from '../FinanceStation';
import { BusinessUnitCount, BusinessUnitRevenue } from './BusinessUnitRows';
import { barShares, chidiPoints, IDS, isStation, type Read, type StationKey } from './model';

import '@/features/stations/stations.css';

const when = (at: string | null | undefined) => (at ? formatDayTime(at) : null);
const codeWords = (code: string) => code.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

export function BuStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Read>) {
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const key: StationKey = isStation(viewed) ? viewed : 'revenue';
  const { send, problem } = useStationSend(ctx, reload, onAccessLost);
  const reason = useReason();
  const sendBack = useReason();
  const result = r.result;
  const me = r.viewer;
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const savedChart = r.saved.chart;
  const initial = (savedChart?.values.points as string[] | undefined) ?? (result ? chidiPoints(result.units, (v) => naira(v)) : []);
  const [points, setPoints] = useState<string[]>(initial);
  const [draft, setDraft] = useState<string | null>((r.saved.ytd?.values.draft as string | undefined) ?? null);
  const [scope, setScope] = useState({ kind: (r.saved.scope?.values.kind as string | undefined) ?? null, past: (r.saved.scope?.values.past as string | undefined) ?? null, name: (r.saved.scope?.values.name as string | undefined) ?? '', from: (r.saved.scope?.values.effective_from as string | undefined) ?? '' });
  const reference = useReference([
    ...(result ? [{ key: 'totals', label: 'Business unit totals', body: <Plain>{result.units.map((u) => `${u.unit} ${naira(u.amount, 'Unknown')}`).join(' · ') || 'No units.'}</Plain> }] : []),
    ...(r.reviews.length > 0 ? [{ key: 'reviews', label: 'Decisions so far', body: <>{r.reviews.map((v, i) => <Line key={i} mark={v.verdict === 'approve' ? '✓' : '↩'} title={`${v.by} · ${v.verdict === 'approve' ? 'approved' : 'returned'} the ${v.purpose}`} when={when(v.at)} />)}</> }] : []),
  ]);
  const layout = (label: string, head: ReactNode, badge: ReactNode, work: ReactNode, receipt: ReactNode) => (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        <StationLayout id={`station-${key}`} label={label} title={who(head)} badge={badge} work={work} receipt={receipt} />
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
  void phone;
  const waiting = r.waiting ? `Waiting for ${r.waiting}.` : null;
  const stage = r.stage;
  const afterTotals = stage === 'disclosure_held' || stage === 'publish' || stage === 'receipt' || stage === 'complete';

  const unitRows = (rowsOf: Read['result']) =>
    rowsOf ? (
      <>
        {rowsOf.units.map((u) => (
          <FieldRow key={u.unit} label={u.unit} why="Added up from the approved sources by Chidi. A figure Chidi could not work out is shown as Unknown, never 0.">
            <RowText label={u.unit}><Money value={u.amount} /></RowText>
          </FieldRow>
        ))}
        {rowsOf.your_call.map((u) => (
          <FieldRow key={`call-${u.unit}`} label={u.unit} why={`Chidi found “${u.unit}” in the sources, but it is no business unit in Setup. It is not added as a second unit. Add it in Setup, or decide where it belongs.`}>
            <RowText label={u.unit}><Money value={u.amount} /></RowText>
            <Tag tone="waiting">Your call</Tag>
          </FieldRow>
        ))}
        {rowsOf.company_only !== null && Number(rowsOf.company_only) !== 0 && (
          <FieldRow label="Company only" why="This amount belongs to no business unit.">
            <RowText label="Company only"><Money value={rowsOf.company_only} /></RowText>
          </FieldRow>
        )}
        <FieldRow label="Total" why="The units, the company-only amount and anything held out add up to the source total.">
          <RowText label="Total"><Money value={rowsOf.allocated_total} /></RowText>
        </FieldRow>
        {rowsOf.held.length > 0 && (
          <FieldRow label="Held out" why="The line is counted in neither place until someone decides it.">
            <RowText label="Held out">{rowsOf.held.map(codeWords).join(' · ')}</RowText>
            <Tag tone="waiting">Held</Tag>
          </FieldRow>
        )}
      </>
    ) : (
      <Plain>{me.can_see_figures ? 'The figures appear once the sources are approved and Chidi has calculated.' : 'The figures aren’t available to you.'}</Plain>
    );
  const resultLines = (): ReceiptLine[] =>
    result
      ? [...result.units.map((u) => line(u.unit, u.unit, millions(u.amount) ?? 'Unknown')), line('total', 'Total', millions(result.allocated_total) ?? 'Unknown', true), ...(result.company_total !== null ? [line('accounts', 'In the accounts', millions(result.company_total) ?? 'Unknown'), line('gap', 'Gap to the accounts', result.difference === null ? 'Unknown' : (naira(result.difference) ?? 'Unknown'))] : [])]
      : [line('wait', 'Totals', me.can_see_figures ? 'Not yet' : 'Not available to you')];

  // --- Chidi is working -------------------------------------------------------------------------------------------------------
  if (r.chidi_is && key === 'costs' && stage === 'calculate' && !me.can_prepare) {
    return layout('Chidi is working', 'Chidi is calculating the totals', <Tag tone="agent">Chidi is working</Tag>, <Steps steps={[{ label: 'Check the approved sources', detail: `${r.sources.reviewed} of ${r.sources.count} approved`, state: 'done' }, { label: 'Split by business unit', detail: 'Chidi is calculating', state: 'doing' }, { label: 'Check the total against the accounts', detail: 'Held lines are shown, never dropped', state: 'todo' }]} />, <Receipt title="Not ready yet" lines={[line('wait', 'Where it stands', 'Chidi is working')]} note="Available when Chidi has finished. Nothing is recorded until you press it." reference={reference.links} />);
  }

  // --- 1 Revenue split --------------------------------------------------------------------------------------------------------
  if (key === 'revenue') {
    const toApprove = r.subjects.filter((s) => s.kind === 'source' || s.kind === 'rule');
    const canSave = stage === 'source_review' && toApprove.length > 0;
    return layout(
      'Revenue split',
      'Chidi’s revenue split · change anything',
      <Tag tone={canSave ? 'person' : 'waiting'}>{canSave ? 'DRAFT' : stage === 'source_review' ? 'WAITING' : 'DONE'}</Tag>,
      <>
        <ColHead title="What Chidi is reading" note="Nothing is recorded yet" />
        <FieldRow label="Source" why="The business unit line splits what is supplied by business unit. It follows the exact sources and exception rules chosen for this run."><RowText label="Source">{r.mode === 'staff' ? 'Payroll staff cost and its exception rules' : r.mode === 'event' ? 'Supplied events, by tag' : 'Not chosen'}</RowText></FieldRow>
        <FieldRow label="Period"><RowText label="Period">{r.period ?? 'Unknown'}{r.currency ? ` · ${r.currency}` : ''}</RowText></FieldRow>
        <FieldRow label="Sources approved" why="Each source and exception rule is approved by the business unit reviewer before the totals are calculated."><RowText label="Sources approved">{r.sources.reviewed} of {r.sources.count}</RowText></FieldRow>
        <ColHead title="Split by business unit" note="From the approved sources" />
        {unitRows(result)}
        {r.business_units && <BusinessUnitRevenue units={r.business_units} />}
        <Plain>The Finance Lead decides the exceptions. Nothing here changes the revenue map. <PslMark /></Plain>
      </>,
      <Receipt
        title="Revenue · updates as you change"
        lines={resultLines()}
        action={canSave ? press(send, cmd(IDS.sources), 'Save the revenue split', null) : undefined}
        problem={<Problem text={problem} />}
        note={canSave ? `Records ${me.name} and the time. The preparer works out the costs next.` : (waiting ?? 'Saved.')}
        reference={reference.links}
      />,
    );
  }

  // --- 2 Costs and shared costs -----------------------------------------------------------------------------------------------
  if (key === 'costs') {
    const canCalc = stage === 'calculate' && me.can_prepare;
    return layout(
      'Costs and shared costs',
      'Chidi’s costs · change anything',
      <Tag tone={canCalc ? 'person' : 'waiting'}>{canCalc ? 'DRAFT' : afterTotals || stage === 'result_review' || stage === 'historical_review' ? 'DONE' : 'NOT YET'}</Tag>,
      <>
        <ColHead title={`Totals by business unit${r.period ? ` · ${r.period}` : ''}`} note={result ? (result.status === 'held' ? 'Held' : 'Reviewed lines') : undefined} />
        {unitRows(result)}
        {r.business_units && <BusinessUnitCount units={r.business_units} />}
        <FieldRow label="Unknown values" why="Nothing is treated as 0."><RowText label="Unknown values">{result && result.units.some((u) => u.amount === null) ? 'Some units have no figure yet' : 'None'}</RowText></FieldRow>
        <Plain>Finance calculates. Chidi never edits a rule. The business unit reviewer reviews the totals next.</Plain>
      </>,
      <Receipt title="Costs · updates as you change" lines={resultLines()} action={canCalc ? press(send, cmd(IDS.calculate), 'Calculate the totals', null) : undefined} problem={<Problem text={problem} />} note={canCalc ? `Records ${me.name} and the time. The rule isn’t changed. The business unit reviewer reviews the totals next.` : (waiting ?? 'Done.')} reference={reference.links} />,
    );
  }

  // --- 3 Totals against accounts ----------------------------------------------------------------------------------------------
  if (key === 'totals') {
    const canDecide = (stage === 'result_review' || stage === 'historical_review') && me.can_review && r.subjects.length > 0;
    const back = r.returned;
    const decideReceipt = (
      <Receipt
        title="Decide"
        lines={resultLines()}
        action={press(send, cmd(IDS.decide), 'Approve the totals', null, { verdict: 'approve' })}
        more={[press(send, cmd(IDS.decide), 'Return to the Finance Lead', reason.trimmed === '' ? 'Say why, so the Finance Lead knows what to change.' : null, { verdict: 'return', note: reason.trimmed }, 'secondary')!]}
        problem={<Problem text={problem} />}
        note={`Records ${me.name} and the time. Return goes back to the Finance Lead with your reason. There is no Reject.`}
        reference={reference.links}
      >
        <div className="fs-who"><Line mark="●" title={`${me.name} · you`} detail="Your decision is needed on the totals." /></div>
        <ReasonBox value={reason.note} onChange={reason.setNote} placeholder="Tell the Finance Lead what to change" />
      </Receipt>
    );
    const work = (
      <>
        {back && <Callout kind="warning" announce={false}><strong>Returned · {when(back.at)}.</strong> {back.by} returned the totals{back.note ? `: “${back.note}”` : ''}. Decide it, then send it back.</Callout>}
        <ColHead title="What you are deciding" note="The business unit report against the accounts" />
        {unitRows(result)}
        {result && (
          <FieldRow label="Costs in the accounts" why="The accounts’ own total for the same scope. A gap is shown, never hidden.">
            <RowText label="Costs in the accounts">{result.company_total === null ? <span className="fs-unknown">Not compared</span> : <Money value={result.company_total} />}{result.difference !== null && Number(result.difference) !== 0 ? ` · ${naira(result.difference)} apart` : ''}</RowText>
          </FieldRow>
        )}
        <FieldRow label="Tolerance" why="No tolerance is set. Chidi never says a gap is small enough."><RowText label="Tolerance">No tolerance is set</RowText><PslMark /></FieldRow>
        <Plain>Approve hands the totals on. Return sends them back to the Finance Lead with your reason. There is no Reject. Chidi gives no verdict.</Plain>
      </>
    );
    if (canDecide) return layout('Totals against accounts', 'The totals · what you are deciding', <Tag tone="person">Your turn · business unit reviewer</Tag>, work, decideReceipt);
    const canSendBack = !!back && me.finance_lead;
    return layout(
      'Totals against accounts',
      back ? 'Returned · decide it, then send it back' : 'The totals · what you are deciding',
      <Tag tone={back ? 'person' : 'waiting'}>{back ? 'RETURNED TO YOU' : afterTotals ? 'DONE' : 'WAITING'}</Tag>,
      work,
      <Receipt
        title="Totals · updates as you change"
        lines={resultLines()}
        action={canSendBack ? press(send, cmd(IDS.sendBack), 'Send back for review', sendBack.trimmed === '' ? 'Say what you changed.' : null, { reason: sendBack.trimmed }) : undefined}
        problem={<Problem text={problem} />}
        note={canSendBack ? `Records ${me.name} and the time. The first totals and the reviewer’s reason stay in the history.` : (waiting ?? 'Decided.')}
        reference={reference.links}
      >
        {canSendBack && <ReasonBox value={sendBack.note} onChange={sendBack.setNote} placeholder="What did you change?" />}
      </Receipt>,
    );
  }

  // --- 4 Year to date ---------------------------------------------------------------------------------------------------------
  if (key === 'ytd') {
    const saved = r.saved.ytd;
    const canSave = !saved && me.finance_lead && afterTotals;
    return layout(
      'Year to date',
      'Chidi’s year to date · draft',
      <Tag tone={saved ? 'done' : 'person'}>{saved ? 'SAVED AS A DRAFT' : 'DRAFT'}</Tag>,
      <>
        <ColHead title="Year to date" note="From the monthly reports" />
        <FieldRow label="Months included" why="No monthly reports are connected to this page yet, so no year-to-date figure is drawn."><RowText label="Months included"><span className="fs-unknown">Not available</span></RowText></FieldRow>
        <FieldRow label="Prorating method" why="PSL hasn’t set whether to prorate the budget in a straight line or by month and season."><RowText label="Prorating method">Not set</RowText><PslMark /></FieldRow>
        <FieldRow label="Budget comparison" why="Only the budget comparison is held. It can’t go into the business unit report until PSL sets the prorating method.">
          <ChoiceGroup label="Budget comparison" choices={[{ value: 'straight_line', label: 'Show the straight line as a draft' }, { value: 'held', label: 'Hold until PSL sets it' }]} value={draft} onChange={setDraft} readOnly={!canSave} />
          <Tag tone="waiting">Draft only</Tag>
        </FieldRow>
        <Plain>Only the budget comparison is held. Chidi tells you here when the method is set.</Plain>
      </>,
      <Receipt
        title="Year to date · draft"
        lines={[line('rev', 'Revenue to date', 'Not available'), line('budget', 'Budget · straight line', 'Draft, not for the report')]}
        lead={<Tag tone="waiting">PSL to confirm · 1</Tag>}
        action={canSave ? press(send, cmd(IDS.ytd), 'Save as a draft', draft === null ? 'Choose how the comparison is held.' : null, { values: { draft } }) : undefined}
        problem={<Problem text={problem} />}
        note={saved ? `Saved by ${saved.by} · ${when(saved.at)}. It can’t go into the business unit report until PSL sets the method.` : `Records ${me.name} and the time. A draft only. It can’t go into the business unit report until PSL sets the method.`}
        reference={reference.links}
      />,
    );
  }

  // --- 5 Chart and commentary -------------------------------------------------------------------------------------------------
  if (key === 'chart') {
    const saved = savedChart;
    const canSave = me.finance_lead && !!r.saved.ytd && afterTotals && (!saved || saved.values.returned === true);
    const bars = barShares(result?.units ?? []);
    const kept = points.map((p) => p.trim()).filter(Boolean);
    return layout(
      'Chart and commentary',
      'Chidi’s chart and commentary · change anything',
      <Tag tone={saved && saved.values.returned !== true ? 'done' : 'person'}>{saved && saved.values.returned !== true ? 'SAVED AS A DRAFT' : 'DRAFT'}</Tag>,
      <>
        <ColHead title="Chart" note="Approved figures" />
        {bars.length > 0 ? (
          <div className="fs-bars" role="img" aria-label="Amount by business unit, drawn on the same scale">
            {bars.map((b) => (
              <div key={b.unit} className="fs-bar"><span>{b.unit}</span><span className="fs-bar__track"><i className="fs-bar__fill" style={{ width: `${b.pct}%` }} /></span><Money value={b.amount} /></div>
            ))}
          </div>
        ) : (
          <Plain>{me.can_see_figures ? 'No unit has a figure to draw.' : 'The figures aren’t available to you.'}</Plain>
        )}
        <ColHead title="Commentary" note="Each point is tied to a figure · no causes it can’t prove" />
        {points.map((p, i) => (
          <FieldRow key={i} bare label={`Point ${i + 1}`} why="Chidi gives no cause. The figures don’t show one." removeLabel={`Remove point ${i + 1}`} onRemove={canSave ? () => setPoints(points.filter((_, j) => j !== i)) : undefined}>
            <RowInput label={`Point ${i + 1}`} maxLength={400} value={p} readOnly={!canSave} onChange={(v) => setPoints(points.map((q, j) => (j === i ? v : q)))} />
          </FieldRow>
        ))}
        {canSave && <AddLineRow group="the commentary" onAdd={() => setPoints([...points, ''])} />}
        <FieldRow label="Profit before tax" why="Profit before tax isn’t defined for business units. It is left out, not guessed."><RowText label="Profit before tax">Not shown</RowText><PslMark /></FieldRow>
        <Plain>Chidi drafts only. The business unit reviewer reviews the report and the business unit publisher publishes it.</Plain>
      </>,
      <Receipt
        title="Report · updates as you change"
        lines={[line('chart', 'Chart', bars.length > 0 ? `${bars.length} units` : 'Not drawn'), line('points', 'Points', String(kept.length)), line('pbt', 'Profit before tax', 'Not shown')]}
        lead={<Tag tone="waiting">PSL to confirm · 1</Tag>}
        action={canSave ? press(send, cmd(IDS.chart), 'Save the draft', kept.length === 0 ? 'Keep at least one point.' : null, { values: { points: kept } }) : undefined}
        problem={<Problem text={problem} />}
        note={saved && !canSave ? `Saved by ${saved.by} · ${when(saved.at)}.` : `Records ${me.name} and the time. A draft only. The business unit reviewer reviews it and the business unit publisher publishes. Nothing is sent.`}
        reference={reference.links}
      />,
    );
  }

  // --- 6 Review the report ----------------------------------------------------------------------------------------------------
  if (key === 'review') {
    const saved = savedChart;
    const decided = r.saved.report_review;
    const sameAs = (p: string) => chidiPoints(result?.units ?? [], (v) => naira(v)).includes(p);
    const canDecide = !!saved && saved.values.returned !== true && me.can_review && !decided?.values.verdict && afterTotals;
    const work = (
      <>
        <ColHead title="The report · against Chidi’s draft" note={saved ? `${((saved.values.points as string[]) ?? []).filter((p) => !sameAs(p)).length} edited` : undefined} />
        {saved ? ((saved.values.points as string[]) ?? []).map((p, i) => (
          <FieldRow key={i} bare label={`Point ${i + 1}`} why="Each point is tied to a figure.">
            <RowText label={`Point ${i + 1}`}>{p}</RowText>
            <span className="st-note">{sameAs(p) ? 'Same as Chidi' : 'Changed'}</span>
          </FieldRow>
        )) : <Plain>The chart and commentary have not been saved yet.</Plain>}
        <FieldRow label="Profit before tax" why="Not defined for business units."><RowText label="Profit before tax">Not shown</RowText><PslMark /></FieldRow>
        <Plain>Approve hands the report to the publisher. Return sends it back to the Finance Lead with your reason.</Plain>
      </>
    );
    if (canDecide) {
      return layout('Review the report', 'The report · what you are deciding', <Tag tone="person">Your turn · business unit reviewer</Tag>, work, (
        <Receipt title="Decide" lines={[line('by', 'Saved by', saved?.by ?? '')]} action={press(send, cmd(IDS.review), 'Approve the report', null, { verdict: 'approve' })} more={[press(send, cmd(IDS.review), 'Return to the Finance Lead', reason.trimmed === '' ? 'Say why, so the Finance Lead knows what to change.' : null, { verdict: 'return', note: reason.trimmed }, 'secondary')!]} problem={<Problem text={problem} />} note={`Records ${me.name} and the time. Return goes back to the Finance Lead with your reason.`} reference={reference.links}>
          <ReasonBox value={reason.note} onChange={reason.setNote} placeholder="Tell the Finance Lead what to change" />
        </Receipt>
      ));
    }
    return layout('Review the report', 'The report · what you are deciding', <Tag tone={decided?.values.verdict === 'approve' ? 'done' : 'waiting'}>{decided?.values.verdict === 'approve' ? 'APPROVED' : decided?.values.verdict === 'return' ? 'RETURNED' : 'WAITING'}</Tag>, work, <Receipt title="Where this stands" lines={[line('by', 'Reviewer', decided ? `${decided.by} · ${decided.values.verdict === 'approve' ? 'approved' : 'returned'}` : 'Not yet')]} note={decided?.values.note ? `Reason: ${decided.values.note}` : 'The business unit reviewer approves or returns the report.'} reference={reference.links} />);
  }

  // --- 7 Publish --------------------------------------------------------------------------------------------------------------
  if (key === 'publish') {
    const p = r.publish;
    const total = p?.recipients.length ?? 0;
    const got = p?.recipients.filter((x) => x.received).length ?? 0;
    const ready = !!r.saved.ytd && !!r.saved.chart && r.saved.report_review?.values.verdict === 'approve';
    const canPublish = !!p?.can_publish && !p.published && ready;
    const mayReceive = !!p?.can_receive;
    return layout(
      'Publish',
      'What will be sent',
      <Tag tone={p?.published ? 'done' : canPublish ? 'person' : 'waiting'}>{p?.published ? 'PUBLISHED' : canPublish ? 'READY TO SEND' : 'NOT YET'}</Tag>,
      <>
        <ColHead title="What will be sent" />
        <FieldRow label="Report"><RowText label="Report">business unit report{r.period ? `, ${r.period}` : ''}</RowText></FieldRow>
        {p?.reviewed_by && <FieldRow label="Reviewed by"><RowText label="Reviewed by">{p.reviewed_by}{p.reviewed_at ? ` · approved the totals ${when(p.reviewed_at)}` : ''}</RowText></FieldRow>}
        <FieldRow label="Held back" why="Not in this report until PSL sets the prorating method."><RowText label="Held back">Year to date against budget</RowText><PslMark /></FieldRow>
        <ColHead title={`Who receives it · ${total} recipient${total === 1 ? '' : 's'}`} note="Each confirms receipt" />
        {p?.recipients.map((x) => <FieldRow key={x.name} label={x.name}><RowText label={x.name}>Receipt: {x.received ? `confirmed ${when(x.received_at) ?? ''}` : 'not yet'}</RowText></FieldRow>)}
        <Plain>The factory sends the report and checks each receipt. Chidi sends nothing.</Plain>
      </>,
      <Receipt
        title="Publish · business unit publisher"
        lines={[line('rev', 'Reviewed', p?.reviewed_by ?? 'Not yet'), line('rec', 'Recipients', String(total)), line('got', 'Receipts', `${got} of ${total}`)]}
        action={canPublish ? press(send, cmd(IDS.publish), 'Publish the business unit report', null) : mayReceive ? press(send, cmd(IDS.receive), 'Confirm I received it', null) : undefined}
        problem={<Problem text={problem} />}
        note={canPublish ? `Records ${me.name} and the time. The factory sends it and checks each receipt.` : (p?.published ? 'Published. The factory checks each recipient’s receipt.' : !ready ? 'The year to date, the chart and the report’s review come first.' : (waiting ?? 'Not ready.'))}
        reference={reference.links}
      />,
    );
  }

  // --- 8 Scope change ---------------------------------------------------------------------------------------------------------
  const saved = r.saved.scope;
  const canSave = me.finance_lead && !saved && scope.kind !== null && scope.past !== null;
  return layout(
    'Scope change',
    'Chidi’s reporting change · change anything',
    <Tag tone={saved ? 'waiting' : 'person'}>{saved ? 'SENT FOR DECISION' : 'ONLY WHEN THE LIST CHANGES'}</Tag>,
    <>
      <ColHead title="Two questions only you can answer" note="Chidi asked, you decide" />
      <FieldRow label="What is it?" why="A service line stays inside its unit; a new unit changes the list of units."><ChoiceGroup label="What is it" choices={[{ value: 'service_line', label: 'A service line inside a unit' }, { value: 'business_unit', label: 'A new business unit' }]} value={scope.kind} onChange={(v) => setScope({ ...scope, kind: v })} readOnly={!!saved || !me.finance_lead} /></FieldRow>
      <FieldRow label="Name"><RowInput label="Name" value={scope.name} onChange={(v) => setScope({ ...scope, name: v })} readOnly={!!saved || !me.finance_lead} maxLength={120} /></FieldRow>
      <FieldRow label="Past months" why="A restatement keeps the original and labels the revision."><ChoiceGroup label="Past months" choices={[{ value: 'leave', label: 'Leave as published' }, { value: 'restate', label: 'Restate' }]} value={scope.past} onChange={(v) => setScope({ ...scope, past: v })} readOnly={!!saved || !me.finance_lead} /></FieldRow>
      <FieldRow label="Effective from"><RowDate label="Effective from" value={scope.from} onChange={(v) => setScope({ ...scope, from: v })} readOnly={!!saved || !me.finance_lead} /></FieldRow>
      <FieldRow label="Who else must agree" why="No approver is set for a reporting change."><RowText label="Who else must agree">No approver is set</RowText><PslMark /></FieldRow>
      <Plain>Not part of every month. It starts only when the list of reporting categories changes. Any restatement keeps the original and labels the revision.</Plain>
    </>,
    <Receipt
      title="Change · updates as you change"
      lines={[line('what', 'The change', scope.kind === 'business_unit' ? 'A new business unit' : scope.kind === 'service_line' ? 'A service line inside a unit' : 'Not chosen'), line('from', 'Effective from', scope.from || 'Not set'), line('past', 'Past reports', scope.past === 'restate' ? 'Restated' : scope.past === 'leave' ? 'Stay as published' : 'Not chosen')]}
      lead={<Tag tone="waiting">PSL to confirm · 1</Tag>}
      action={canSave ? press(send, cmd(IDS.scope), 'Send for decision', null, { values: { kind: scope.kind, past: scope.past, name: scope.name, effective_from: scope.from || null } }) : undefined}
      problem={<Problem text={problem} />}
      note={saved ? `Sent by ${saved.by} · ${when(saved.at)}. Who else must agree is PSL to confirm.` : `Records ${me.name} and the time. Changes no report and no map. The decision and any rework come next.`}
      reference={reference.links}
    />,
  );
}
