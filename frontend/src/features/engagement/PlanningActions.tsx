'use client';

// 3 Dec 2026: the planning page's writes: the PM records a department owner's decision as it was reported (the owners have no sign-in).
// 10 Dec 2026 (L05 boards): the planning page is one station at a time. Plan (Tola's plan from Costing's milestones and billing split; the
// PM confirms it), Baseline agreed (the PM records how the client agreed it) and Hand off to delivery (the receipt). The plan itself is read
// from Costing and cannot be changed here, so its rows are plain words. Which station is on screen is the work page's (useViewedStation);
// a past station reads the record and changes nothing. What a press did is told from the re-read, never the 200.
import { useState, type ReactNode } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { AgentAvatar, Button, Callout, formatDayTime, Tag, useIsPhone } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { StaffRecordsSteps } from '@/features/staff-records/StaffRecordsSteps';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { PlanEditor, PlanTable, type PlanModel } from './planStation';
import { currentPhases, dayWords, milestoneFacts, NOT_RECORDED, percentWords, planningSections, stageCheck, stageSummary, standingRows, type Planning, type PlanningReadback } from './planningModel';

import '@/features/stations/stations.css';
import './planning.css';

type Station = 'plan' | 'baseline' | 'handoff';
const METHOD: Record<string, string> = { email: 'Agreed by email', signed_pdf: 'Signed copy (PDF)' };
/** "Agreed by Funmi Adeyemi (Ibadan Dairies), recorded by Camala Chelsea": the client signer agreed; the PM recorded it. */
type Agreed = { by: string; signer?: string | null; client?: string | null };
const agreedWho = (done: Agreed | null) => (!done ? 'Recorded' : done.signer ? `${done.signer}${done.client ? ` (${done.client})` : ''}` : done.by);
function agreedBy(done: Agreed | null): string {
  if (!done) return 'Recorded';
  return done.signer ? `Agreed by ${agreedWho(done)}, recorded by ${done.by}` : `Recorded by ${done.by}`;
}
const methodWords = (m: string) => METHOD[m] ?? m.replaceAll('_', ' ');

/** The station to show when the work page does not say (its tracking read is not in): the first step that is not done. */
export function stationOf(plan: Planning | null): Station {
  if (!plan) return 'plan';
  if (plan.schedule?.handed_at) return 'handoff';
  if (plan.baseline?.state === 'adopted') return 'handoff';
  if (plan.plan_confirmation?.confirmed || plan.agreed_plan_id !== null) return 'baseline';
  return 'plan';
}

/** What every station draws from: the read and the one press in flight. */
type Model = PlanModel;

export function PlanningActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<PlanningReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const plan = 'error' in readback.planning ? null : readback.planning;
  const station: Station = viewed === 'plan' || viewed === 'baseline' || viewed === 'handoff' ? viewed : stationOf(plan);
  const reference = useReference([
    {
      key: 'records',
      label: 'The plan’s records',
      body: (
        <>
          {planningSections(readback).map((section) => (
            <SectionView key={section.key} section={section} level={3} />
          ))}
        </>
      ),
    },
  ]);
  const run = async (press: () => Promise<unknown>, failed: string) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await press();
      await reload();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : failed);
    } finally {
      setBusy(false);
    }
  };

  if (!plan) {
    return (
      <ReceiptProblem.Provider value={null}>
        <div className="wr-actions">
          <Callout kind="warning">{planningSections(readback)[0]?.items?.[0]?.text ?? 'The plan isn’t available to you here.'}</Callout>
          {reference.drawer}
        </div>
      </ReceiptProblem.Provider>
    );
  }
  const model: Model = { plan, caseId: ctx.caseId, phone, busy, run, reload };
  return (
    <ReceiptProblem.Provider value={error || null}>
      <div className="wr-actions">
        {plan.finding && <Callout kind="warning">{plan.finding}</Callout>}
        {station === 'plan' && <PlanStation model={model} reference={reference.links} />}
        {station === 'baseline' && <BaselineStation model={model} reference={reference.links} />}
        {station === 'handoff' && <HandoffStation model={model} reference={reference.links} />}
        {station === 'plan' && <DepartmentSteps model={model} commands={commands} send={send} staff={readback.staff} />}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

const weeksWords = (n: number) => (n === 1 ? '1 week' : `${n} weeks`);
const stagesWords = (n: number) => (n === 1 ? '1 billing stage' : `${n} billing stages`);

// --- station 1: the plan -----------------------------------------------------------------------------------------------------

function PlanStation({ model, reference }: { model: Model; reference: ReactNode }) {
  const { plan, phone } = model;
  const schedule = plan.schedule ?? null;
  const confirmation = plan.plan_confirmation ?? null;
  const confirmed = confirmation?.confirmed === true;
  const mine = confirmation?.can_confirm === true;
  // the PM who may confirm the plan may change it first: the phases are rows to edit (planStation)
  if (mine && schedule && plan.packet_id !== null) return <PlanEditor key={`${plan.packet_id}-${schedule.revision?.number ?? 0}`} model={model} schedule={schedule} reference={reference} />;
  const last = schedule ? standingRows(schedule).filter((r) => r.due).at(-1) : undefined;
  const check = schedule ? stageCheck(schedule, currentPhases(schedule)) : null;
  const confirm: PrimaryAction | undefined =
    mine && plan.packet_id !== null
      ? {
          label: 'Confirm plan',
          reason: null,
          busy: model.busy,
          busyLabel: 'Working…',
          disabled: model.busy,
          onClick: () =>
            void model.run(
              () => call(liveApi.POST('/api/v1/projects/{case_id}/planning', { params: { path: { case_id: model.caseId }, ...csrfHeader }, body: { action: 'confirm_plan', packet_id: plan.packet_id!, revision: plan.revision } })),
              'Check the plan and try again.',
            ),
        }
      : undefined;
  const lines: ReceiptLine[] = schedule && check
    ? [
        { key: 'length', label: 'Build length', sub: 'Tola’s phases from Costing', value: schedule.weeks ? weeksWords(schedule.weeks) : NOT_RECORDED },
        { key: 'start', label: 'Planned start', value: dayWords(schedule.planned_start, true) },
        { key: 'last', label: 'Last milestone due', value: last?.due ? dayWords(last.due, true) : NOT_RECORDED },
        { key: 'milestones', label: 'Milestones', value: currentPhases(schedule).length },
        { key: 'stages', label: 'Billing stages vs SOW', sub: stageSummary(schedule, check), value: `${check.placed} of ${check.of}` },
      ]
    : [{ key: 'none', label: 'Milestones', value: NOT_RECORDED }];
  const who = confirmation?.confirmed ? schedule?.confirmed : null;
  return (
    <StationLayout
      id="station-plan"
      label="Plan"
      title={
        <span className="sl-work__who">
          <AgentAvatar agent="tola" size={32} />
          {phone ? (
            <span>
              <strong>Tola’s plan.</strong> From Costing’s estimate.
            </span>
          ) : (
            'Tola’s plan · from Costing’s estimate'
          )}
        </span>
      }
      badge={confirmed ? <Tag tone="done">CONFIRMED</Tag> : undefined}
      work={
        <>
          <ColHead title="Milestones" note={schedule ? `${currentPhases(schedule).length} ${schedule.revision ? 'in the PM’s plan' : 'from Tola'}` : undefined} />
          {schedule ? (
            <PlanTable schedule={schedule} confirmed={confirmed} />
          ) : (
            <p className="st-foot">{plan.packet === null ? 'No plan has been drafted for this project yet.' : 'Costing holds no milestones or billing stages for this project, so there is nothing for Tola to lay out yet.'}</p>
          )}
          {schedule && !schedule.planned_start && <p className="st-foot">The planned start is not set, so no dates are shown. Set it on the project’s engagement.</p>}
          <p className="st-foot">Planning sets dates and milestones. Finance raises invoices when PMO marks a milestone complete.</p>
        </>
      }
      receipt={
        <Receipt
          title="Plan · so far"
          lines={lines}
          summary={schedule?.weeks ? { label: 'Build length', value: weeksWords(schedule.weeks) } : undefined}
          card={phone}
          action={confirm}
          note={
            confirmed ? (
              who ? (
                <>Confirmed by {who.by}, {formatDayTime(who.at)}.</>
              ) : (
                'The plan is confirmed.'
              )
            ) : mine ? (
              'Records you and the time when you confirm. Nothing to upload.'
            ) : confirmation ? (
              'Waiting for the project’s PM to confirm the plan.'
            ) : (
              'The departments record their own estimates for this plan.'
            )
          }
          reference={reference}
        />
      }
    />
  );
}

// --- the department steps that are not on the boards ----------------------------------------------------------------------------

/** What the boards do not draw but the product still does:  the steps staff record for people with no login. */
function DepartmentSteps({ model, commands, send, staff }: { model: Model; commands: LineActionsProps<PlanningReadback>['commands']; send: ReturnType<typeof useWorkCommand>; staff: PlanningReadback['staff'] }) {
  const { plan } = model;
  return (
    <>
      {plan.agreed_plan_id && <p>Agreed project plan recorded · reference {plan.agreed_plan_id}</p>}
      <StaffRecordsSteps staff={staff} commands={commands} send={send} />
    </>
  );
}

// --- station 2: baseline agreed ---------------------------------------------------------------------------------------------

function BaselineStation({ model, reference }: { model: Model; reference: ReactNode }) {
  const { plan, phone } = model;
  const baseline = plan.baseline ?? null;
  const schedule = plan.schedule ?? null;
  const agreed = baseline?.state === 'adopted';
  const [method, setMethod] = useState('');
  const [signer, setSigner] = useState<string | null>(null);
  const [sowAt, setSowAt] = useState('');
  const [prdAt, setPrdAt] = useState('');
  const editable = baseline?.can_agree === true && !agreed;
  const how = method || (baseline?.methods.length === 1 ? baseline.methods[0] : '');
  const name = (signer ?? baseline?.signer ?? '').trim();
  // agreed by email there is no document page: the server uses the signed SOW Costing recorded and the PRD recorded with it; only a signed copy asks for pages
  const copy = how === 'signed_pdf';
  const held = (!how && 'Choose how the client agreed.') || (!name && 'Name who signed for the client.') || (copy && !sowAt.trim() && 'Say where the SOW was signed.') || (copy && !prdAt.trim() && 'Say where the PRD was signed.') || (copy && sowAt.trim() === prdAt.trim() && 'The SOW and the PRD must each have their own place.') || null;
  const action: PrimaryAction | undefined = editable
    ? {
        label: 'Record baseline agreed',
        reason: held,
        busy: model.busy,
        busyLabel: 'Working…',
        disabled: model.busy,
        onClick: () =>
          void model.run(async () => {
            // the factory's own work moves the record's version after the plan is confirmed, so the version is read again just before this press
            const now = await call(liveApi.GET('/api/v1/projects/{case_id}/planning', { params: { path: { case_id: model.caseId } } }));
            await call(liveApi.POST('/api/v1/projects/{case_id}/planning', { params: { path: { case_id: model.caseId }, ...csrfHeader }, body: { action: 'agree_baseline', revision: now.revision, method: how, sow_locator: copy ? sowAt.trim() : '', prd_locator: copy ? prdAt.trim() : '', signer_name: name || undefined } }));
          }, 'Check the baseline details.'),
      }
    : undefined;
  const done = schedule?.agreed ?? null;
  const rows = schedule ? standingRows(schedule) : [];
  const facts = schedule ? milestoneFacts(schedule, currentPhases(schedule)) : null;
  const lines: ReceiptLine[] = [
    { key: 'plan', label: 'Plan', sub: schedule?.confirmed ? `Confirmed by ${schedule.confirmed.by}, ${formatDayTime(schedule.confirmed.at)}` : undefined, value: plan.plan_confirmation?.confirmed ? 'Confirmed' : 'Not yet' },
    { key: 'milestones', label: 'Milestones', value: schedule ? currentPhases(schedule).length : NOT_RECORDED },
    ...(facts?.pilot ? [{ key: 'pilot', label: 'Pilot go-live', value: dayWords(facts.pilot, true) }] : []),
    ...(facts?.rollout ? [{ key: 'rollout', label: 'Full rollout', value: dayWords(facts.rollout, true) }] : []),
    { key: 'method', label: 'Agreed', value: agreed ? 'Yes' : how ? methodWords(how) : 'Not yet' },
    { key: 'by', label: 'Agreed by', value: agreed ? agreedWho(done) : name ? name : NOT_RECORDED },
  ];
  return (
    <StationLayout
      id="station-baseline"
      label="Baseline agreed"
      title={
        <span className="sl-work__who">
          <AgentAvatar agent="tola" size={32} />
          {agreed ? 'Baseline agreed' : 'Did the client agree the plan?'}
        </span>
      }
      badge={agreed ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          {baseline?.state === 'held' && <Callout kind="warning">{baseline.held}</Callout>}
          <ColHead title="The plan being agreed" note={schedule ? `${rows.length} milestones` : undefined} />
          {rows.length > 0 ? (
            rows.map((r) => (
              <div key={r.key} className="st-line">
                <span className="st-line__body">
                  <strong>{r.name}</strong>
                  <span>{r.due ? dayWords(r.due, true) : r.endWeek ? `Week ${r.endWeek}` : NOT_RECORDED}</span>
                </span>
                {r.stage && <span className="st-note">{r.stage.name} · {percentWords(r.stage.percent)}</span>}
              </div>
            ))
          ) : (
            <p className="st-foot">There are no milestones in the plan.</p>
          )}
          {baseline && baseline.steps.length > 0 && !agreed && (
            <>
              <ColHead title="What the baseline rests on" note="Tola proposes it from Costing" />
              {baseline.steps.map((step) => (
                <div key={step.key} className="st-line">
                  <span className={step.state === 'done' ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">{step.state === 'done' ? '✓' : '·'}</span>
                  <span className="st-line__body">
                    <strong>{step.label}</strong>
                    <span>{step.detail}</span>
                  </span>
                </div>
              ))}
            </>
          )}
          {editable && baseline && (
            <>
              <ColHead title="Choose one" note="Agreed starts delivery" />
              <FieldRow label="How the client agreed" bare>
                {baseline.methods.length > 1 ? (
                  <ChoiceGroup label="How the client agreed" choices={baseline.methods.map((m) => ({ value: m, label: methodWords(m) }))} value={how || null} onChange={setMethod} />
                ) : (
                  <ChoiceGroup label="How the client agreed" choices={baseline.methods.map((m) => ({ value: m, label: methodWords(m) }))} value={how || null} onChange={setMethod} readOnly />
                )}
              </FieldRow>
              <ColHead title="What the client signed" note="Where in the signed document" />
              <FieldRow label="Who agreed" why="Tola took the name from your Costing response. Change it if someone else signed for the client.">
                <RowInput label="Who agreed" maxLength={160} value={signer ?? baseline.signer ?? ''} onChange={setSigner} />
              </FieldRow>
              <FieldRow label="Their title" why="Taken from the client’s response recorded in Costing; it is not changed here.">
                <RowText label="Their title">{baseline.signer_title ?? <span className="st-note">PSL to confirm</span>}</RowText>
              </FieldRow>
              <FieldRow label="Date agreed" why="Taken from the date the client’s response was recorded in Costing; it is not changed here.">
                <RowText label="Date agreed">{baseline.agreed_on ? dayWords(baseline.agreed_on, true) : <span className="st-note">PSL to confirm</span>}</RowText>
              </FieldRow>
              {copy ? (
                <>
                  <FieldRow label="SOW signed at" why="For example: SOW, page 9. The two places must differ.">
                    <RowInput label="SOW signed at" maxLength={500} value={sowAt} onChange={setSowAt} />
                  </FieldRow>
                  <FieldRow label="PRD signed at" why="For example: PRD, page 14.">
                    <RowInput label="PRD signed at" maxLength={500} value={prdAt} onChange={setPrdAt} />
                  </FieldRow>
                </>
              ) : (
                <FieldRow label="Where it was signed" why="Taken from the signed SOW recorded in Costing and the PRD recorded with it; nothing to enter when the client agreed by email.">
                  <RowText label="Where it was signed">The signed SOW in Costing</RowText>
                </FieldRow>
              )}
            </>
          )}
          <p className="st-foot">{agreed ? 'The baseline is locked. A later change goes through Request a change.' : editable ? 'Costing’s approvals stand; nothing is approved a second time here.' : 'Waiting for the project’s PM to record how the client agreed.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Baseline · what is being recorded"
          lines={lines}
          card={phone}
          action={action}
          note={
            agreed ? (
              done ? (
                <>{agreedBy(done)}, {formatDayTime(done.at)}. Version {done.version}.</>
              ) : (
                'The baseline is agreed.'
              )
            ) : editable ? (
              'Records you, the time and who signed for the client. Nothing to upload.'
            ) : (
              'Waiting for the project’s PM to record how the client agreed.'
            )
          }
          reference={reference}
        />
      }
    />
  );
}

// --- station 3: hand off to delivery ----------------------------------------------------------------------------------------

function HandoffStation({ model, reference }: { model: Model; reference: ReactNode }) {
  const { plan, phone } = model;
  const schedule = plan.schedule ?? null;
  const agreed = plan.baseline?.state === 'adopted';
  const dossiers = plan.readiness?.delivery_dossiers ?? [];
  const handed = Boolean(schedule?.handed_at);
  const stages = schedule?.billing_stages.length ?? 0;
  const milestones = schedule ? currentPhases(schedule).length : 0;
  const mark = (ok: boolean) => (
    <span className={ok ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">
      {ok ? '✓' : '·'}
    </span>
  );
  const line = (key: string, ok: boolean, title: string, text: ReactNode, when?: string) => (
    <div key={key} className="st-line">
      {mark(ok)}
      <span className="st-line__body">
        <strong>{title}</strong>
        <span>{text}</span>
      </span>
      {when && <span className="st-line__when">{when}</span>}
    </div>
  );
  return (
    <StationLayout
      id="station-handoff"
      label="Hand off to delivery"
      title={
        <span className="sl-work__who">
          <AgentAvatar agent="tola" size={32} />
          {handed ? 'Baseline agreed · delivery has the plan' : 'Hand off to delivery · when the baseline is agreed'}
        </span>
      }
      badge={handed ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          <ColHead title={handed ? 'Hand-off receipt' : 'What the hand-off does'} note={schedule?.handed_at ? formatDayTime(schedule.handed_at) : undefined} />
          {line('baseline', agreed, 'Baseline locked', agreed ? (schedule?.agreed ? `Version ${schedule.agreed.version} · ${agreedBy(schedule.agreed)}` : 'The signed SOW is the project’s baseline') : 'Locked when the PM records the client’s agreement', schedule?.agreed ? formatDayTime(schedule.agreed.at) : undefined)}
          {line('delivery', handed, 'Delivery record created', handed ? dossiers.map((d) => d.label).join(', ') : 'Created when the baseline is agreed', schedule?.handed_at ? formatDayTime(schedule.handed_at) : undefined)}
          {line('milestones', milestones > 0, 'Milestones in the plan', milestones > 0 ? `${milestones} ${milestones === 1 ? 'milestone' : 'milestones'}; PMO marks each one complete` : 'No milestones are recorded')}
          {line('stages', stages > 0, 'Billing stages in the SOW', stages > 0 ? `${stagesWords(stages)}; Finance raises an invoice when PMO marks a milestone complete` : 'No billing stages are recorded')}
          <p className="st-foot">{handed ? 'Nothing is left to do on this line. A later date change goes through Request a change.' : 'The factory hands the plan to delivery once the baseline is agreed. Nothing to do here.'}</p>
        </>
      }
      receipt={
        <Receipt
          title={handed ? 'Hand-off · delivery starts' : 'Hand-off · what happens next'}
          lines={[
            { key: 'baseline', label: 'Baseline', value: agreed ? 'Locked' : 'Not yet' },
            { key: 'delivery', label: 'Delivery record', value: handed ? 'Created' : 'Not yet' },
            { key: 'milestones', label: 'Milestones', value: milestones },
            { key: 'stages', label: 'Billing stages', value: stages },
          ]}
          card={phone}
          note={handed ? 'Nothing more to record on this line. The receipt stays with the project.' : 'The factory does this step by itself.'}
          reference={reference}
        />
      }
    />
  );
}

