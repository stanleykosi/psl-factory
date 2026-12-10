'use client';
/* eslint-disable no-restricted-syntax -- the board draws compact one-line row controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 10 Dec 2026 (L05 board 1, "Tola's plan · change anything"): the Plan station. Tola's phases are rows the PM changes in place: drag a phase to
// reorder, click into a name to retype it, step its weeks (every start and due date after it moves), add a phase, × to remove one. A field that
// differs from Tola's plan carries one small "Changed · was …" tag that floats on it. Nothing is written until the PM saves or confirms; a save is
// a new numbered revision on the planning record, and Costing's estimate stays the "was". Only the PM who may confirm the plan can change it.
import { useState, type KeyboardEvent, type ReactNode } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { AgentAvatar, Button, formatDayTime, Icon, Tag } from '@/components';
import { focusWhen, Stepper, WhyBlock } from '@/features/stations/rows';
import { Receipt, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { basePhases, changesFromTola, currentPhases, dayWords, invoiceRows, milestoneFacts, NOT_RECORDED, percentWords, phaseRows, phaseWas, stageCheck, stageSummary, type Phase, type Planning, type PlanRow, type Schedule } from './planningModel';

const DASH = '–';
const MAX_PHASES = 14;
const MAX_WEEKS = 52;
const weeksWords = (n: number) => (n === 1 ? '1 week' : `${n} weeks`);

/** What the plan station draws from: the read, the page's one press in flight and how to re-read. */
export type PlanModel = { plan: Planning; caseId: string; phone: boolean; busy: boolean; run: (send: () => Promise<unknown>, failed: string) => Promise<void>; reload: () => Promise<unknown> };

/** A phase in the editor: its words, and its weeks as typed (so the PM can clear the box before typing). */
type Row = { id: number; origin: number | null; phase: string; milestone: string; weeks: string; stage: number | null; why: string; removed: boolean };
let ids = 0;
const toRow = (p: Phase, id = ids++): Row => ({ id, origin: p.origin, phase: p.phase, milestone: p.milestone, weeks: String(p.weeks), stage: p.stage, why: p.why, removed: false });
const weeksOf = (r: Row) => (/^\d+$/.test(r.weeks.trim()) ? Number(r.weeks) : 0);
const phasesOf = (rows: Row[]): Phase[] => rows.filter((r) => !r.removed).map((r) => ({ origin: r.origin, phase: r.phase.trim(), milestone: r.milestone.trim(), weeks: weeksOf(r), stage: r.stage, why: r.why }));
const same = (a: Phase[], b: Phase[]) => JSON.stringify(a) === JSON.stringify(b);

function wasWords(was: NonNullable<ReturnType<typeof phaseWas>>): string {
  return [was.weeks !== undefined && weeksWords(was.weeks), was.phase !== undefined && `“${was.phase}”`, was.milestone !== undefined && `“${was.milestone}”`, was.stage !== undefined && was.stage].filter(Boolean).join(', ');
}

/** A value that moved, in the summary: the old one struck through, then the new one. */
const Moved = ({ was, now }: { was: string | null; now: string }) => (
  <span className="st-moved">
    {was !== null && was !== now && <s>was {was}</s>} {now}
  </span>
);

// --- the read-only table (a confirmed plan, or a person who may not change it) ---------------------------------------------------

function PlanLine({ row, why }: { row: PlanRow; why: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <div className="st-plan" role="group" aria-label={row.name}>
        <span className="st-plan__name" data-label="Milestone">
          {row.invoiceOnly ? `${row.name} (invoice stage, already due)` : row.name}
        </span>
        <span data-label="Weeks">{row.weeks === null ? DASH : row.weeks}</span>
        <span data-label="Starts">{row.starts ? dayWords(row.starts) : DASH}</span>
        <span data-label="Due">{row.due ? dayWords(row.due) : DASH}</span>
        <span data-label="Billing stage" className={row.stage ? 'st-plan__stagecell' : 'st-plan__none'}>
          {row.stage ? <span className="st-plan__stage">{`${row.stage.name} · ${percentWords(row.stage.percent)}${row.invoiceOnly ? ' · already due' : ''}`}</span> : 'None'}
        </span>
        <Button kind="text" aria-expanded={open} aria-label={`Why? ${row.name}`} onClick={() => setOpen(!open)}>
          Why?
        </Button>
      </div>
      {open && (
        <div className="st-whyrow">
          <WhyBlock>{why}</WhyBlock>
        </div>
      )}
    </>
  );
}

function PlanTable({ schedule, confirmed }: { schedule: Schedule; confirmed: boolean }) {
  const phases = currentPhases(schedule);
  const rows = [...invoiceRows(schedule), ...phaseRows(schedule, phases)];
  const rest = confirmed ? 'The plan is confirmed; a later change goes through Request a change.' : 'Only the project’s PM changes the plan, before it is confirmed.';
  return (
    <>
      <div className="st-plan st-plan--head" aria-hidden="true">
        <span>Milestone</span>
        <span>Weeks</span>
        <span>Starts</span>
        <span>Due</span>
        <span>Billing stage</span>
        <span />
      </div>
      {rows.map((row) => (
        <PlanLine
          key={row.key}
          row={row}
          why={row.invoiceOnly ? 'This is the initial payment, due when the SOW is signed. It sits above the first phase; no milestone carries it.' : `${phases[Number(row.key.slice(6))]?.why ?? ''} ${schedule.revision ? 'This phase is from the PM’s version of Tola’s plan.' : 'This is Tola’s phase.'} ${rest}`}
        />
      ))}
    </>
  );
}

// --- the editor -------------------------------------------------------------------------------------------------------------------

function EditLine({ row, line, schedule, base, index, count, update, remove, putBack, move, drag, fresh }: {
  row: Row;
  line: PlanRow | null;
  schedule: Schedule;
  base: Phase[];
  index: number;
  count: number;
  update: (patch: Partial<Row>) => void;
  remove: () => void;
  putBack: () => void;
  move: (from: number, to: number) => void;
  drag: { from: number | null; set: (i: number | null) => void };
  fresh: boolean;
}) {
  const [open, setOpen] = useState(false);
  const was = row.origin === null || row.removed ? null : phaseWas({ origin: row.origin, phase: row.phase.trim(), milestone: row.milestone.trim(), weeks: weeksOf(row), stage: row.stage, why: row.why }, base, schedule);
  const added = row.origin === null;
  const tag = row.removed ? null : added ? 'New' : was ? `Changed · was ${wasWords(was)}` : null;
  const name = row.phase.trim() || 'New phase';
  const origin = row.origin === null ? undefined : base[row.origin];
  const why = added
    ? 'You added this phase. Tola did not plan it, so it carries a billing stage only if you place one on it.'
    : `${origin?.why || row.why} ${was ? `You changed it${origin ? ` (Tola had ${weeksWords(origin.weeks)})` : ''}; the dates after it move with it.` : 'Change anything by clicking into it.'}`.trim();
  const key = (e: KeyboardEvent) => {
    if (e.key === 'ArrowUp' && index > 0) move(index, index - 1);
    else if (e.key === 'ArrowDown' && index < count - 1) move(index, index + 1);
    else return;
    e.preventDefault();
  };
  const locked = row.removed;
  return (
    <>
      <div className={`st-edit${row.removed ? ' st-edit--removed' : ''}${tag ? ' st-edit--changed' : ''}${drag.from === index ? ' st-edit--dragging' : ''}`} role="group" aria-label={name} onDragOver={(e) => drag.from !== null && e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (drag.from !== null) move(drag.from, index); drag.set(null); }}>
        <span className="st-edit__grip" role="button" tabIndex={0} draggable={!locked} aria-label={`Move ${name}. Drag it, or press the up or down arrow.`} aria-disabled={locked} onKeyDown={key} onDragStart={(e) => { e.dataTransfer?.setData('text/plain', String(index)); drag.set(index); }} onDragEnd={() => drag.set(null)}>
          <Icon name="sort" />
        </span>
        <span className="st-edit__cell st-edit__phase" data-label="Phase">
          <input ref={focusWhen(fresh)} className="psl-input st-input" aria-label="Phase" maxLength={160} readOnly={locked} value={row.phase} onChange={(e) => update({ phase: e.target.value })} />
          {tag && <span className="st-was">{tag}</span>}
        </span>
        <span className="st-edit__cell" data-label="Weeks">
          {locked ? <span className="st-text">{row.weeks}</span> : <Stepper label="Weeks" value={row.weeks} min={1} onChange={(v) => update({ weeks: v.replace(/[^\d]/g, '').slice(0, 2) })} />}
        </span>
        <span className="st-edit__cell" data-label="Starts">{line?.starts ? dayWords(line.starts) : DASH}</span>
        <span className="st-edit__cell" data-label="Milestone">
          <input className="psl-input st-input" aria-label="Milestone" maxLength={160} readOnly={locked} value={row.milestone} onChange={(e) => update({ milestone: e.target.value })} />
        </span>
        <span className="st-edit__cell" data-label="Due">{line?.due ? dayWords(line.due) : DASH}</span>
        <span className="st-edit__cell" data-label="Billing stage">
          <select className="psl-input st-input st-stage" aria-label="Billing stage" disabled={locked} value={row.stage === null ? '' : String(row.stage)} onChange={(e) => update({ stage: e.target.value === '' ? null : Number(e.target.value) })}>
            <option value="">None</option>
            {schedule.billing_stages.map((b, i) => i !== schedule.initial_stage && (
              <option key={b.name} value={i}>
                {`${b.name} · ${percentWords(b.percent)}`}
              </option>
            ))}
          </select>
        </span>
        <Button kind="text" aria-expanded={open} aria-label={`Why? ${name}`} onClick={() => setOpen(!open)}>
          Why?
        </Button>
        {row.removed ? (
          <Button kind="text" onClick={putBack}>
            Put back
          </Button>
        ) : (
          <Button kind="text" aria-label={`Remove ${name}`} onClick={remove}>
            <Icon name="close" />
          </Button>
        )}
      </div>
      {open && (
        <div className="st-whyrow">
          <WhyBlock>{why}</WhyBlock>
        </div>
      )}
    </>
  );
}

function PlanEditor({ model, schedule, reference }: { model: PlanModel; schedule: Schedule; reference: ReactNode }) {
  const { plan, phone } = model;
  const base = basePhases(schedule);
  const saved = currentPhases(schedule);
  const [rows, setRows] = useState<Row[]>(() => saved.map((p) => toRow(p)));
  const [added, setAdded] = useState<number | null>(null);
  const [from, setFrom] = useState<number | null>(null);
  const live = phasesOf(rows);
  const check = stageCheck(schedule, live);
  const lines = phaseRows(schedule, live.map((p) => ({ ...p, weeks: Math.max(p.weeks, 1) })));
  const lineOf = new Map(rows.filter((r) => !r.removed).map((r, i) => [r.id, lines[i]]));
  const dirty = !same(live, saved);
  const changes = changesFromTola(live, base, schedule);
  const moved = !same(live, base);
  const fault =
    (live.length === 0 && 'Keep at least one phase.') ||
    (live.some((p) => !p.phase || !p.milestone) && 'Name every phase and its milestone.') ||
    (live.some((p) => !Number.isInteger(p.weeks) || p.weeks < 1 || p.weeks > MAX_WEEKS) && `Weeks are a whole number from 1 to ${MAX_WEEKS}.`) ||
    (live.reduce((n, p) => n + p.weeks, 0) > MAX_WEEKS && `The plan runs up to ${MAX_WEEKS} weeks.`) ||
    (check.problems[0] ?? null);
  // moving a billing stage onto a milestone takes it off the one that held it, so a stage is never on two milestones
  const update = (id: number, patch: Partial<Row>) => setRows((all) => all.map((r) => (r.id === id ? { ...r, ...patch } : patch.stage !== undefined && patch.stage !== null && r.stage === patch.stage ? { ...r, stage: null } : r)));
  const move = (a: number, b: number) =>
    setRows((all) => {
      if (a === b || b < 0 || b >= all.length) return all;
      const out = all.slice();
      out.splice(b, 0, ...out.splice(a, 1));
      return out;
    });
  const add = () => {
    const id = ids++;
    setRows((all) => [...all, { id, origin: null, phase: '', milestone: '', weeks: '1', stage: null, why: '', removed: false }]);
    setAdded(id);
  };
  const save = () => call(liveApi.POST('/api/v1/projects/{case_id}/planning', { params: { path: { case_id: model.caseId }, ...csrfHeader }, body: { action: 'save_plan', packet_id: plan.packet_id!, revision: plan.revision, phases: live } }));
  const confirmWith = (revision: number) => call(liveApi.POST('/api/v1/projects/{case_id}/planning', { params: { path: { case_id: model.caseId }, ...csrfHeader }, body: { action: 'confirm_plan', packet_id: plan.packet_id!, revision } }));
  const confirm: PrimaryAction = {
    label: 'Confirm plan',
    reason: fault,
    busy: model.busy,
    busyLabel: 'Working…',
    disabled: model.busy,
    onClick: () =>
      void model.run(async () => {
        // the PM's changes are saved first, so the plan that is confirmed is the one on the page
        const recorded = dirty ? await save() : null;
        try {
          await confirmWith(recorded ? recorded.revision : plan.revision);
        } catch (problem) {
          if (recorded) await model.reload();
          throw problem;
        }
      }, 'Check the plan and try again.'),
  };
  const keep: PrimaryAction = { label: 'Save my changes', kind: 'secondary', reason: fault, busy: model.busy, busyLabel: 'Working…', disabled: model.busy || !dirty, onClick: () => void model.run(save, 'Check the plan and try again.') };
  const was = milestoneFacts(schedule, base);
  const now = milestoneFacts(schedule, live);
  const weeksNow = live.reduce((n, p) => n + p.weeks, 0);
  const summary: ReceiptLine[] = [
    { key: 'length', label: 'Build length', sub: `Costing said about ${schedule.weeks ?? base.reduce((n, p) => n + p.weeks, 0)}`, value: <Moved was={was.weeks === weeksNow ? null : `${was.weeks}`} now={`${weeksNow} wks`} /> },
    ...(was.pilot ? [{ key: 'pilot', label: 'Pilot go-live', value: <Moved was={dayWords(was.pilot)} now={now.pilot ? dayWords(now.pilot) : NOT_RECORDED} /> }] : []),
    ...(was.rollout ? [{ key: 'rollout', label: 'Full rollout', value: <Moved was={dayWords(was.rollout)} now={now.rollout ? dayWords(now.rollout) : NOT_RECORDED} /> }] : []),
    { key: 'milestones', label: 'Milestones', value: live.length },
    { key: 'stages', label: 'Billing stages vs SOW', sub: stageSummary(schedule, check), value: `${check.placed} of ${check.of}` },
  ];
  const revision = schedule.revision;
  return (
    <StationLayout
      id="station-plan"
      label="Plan"
      title={
        <span className="sl-work__who">
          <AgentAvatar agent="tola" size={32} />
          {phone ? (
            <span>
              <strong>Tola’s plan.</strong> Change anything.
            </span>
          ) : (
            'Tola’s plan · change anything'
          )}
        </span>
      }
      badge={changes.length > 0 ? <Tag tone="person">{changes.length === 1 ? '1 CHANGE' : `${changes.length} CHANGES`}</Tag> : undefined}
      work={
        <>
          <div className="st-edit st-edit--head" aria-hidden="true">
            <span />
            <span>Phase · drag to reorder</span>
            <span>Weeks</span>
            <span>Starts</span>
            <span>Milestone</span>
            <span>Due</span>
            <span>Billing stage</span>
            <span />
            <span />
          </div>
          {invoiceRows(schedule).map((row) => (
            <div key={row.key} className="st-plan st-plan--invoice" role="group" aria-label={row.name}>
              <span className="st-plan__name" data-label="Milestone">{`${row.name} (invoice stage, already due)`}</span>
              <span className="st-plan__stagecell" data-label="Billing stage">{row.stage && <span className="st-plan__stage">{`${row.stage.name} · ${percentWords(row.stage.percent)} · already due`}</span>}</span>
            </div>
          ))}
          {rows.map((row, i) => (
            <EditLine
              key={row.id}
              row={row}
              line={lineOf.get(row.id) ?? null}
              schedule={schedule}
              base={base}
              index={i}
              count={rows.length}
              fresh={row.id === added}
              update={(patch) => update(row.id, patch)}
              remove={() => (row.origin === null ? setRows((all) => all.filter((r) => r.id !== row.id)) : update(row.id, { removed: true }))}
              putBack={() => update(row.id, { removed: false })}
              move={move}
              drag={{ from, set: setFrom }}
            />
          ))}
          <div className="st-add">
            <Button kind="text" icon="plus" disabled={rows.length >= MAX_PHASES} onClick={add}>
              Add a phase
            </Button>
          </div>
          {!schedule.planned_start && <p className="st-foot">The planned start is not set, so no dates are shown. Set it on the project’s engagement.</p>}
        </>
      }
      receipt={
        <Receipt
          title="Plan · updates as you change"
          lines={summary}
          card={phone}
          action={confirm}
          more={dirty ? [keep] : undefined}
          summary={{ label: 'Build length', value: `${weeksNow} wks` }}
          note={
            <>
              Records you and the time when you confirm. Nothing to upload.
              {revision && <> Your changes are saved, version {revision.number} by {revision.by}, {formatDayTime(revision.at)}.</>}
            </>
          }
          back={
            moved ? (
              <Button kind="text" onClick={() => setRows(basePhases(schedule).map((p) => toRow(p)))}>
                Back to all of Tola’s phases
              </Button>
            ) : undefined
          }
          reference={reference}
        >
          <div className="st-changed">
            <span className="sl-label">Changed from Tola</span>
            <p>{changes.length > 0 ? <><strong>{changes.length === 1 ? '1 change.' : `${changes.length} changes.`}</strong> {changes.join(' ')}</> : 'Nothing yet. Click into any phase to change it.'}</p>
          </div>
          <p className="st-hint">Planning sets dates and milestones. Finance raises invoices when PMO marks a milestone complete.</p>
        </Receipt>
      }
    />
  );
}

export { PlanEditor, PlanTable, weeksWords };
