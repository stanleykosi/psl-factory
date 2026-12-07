'use client';

// 5 Dec 2026: the PM's records on the Costing line in PSL's way of working: the scope, the estimates and milestones, the
// billing split on the proposal and the SOW overview. Tola drafts the scope, the estimate (people and days per role, 6 Dec),
// the milestones and the overview; nothing she drafts is saved until the PM saves it (for the estimate: confirms it). Only what the read offers is drawn; the rules are the
// server's. What a press did is a toast; only a problem stays on the page.
// 7 Dec 2026 (CON-SP-F, "Live receipt"): each station is one page in the shared station layout (work on the left, a receipt that updates as
// the PM changes a row on the right with the one primary action); the station shown is the current one until the reader picks another in
// the block bar. The saves and every check are unchanged.
import { useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, buttonClass, Callout, formatDayTime, IconButton, Select, Tag, TextArea, TextField, useToast, useToastWhen } from '@/components';
import { Receipt, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { amountOf, dailyRate, daysText, naira, rowCost, saving, totals } from './receipt';
import {
  estimatesBody,
  estimatesForm,
  estimatesHeld,
  IDS,
  indicativeWeeks,
  NEW_ROLE,
  overviewBody,
  overviewForm,
  overviewHeld,
  scopeBody,
  scopeForm,
  scopeHeld,
  splitBody,
  splitHeld,
  stagesTotal,
  totalDays,
  withEstimateDraft,
  withMilestones,
  type DraftKind,
  type DraftResult,
  type EstimatesForm,
  type MilestoneRow,
  type RoleRow,
  type ScopeForm,
  type SowRead,
  type Stage,
  type Titled,
} from './sow';
import { stationFormId, useViewedStation } from './stationPage';
import { LinesGroup, Stepper, TitledGroup, type Changed } from './StationRows';
import { useStationReads } from './stationReads';
import { StationsAfter } from './StationsAfter';

type GroupKey = 'design_deliverables' | 'development_deliverables' | 'modules';
const GROUPS: { key: GroupKey; title: string; one: string }[] = [
  { key: 'design_deliverables', title: 'Design deliverables', one: 'design deliverable' },
  { key: 'development_deliverables', title: 'Development deliverables', one: 'development deliverable' },
  { key: 'modules', title: 'Core functional modules', one: 'module' },
];
const OUT = 'Out of scope';
const NOT_YOURS = 'Only the project’s PM records this.';
const noop = () => undefined;

function TitledList({ title, one, rows, onChange }: { title: string; one: string; rows: Titled[]; onChange: (rows: Titled[]) => void }) {
  const set = (n: number, change: Partial<Titled>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <fieldset className="wr-block">
      <legend className="wr-head">{title}</legend>
      {rows.map((row, n) => (
        <div key={n} className="wr-block">
          <TextField label={`${n + 1}. Title`} value={row.title} maxLength={120} onChange={(e) => set(n, { title: e.target.value })} />
          <TextArea label={`${n + 1}. Description`} limit={400} value={row.description} onChange={(e) => set(n, { description: e.target.value })} />
          <div className="wr-buttons">
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>{`Remove ${one} ${n + 1}`}</Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { title: '', description: '' }])}>{`Add ${one}`}</Button>
      </div>
    </fieldset>
  );
}

function Milestones({ rows, onChange }: { rows: MilestoneRow[]; onChange: (rows: MilestoneRow[]) => void }) {
  const set = (n: number, change: Partial<MilestoneRow>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <fieldset className="wr-block">
      <legend className="wr-head">Milestones by week</legend>
      {rows.map((m, n) => (
        <div key={n} className="wr-block">
          <TextField label={`Milestone ${n + 1}`} value={m.name} maxLength={160} onChange={(e) => set(n, { name: e.target.value })} />
          <TextField label="Start week" inputMode="numeric" value={m.start_week} onChange={(e) => set(n, { start_week: e.target.value })} />
          <TextField label="End week" inputMode="numeric" value={m.end_week} onChange={(e) => set(n, { end_week: e.target.value })} />
          <div className="wr-buttons">
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>{`Remove milestone ${n + 1}`}</Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { name: '', start_week: '', end_week: '' }])}>
          Add milestone
        </Button>
      </div>
    </fieldset>
  );
}

const outRows = (text: string) => (text.trim() === '' ? [] : text.split('\n'));
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

export function SowActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<SowRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const toast = useToast();
  const viewed = useViewedStation();
  const [scope, setScope] = useState(() => scopeForm(d.scope));
  const [out, setOut] = useState(() => outRows(scopeForm(d.scope).out_of_scope));
  const [estimates, setEstimates] = useState<EstimatesForm>(() => estimatesForm(d.estimates, d.running_cost_labels.map((r) => r.key)));
  const [stages, setStages] = useState<Stage[]>(() => d.split?.billing_stages ?? []);
  const [overview, setOverview] = useState(() => overviewForm(d.overview));
  const [drafting, setDrafting] = useState<DraftKind | null>(null);
  const [draftProblem, setDraftProblem] = useState<string | null>(null);
  // Tola's proposal as she made it (the saved draft, or the one just asked for): the rows are compared with it for the "Changed" marks and the saving
  const [tolaScope, setTolaScope] = useState<ScopeForm | null>(() => (d.scope?.drafted_by_agent ? scopeForm(d.scope) : null));
  const [tolaEstimate, setTolaEstimate] = useState<RoleRow[] | null>(() => {
    const roles = estimatesForm(d.estimates, []).roles;
    return roles.some((r) => r.proposed_by === 'tola') ? roles : null;
  });
  const [lastGroup, setLastGroup] = useState<string>('modules');
  const [fresh, setFresh] = useState<{ group: string; row: number } | null>(null);
  const [whyOpen, setWhyOpen] = useState<number | null>(null);
  const station = viewed ?? d.current_station ?? d.stations[d.stations.length - 1]?.key ?? 'scope';
  const reads = useStationReads(ctx.workId, d.expected_revision, station);
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const find = (id: string) => commands.find((c) => c.id === id);
  const pdf = d.pdf_url && d.pdf_url.startsWith('/api/v1/') ? d.pdf_url : null;
  const pdfLink = pdf && (
    <a className={buttonClass('secondary')} href={pdf} download>
      Download PDF
    </a>
  );
  const problem = send.notice?.kind === 'error' ? send.notice : null;

  const askTola = async (kind: DraftKind) => {
    setDrafting(kind);
    setDraftProblem(null);
    try {
      const result: DraftResult = await call(
        liveApi.POST('/api/v1/work/{work_id}/sow/draft', {
          params: { path: { work_id: ctx.workId }, header: csrfHeader.header },
          body: { expected_revision: d.expected_revision, case_revision: d.case_revision, kind },
        }),
      );
      const draft = result.draft;
      if ('modules' in draft) {
        const form = scopeForm({ ...draft, drafted_by_agent: true });
        setScope(form);
        setOut(outRows(form.out_of_scope));
        setTolaScope(form);
      } else if ('roles' in draft) {
        setEstimates((f) => {
          const next = withEstimateDraft(f, draft);
          setTolaEstimate(next.roles);
          return next;
        });
      } else if ('milestones' in draft) setEstimates((f) => withMilestones(f, draft.milestones));
      else if ('overview' in draft) setOverview(overviewForm({ ...draft, drafted_by_agent: true }));
      toast.show(kind === 'estimates' ? 'Tola proposed the estimate. Adjust it, then confirm it.' : 'Tola drafted it. Check every part before you save.');
    } catch (error) {
      setDraftProblem((error instanceof ApiError ? error : networkError()).message || 'Tola could not draft this just now.');
    } finally {
      setDrafting(null);
    }
  };

  /** The receipt's one primary action. Without the command (not the PM, or nothing to save yet) it says why it cannot be pressed. */
  const primary = (command: CommandDescriptor | undefined, label: string, held: string | null, body: () => Record<string, unknown>): PrimaryAction => {
    if (!command) return { label, onClick: noop, reason: d.record_reason ?? NOT_YOURS };
    const reason = command.disabledReason ?? send.lockedReason(command.id) ?? held;
    return { label, onClick: () => void send.run(command, body()), reason: send.busy && reason === null ? 'Working…' : reason, busy: send.pending === command.id, busyLabel: 'Saving…' };
  };
  const tolaButton = (kind: DraftKind, label: string) => (
    <Button kind="secondary" busy={drafting === kind} busyLabel="Tola is drafting…" disabled={drafting !== null || send.busy || !find(kind === 'overview' ? IDS.overview : kind === 'scope' ? IDS.scope : IDS.estimates)} onClick={() => void askTola(kind)}>
      {label}
    </Button>
  );
  const confirmedBy = (who: string, at: string) => `Confirmed by ${who} · ${formatDayTime(at)}`;
  const body = (text: string) => <p className="wr-hint">{text}</p>;

  // ---- Scope
  const scopeNow: ScopeForm = { ...scope, out_of_scope: out.join('\n') };
  const scopeCommand = find(IDS.scope);
  const changedOf = (group: GroupKey) => (n: number): Changed => {
    const was = tolaScope?.[group];
    if (!was) return null;
    const row = scope[group][n];
    if (!was[n]) return 'new';
    return was[n].title !== row.title || was[n].description !== row.description ? { was: was[n].title } : null;
  };
  const undoScope = (group: GroupKey) => (n: number) => {
    const was = tolaScope?.[group][n];
    if (was) setScope((f) => ({ ...f, [group]: f[group].map((r, i) => (i === n ? was : r)) }));
  };
  const addTo = (group: string) => {
    setLastGroup(group);
    if (group === OUT) {
      setFresh({ group, row: out.length });
      setOut((rows) => [...rows, '']);
    } else {
      setFresh({ group, row: scope[group as GroupKey].length });
      setScope((f) => ({ ...f, [group]: [...f[group as GroupKey], { title: '', description: '' }] }));
    }
  };
  const changedRows = tolaScope ? GROUPS.reduce((sum, g) => sum + scope[g.key].filter((_, n) => changedOf(g.key)(n)).length, 0) : 0;
  const scopeStation = (
    <StationLayout
      id={stationFormId('scope')}
      label="Scope"
      title={<>Tola’s scope · change anything</>}
      badge={
        <span className="sl-bar">
          {changedRows > 0 && <Tag tone="person">{plural(changedRows, 'ROW')} CHANGED</Tag>}
          {tolaButton('scope', 'Ask Tola to propose the scope')}
          <IconButton icon="plus" label="Add a line" disabled={!scopeCommand} onClick={() => addTo(lastGroup)} />
        </span>
      }
      work={
        <fieldset className="sl-ro wr-block" disabled={!scopeCommand}>
          {GROUPS.map((g) => (
            <TitledGroup
              key={g.key}
              title={g.title}
              one={g.one}
              rows={scope[g.key]}
              onChange={(rows) => setScope((f) => ({ ...f, [g.key]: rows }))}
              changedOf={changedOf(g.key)}
              onUndo={undoScope(g.key)}
              onAdd={() => addTo(g.key)}
              readOnly={!scopeCommand}
              autoFocusRow={fresh?.group === g.key ? fresh.row : null}
            />
          ))}
          <LinesGroup title={OUT} one="out-of-scope line" rows={out} onChange={setOut} onAdd={() => addTo(OUT)} readOnly={!scopeCommand} autoFocusRow={fresh?.group === OUT ? fresh.row : null} />
        </fieldset>
      }
      receipt={
        <Receipt
          title="Scope · updates as you change"
          lines={[
            { key: 'design', label: 'Design deliverables', value: scope.design_deliverables.length },
            { key: 'dev', label: 'Development deliverables', value: scope.development_deliverables.length },
            { key: 'modules', label: 'Core modules', value: scope.modules.length },
            { key: 'out', label: 'Out of scope', value: out.length },
          ]}
          action={primary(scopeCommand, 'Confirm scope', scopeHeld(scopeNow), () => scopeBody(scopeNow))}
          note={
            <>
              {d.scope && <>{confirmedBy(d.scope.recorded_by, d.scope.recorded_at)}. </>}
              {tolaScope && changedRows > 0 ? `${plural(changedRows, 'row')} changed from Tola. ` : ''}
              Estimates reads this list next. Out-of-scope rows are not costed. Records your name and the time when you confirm. Nothing to upload.
            </>
          }
        />
      }
    />
  );

  // ---- Estimates
  const roleOptions = d.roles.map((r) => ({ value: r.key, label: r.name }));
  const setRole = (n: number, change: Partial<RoleRow>) => setEstimates((f) => ({ ...f, roles: f.roles.map((r, i) => (i === n ? { ...r, ...change } : r)) }));
  const weeks = indicativeWeeks(estimates.roles, d.working_days);
  const runningLabels = Object.fromEntries(d.running_cost_labels.map((c) => [c.key, c.label]));
  const daily: Record<string, number | null> = Object.fromEntries((reads.rates?.roles ?? []).map((r) => [r.key, reads.rates?.rates_visible ? dailyRate(r.project_monthly, reads.rates.working_days) : null]));
  const mine = totals(estimates.roles, daily, estimates.running_costs);
  const tolas = tolaEstimate ? totals(tolaEstimate, daily, estimates.running_costs) : null;
  const rateKnown = reads.rates?.rates_visible === true;
  const rolesChanged = (n: number): { was: string } | null => {
    const was = tolaEstimate?.find((r) => r.role_key === estimates.roles[n].role_key);
    const now = estimates.roles[n];
    if (!was || (was.people === now.people && was.days_each === now.days_each)) return null;
    return { was: `${was.people} × ${was.days_each}` };
  };
  const estimatesCommand = find(IDS.estimates);
  const estimatesStation = (
    <StationLayout
      id={stationFormId('estimates')}
      label="Estimates"
      title={<>Tola’s estimate · change anything</>}
      badge={tolaButton('estimates', 'Ask Tola to propose the estimate')}
      work={
        <fieldset className="sl-ro wr-block" disabled={!estimatesCommand}>
          {d.roles_problem && <Callout kind="warning">{d.roles_problem}</Callout>}
          {body('Tola proposes the people and days for each role from the confirmed scope. Adjust them (or ask the team lead), then confirm: your name and the time are recorded.')}
          <ul className="sl-rows" aria-label="Roles">
            {estimates.roles.map((r, n) => {
              const changed = rolesChanged(n);
              const cost = rowCost(r, daily[r.role_key] ?? null);
              return (
                <li key={n} className={changed ? 'sl-row sl-row--changed' : 'sl-row'}>
                  <span className="sl-est" style={{ flex: '1 1 100%' }}>
                    <Select label={`Role ${n + 1}`} hideLabel options={roleOptions} value={r.role_key || undefined} placeholder="Choose a role" onChange={(v) => setRole(n, { role_key: v })} />
                    <Stepper label="People" value={r.people} onChange={(v) => setRole(n, { people: v })} />
                    <span className="sl-est__x" aria-hidden="true">×</span>
                    <Stepper label="Days each" value={r.days_each} step={5} from={0} decimal onChange={(v) => setRole(n, { days_each: v })} />
                    <span className="sl-est__x" aria-hidden="true">=</span>
                    <span className="sl-receipt__value">{`${totalDays(r) ?? '?'} d`}</span>
                    <span className="sl-est__cost">{rateKnown ? naira(cost) : ''}</span>
                    <span>
                      <Button kind="text" aria-expanded={whyOpen === n} onClick={() => setWhyOpen(whyOpen === n ? null : n)}>
                        Why?
                      </Button>
                    </span>
                    <Button kind="text" aria-label={`Remove role ${n + 1}`} onClick={() => setEstimates((f) => ({ ...f, roles: f.roles.filter((_, i) => i !== n) }))}>
                      Remove
                    </Button>
                  </span>
                  {changed && <span className="sl-was">{`Changed · was ${changed.was}`}</span>}
                  {whyOpen === n && (
                    <div className="sl-row__more">
                      <TextField label="Why" value={r.reason} maxLength={160} hint={r.proposed_by === 'tola' ? 'Proposed by Tola' : undefined} onChange={(e) => setRole(n, { reason: e.target.value })} />
                    </div>
                  )}
                </li>
              );
            })}
            <li className="sl-row sl-row--add">
              <Button kind="text" icon="plus" onClick={() => setEstimates((f) => ({ ...f, roles: [...f.roles, NEW_ROLE] }))}>
                Add a role
              </Button>
            </li>
          </ul>
          <fieldset className="wr-block">
            <legend className="wr-head">Running costs</legend>
            <p className="wr-hint">Enter 0 if there is none. Tola fills one in only when the scope clearly needs it.</p>
            {d.running_cost_labels.map((c) => (
              <TextField
                key={c.key}
                label={`${c.label} (₦, 0 if none)`}
                inputMode="decimal"
                value={estimates.running_costs[c.key] ?? ''}
                onChange={(e) => setEstimates((f) => ({ ...f, running_costs: { ...f.running_costs, [c.key]: e.target.value } }))}
              />
            ))}
          </fieldset>
          {d.estimates && <div className="wr-buttons">{tolaButton('milestones', 'Ask Tola to plan the milestones')}</div>}
          <Milestones rows={estimates.milestones} onChange={(rows) => setEstimates((f) => ({ ...f, milestones: rows }))} />
        </fieldset>
      }
      receipt={
        <Receipt
          title="Estimate · updates as you change"
          lines={[
            { key: 'days', label: 'Team days', value: daysText(mine.days), sub: tolas && tolas.days !== mine.days ? `Tola had ${daysText(tolas.days)}` : undefined },
            { key: 'cost', label: 'Team cost', value: rateKnown ? naira(mine.teamCost) : 'Unknown', sub: !rateKnown ? 'Rates are shown to people who can read the costing.' : tolas && tolas.teamCost !== mine.teamCost ? `Tola had ${naira(tolas.teamCost)}` : undefined },
            ...(tolas && rateKnown && saving(mine.teamCost, tolas.teamCost) !== null && saving(mine.teamCost, tolas.teamCost) !== 0
              ? [{ key: 'saving', label: 'Against Tola’s numbers', value: naira(saving(mine.teamCost, tolas.teamCost)) }]
              : []),
            { key: 'running', label: 'Running costs', value: naira(mine.running) },
            { key: 'sum', label: 'Team + running', value: rateKnown ? naira(mine.subtotal) : 'Unknown', strong: true },
            { key: 'len', label: 'Indicative length', value: weeks !== null ? `≈ ${weeks} weeks` : 'Unknown', sub: weeks !== null ? `Indicative duration: about ${weeks} weeks, from the longest role’s days each. A hint for planning, not a rule.` : undefined },
          ]}
          action={primary(estimatesCommand, 'Confirm the estimate', estimatesHeld(estimates, runningLabels), () => estimatesBody(estimates))}
          note={
            <>
              {d.estimates && <>{confirmedBy(d.estimates.confirmed_by, d.estimates.confirmed_at)}. </>}
              Margin, contingency and the price are worked out at the next station, Costing. Records your name and the time when you confirm. Nothing to upload.
            </>
          }
        />
      }
    />
  );

  // ---- Price and billing split
  const total = stagesTotal(stages);
  const setStage = (n: number, change: Partial<Stage>) => setStages((rows) => rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  const splitCommand = find(IDS.split);
  const figures = reads.figures?.figures_visible ? reads.figures.standard : null;
  const price = amountOf(figures?.price_before ?? d.total);
  const splitStation =
    d.proposal_id === null ? (
      <StationLayout id={stationFormId('split')} label="Price and billing split" title="Price and billing split" work={body(d.proposal_reason ?? 'There is no proposal to split yet.')} receipt={<Receipt title="Price" note="The price is worked out at the Costing station once the estimate is confirmed." />} />
    ) : (
      <StationLayout
        id={stationFormId('split')}
        label="Billing split"
        title="Price and billing split"
        badge={figures && <Tag tone="neutral">PRICE FROM THE COSTING RULE</Tag>}
        work={
          <>
            {figures && (
              <ul className="sl-table" aria-label="Prices from the costing rule">
                {[
                  ['Standard · normal price target', figures.price_before, figures.bands?.standard],
                  ['Baseline · lowest the PM may offer alone', figures.price_baseline, figures.bands?.baseline],
                  ['Floor · below this is not offered', figures.price_floor, figures.bands?.floor],
                ].map(([label, value, band]) => (
                  <li key={label} className="sl-table__row">
                    <span>{`${label}${band ? ` (+${band}%)` : ''}`}</span>
                    <span>{naira(amountOf(value))}</span>
                  </li>
                ))}
              </ul>
            )}
            {!splitCommand && d.split && body('Decisions have started, so the billing split is fixed. A revised proposal can carry a new one.')}
            {splitCommand && (
              <fieldset className="sl-ro wr-block">
                <legend className="wr-head">Billing split on the proposal</legend>
                <ul className="sl-rows" aria-label="Billing stages">
                  {stages.map((s, n) => {
                    const part = price !== null && /^\d{1,3}(\.\d{1,2})?$/.test(s.percent.trim()) ? (price * Number(s.percent)) / 100 : null;
                    return (
                      <li key={n} className="sl-row">
                        <span className="wr-block" style={{ flex: '1 1 100%' }}>
                          <TextField label={`Stage ${n + 1}`} value={s.name} maxLength={160} hint="For example Upfront" onChange={(e) => setStage(n, { name: e.target.value })} />
                          <TextField label="Percentage" inputMode="decimal" value={s.percent} hint={part !== null ? `${naira(Math.round(part * 100) / 100)} of the price` : 'For example 30'} onChange={(e) => setStage(n, { percent: e.target.value })} />
                          <TextField label="When it is billed" value={s.trigger} maxLength={160} hint="For example Before User Acceptance Testing (UAT)" onChange={(e) => setStage(n, { trigger: e.target.value })} />
                        </span>
                        <Button kind="text" onClick={() => setStages((rows) => rows.filter((_, i) => i !== n))}>{`Remove stage ${n + 1}`}</Button>
                      </li>
                    );
                  })}
                  <li className="sl-row sl-row--add">
                    <Button kind="text" icon="plus" onClick={() => setStages((rows) => [...rows, { name: '', percent: '', trigger: '' }])}>
                      Add billing stage
                    </Button>
                  </li>
                </ul>
              </fieldset>
            )}
          </>
        }
        receipt={
          <Receipt
            title="Price · updates as you change"
            lines={[
              ...(figures?.project_cost ? [{ key: 'cost', label: 'Total cost', value: naira(amountOf(figures.project_cost)), sub: 'Internal. Never shown to the client.' }] : []),
              { key: 'price', label: 'Quoted price · Standard', value: naira(price) },
              ...(figures?.margin_percent ? [{ key: 'margin', label: 'Margin on cost', value: `${figures.margin_percent}%` }] : []),
              { key: 'split', label: 'Billing split', value: total ? (total.exact ? '✓ Adds to 100%' : total.text) : 'Not yet' },
            ]}
            action={splitCommand ? primary(splitCommand, splitCommand.label, splitHeld(stages), () => splitBody(stages)) : undefined}
            note={
              <>
                {d.split && <>{confirmedBy(d.split.recorded_by, d.split.recorded_at)}. </>}
                Saving the split records your name and the time; the approvals follow.
              </>
            }
          />
        }
      />
    );

  // ---- SOW overview
  const overviewCommand = find(IDS.overview);
  const overviewStation = (
    <StationLayout
      id={stationFormId('overview')}
      label="SOW overview"
      title="Tola’s SOW draft · check it before PMO review"
      badge={tolaButton('overview', 'Ask Tola to draft the overview')}
      work={
        d.proposal_id === null || !overviewCommand ? (
          body(d.proposal_reason ?? 'The SOW overview is saved once the proposal is ready.')
        ) : (
          <fieldset className="sl-ro wr-block">
            <TextField label="One-line brief (cover)" value={overview.brief} maxLength={300} onChange={(e) => setOverview({ ...overview, brief: e.target.value })} />
            <TextArea label="Project overview" limit={3000} value={overview.overview} onChange={(e) => setOverview({ ...overview, overview: e.target.value })} />
            <TitledList title="Project objectives" one="objective" rows={overview.objectives} onChange={(rows) => setOverview({ ...overview, objectives: rows })} />
            {body('The design and development deliverables, core modules, timeline, pricing and billing, and what is out of scope come from the records you confirmed.')}
          </fieldset>
        )
      }
      receipt={
        <Receipt
          title="SOW · what the client will see"
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? 'Unknown' },
            { key: 'billing', label: 'Billing', value: d.split ? d.split.billing_stages.map((s) => s.percent).join(' / ') : 'Not proposed' },
            { key: 'len', label: 'Length', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          action={primary(overviewCommand, overviewCommand?.label ?? 'Save the SOW overview', overviewHeld(overview), () => overviewBody(overview))}
          note={
            <>
              {d.overview && <>{`Saved by ${d.overview.recorded_by} · ${formatDayTime(d.overview.recorded_at)}. `}</>}
              Internal figures (cost, contingency, margin) never reach the client.
            </>
          }
        >
          {pdfLink}
        </Receipt>
      }
    />
  );

  const other = (
    <StationsAfter station={station} d={d} reads={reads} find={find} primary={primary} send={send} pdfLink={pdfLink} daily={daily} confirmedBy={confirmedBy} />
  );
  const page = station === 'scope' ? scopeStation : station === 'estimates' ? estimatesStation : station === 'split' ? splitStation : station === 'sow' ? overviewStation : other;

  return (
    <div className="wr-actions">
      <p className="wr-hint">{d.path_label}</p>
      {draftProblem && <Callout kind="problem">{draftProblem}</Callout>}
      {page}
      {problem && (
        <Callout kind="problem">
          {problem.text}
          {problem.detail && <> {problem.detail}</>}
        </Callout>
      )}
    </div>
  );
}
