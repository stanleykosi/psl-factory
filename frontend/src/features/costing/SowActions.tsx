'use client';
/* eslint-disable no-restricted-syntax -- the running-cost strip draws the board's compact labelled ₦ inputs, which the shared field (label above) cannot */

// 5 Dec 2026: the PM's records on the Costing line in PSL's way of working: the scope, the estimates and milestones, the
// billing split on the proposal and the SOW overview. Tola drafts the scope, the estimate (people and days per role, 6 Dec),
// the milestones and the overview; nothing she drafts is saved until the PM saves it (for the estimate: confirms it). Only what the read offers is drawn; the rules are the
// server's. What a press did is a toast; only a problem stays on the page.
// 7 Dec 2026 (CON-SP-F, "Live receipt"): each station is one page in the shared station layout (work on the left, a receipt that updates as
// the PM changes a row on the right with the one primary action); the station shown is the current one until the reader picks another in
// the block bar. The saves and every check are unchanged.
import { Fragment, useState, type ReactNode } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { AgentAvatar, Button, buttonClass, formatDayTime, Icon, IconButton, Select, Tag, TextArea, TextField, useIsPhone, useToast } from '@/components';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { amountOf, dailyRate, daysText, naira, rowCost, saving, thousandthsOf, totals } from './receipt';
import {
  estimatesBody,
  estimatesForm,
  estimatesHeld,
  IDS,
  indicativeWeeks,
  weekDays,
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
  LEVEL_NAMES,
  type DraftKind,
  type DraftResult,
  type PriceLevel,
  type EstimatesForm,
  type RoleRow,
  type ScopeForm,
  type SowRead,
  type Stage,
  type Titled,
} from './sow';
import { ReferenceLink, ReferenceRow } from './ReferenceDrawer';
import { stationFormId, useViewedStation } from './stationPage';
import { LinesGroup, MilestoneRows, MoneyBox, Stepper, TitledGroup, type Changed } from './StationRows';
import { useStationReads } from './stationReads';
import { StationsAfter } from './StationsAfter';

type GroupKey = 'design_deliverables' | 'development_deliverables' | 'modules';
const GROUPS: { key: GroupKey; title: string; one: string }[] = [
  { key: 'design_deliverables', title: 'Design deliverables', one: 'design deliverable' },
  { key: 'development_deliverables', title: 'Development deliverables', one: 'development deliverable' },
  { key: 'modules', title: 'Core modules', one: 'module' },
];
const OUT = 'Out of scope';
const PRICE_ORDER: PriceLevel[] = ['standard', 'baseline', 'floor'];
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

const outRows = (text: string) => (text.trim() === '' ? [] : text.split('\n'));
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

export function SowActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<SowRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const toast = useToast();
  const viewed = useViewedStation();
  const [scope, setScope] = useState(() => scopeForm(d.scope));
  const [out, setOut] = useState(() => outRows(scopeForm(d.scope).out_of_scope));
  const [estimates, setEstimates] = useState<EstimatesForm>(() => estimatesForm(d.estimates, d.running_cost_labels.map((r) => r.key)));
  // 7 Dec 2026: with no split yet, the confirmed milestones are the default stages (their names; the PM sets each %)
  const [stages, setStages] = useState<Stage[]>(
    () => d.split?.billing_stages ?? (d.estimates?.milestones ?? []).map((m) => ({ name: m.name, percent: '', trigger: `When ${m.name} is complete (week ${m.end_week})` })),
  );
  const [overview, setOverview] = useState(() => overviewForm(d.overview));
  const [level, setLevel] = useState<PriceLevel>(() => d.split?.price_level ?? 'standard');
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
  const phone = useIsPhone();
  const [openRow, setOpenRow] = useState<number | null>(null);
  const [runOpen, setRunOpen] = useState(false);
  const [runAll, setRunAll] = useState(false);
  const [secOpen, setSecOpen] = useState<number[]>([1]);
  const station = viewed ?? d.current_station ?? d.stations[d.stations.length - 1]?.key ?? 'scope';
  const reads = useStationReads(ctx.workId, d, station);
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
    // 7 Dec 2026: the pressed button's loader is the only feedback while it saves; no waiting words are added under it
    const reason = command.disabledReason ?? send.lockedReason(command.id) ?? held;
    return { label, onClick: () => void send.run(command, body()), reason, busy: send.pending === command.id, busyLabel: 'Saving…', disabled: send.busy };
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
  const sourceText = d.sources.map((x) => x.label).join(' · ');
  const whyScope = d.scope?.drafted_by_agent || tolaScope ? `Tola drafted this from ${sourceText ? 'the sources below' : 'the bid and the requirements'}. Edit the text if it is not right.` : 'You wrote this row.';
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
  const changes = tolaScope ? GROUPS.flatMap((g) => scope[g.key].map((r, n) => ({ row: r, was: tolaScope[g.key][n] })).filter((c) => c.was && (c.was.title !== c.row.title || c.was.description !== c.row.description))) : [];
  const added = tolaScope ? GROUPS.reduce((sum, g) => sum + Math.max(0, scope[g.key].length - tolaScope[g.key].length), 0) + Math.max(0, out.length - outRows(tolaScope.out_of_scope).length) : 0;
  const removed = tolaScope ? GROUPS.reduce((sum, g) => sum + Math.max(0, tolaScope[g.key].length - scope[g.key].length), 0) + Math.max(0, outRows(tolaScope.out_of_scope).length - out.length) : 0;
  const changedRows = changes.length;
  const backToTolaScope = tolaScope && (
    <Button
      kind="link"
      onClick={() => {
        setScope(tolaScope);
        setOut(outRows(tolaScope.out_of_scope));
      }}
    >
      Back to all of Tola’s rows
    </Button>
  );
  const scopeStation = (
    <StationLayout
      id={stationFormId('scope')}
      label="Scope"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{phone ? <span><strong>Tola’s scope.</strong> Tap a row to change it.</span> : 'Tola’s scope · change anything'}</span>}
      badge={
        <span className="sl-bar">
          {phone && <ReferenceLink />}
          {!phone && changedRows > 0 && <Tag tone="person">{plural(changedRows, 'ROW')} CHANGED</Tag>}
          {GROUPS.every((g) => scope[g.key].length === 0) && tolaButton('scope', 'Ask Tola to propose the scope')}
          <IconButton icon="plus" label="Add a line" disabled={!scopeCommand} onClick={() => addTo(lastGroup)} />
        </span>
      }
      work={
        <fieldset className="sl-ro" disabled={!scopeCommand}>
          <div className="sl-colhead sl-colhead--desk">
            <span>Row · edit the text</span>
          </div>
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
              source={sourceText}
              why={whyScope}
              phone={phone}
            />
          ))}
          <LinesGroup title={OUT} one="out-of-scope line" rows={out} onChange={setOut} onAdd={() => addTo(OUT)} readOnly={!scopeCommand} autoFocusRow={fresh?.group === OUT ? fresh.row : null} source={sourceText} why={whyScope} phone={phone} />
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
              Records your name and the time when you confirm. Nothing to upload.
            </>
          }
          back={backToTolaScope}
          reference={<ReferenceRow keys={['bid', 'approvals']} />}
        >
          {d.sources.length > 0 && (
            <div>
              <p className="sl-label">Sources used</p>
              <p className="sl-source">
                {d.sources.map((x) => (
                  <span key={x.key} className="sl-source__chip">{x.label}</span>
                ))}
              </p>
            </div>
          )}
          {tolaScope && (
            <div>
              <p className="sl-label">Changed from Tola</p>
              <p className="sl-receipt__note">
                {changedRows === 0 && added === 0 && removed === 0 ? (
                  'Nothing changed.'
                ) : (
                  <>
                    <strong>{plural(changedRows, 'row')}.</strong>{' '}
                    {changes.slice(0, 2).map((c) => (
                      <span key={c.row.title}>
                        “{c.row.title}”; Tola had <s>“{c.was.title}”</s>.{' '}
                      </span>
                    ))}
                    {added === 0 && removed === 0 ? 'Nothing added or removed.' : `${added} added, ${removed} removed.`}
                  </>
                )}
              </p>
              <p className="sl-receipt__note">Estimates reads this list next. Out-of-scope rows are not costed.</p>
            </div>
          )}
        </Receipt>
      }
    />
  );

  // ---- Estimates
  const roleName = Object.fromEntries(d.roles.map((r) => [r.key, r.name]));
  // 7 Dec 2026: a role is costed once, so the picker for a new row offers only the rate-card roles that are not already rows
  const usedRoles = new Set(estimates.roles.map((r) => r.role_key).filter(Boolean));
  const roleOptions = d.roles.filter((r) => !usedRoles.has(r.key)).map((r) => ({ value: r.key, label: r.name }));
  const everyRoleUsed = d.roles.length > 0 && roleOptions.length === 0;
  const removeRole = (n: number) => {
    setEstimates((f) => ({ ...f, roles: f.roles.filter((_, i) => i !== n) }));
    setWhyOpen(null);
    setOpenRow(null);
  };
  const removeButton = (n: number, r: RoleRow) => (
    <Button kind="text" className="sl-est__remove" aria-label={`Remove ${roleName[r.role_key] ?? `role ${n + 1}`}`} onClick={() => removeRole(n)}>
      <Icon name="close" />
    </Button>
  );
  const setRole = (n: number, change: Partial<RoleRow>) => setEstimates((f) => ({ ...f, roles: f.roles.map((r, i) => (i === n ? { ...r, ...change } : r)) }));
  const unit = reads.rates?.rate_unit ?? 'month';
  const weeks = indicativeWeeks(estimates.roles, d.working_days, unit);
  const runningLabels = Object.fromEntries(d.running_cost_labels.map((c) => [c.key, c.label]));
  const daily: Record<string, number | null> = Object.fromEntries((reads.rates?.roles ?? []).map((r) => [r.key, reads.rates?.rates_visible ? dailyRate(r.project_monthly, reads.rates.working_days, reads.rates.rate_unit) : null]));
  const mine = totals(estimates.roles, daily, estimates.running_costs);
  const tolas = tolaEstimate ? totals(tolaEstimate, daily, estimates.running_costs) : null;
  const rateKnown = reads.rates?.rates_visible === true;
  const wasOf = (n: number) => {
    const was = tolaEstimate?.find((r) => r.role_key === estimates.roles[n].role_key);
    const now = estimates.roles[n];
    return was && (was.people !== now.people || was.days_each !== now.days_each) ? was : null;
  };
  // a role Tola proposed and the person removed is a change too
  const removedLines = tolaEstimate ? tolaEstimate.filter((t) => !estimates.roles.some((r) => r.role_key === t.role_key)).length : 0;
  const changedLines = estimates.roles.filter((_, n) => wasOf(n)).length + removedLines;
  const longest = Math.max(0, ...estimates.roles.map((r) => (Number.isFinite(parseFloat(r.days_each)) ? parseFloat(r.days_each) : 0)));
  const week = weekDays(d.working_days, unit);
  const assumedWeek = !d.working_days && week !== null;
  const estimatesCommand = find(IDS.estimates);
  const savedBy = tolas ? saving(mine.teamCost, tolas.teamCost) : null;
  const effectText = (n: number) => {
    const was = wasOf(n);
    const now = estimates.roles[n];
    if (!was) return null;
    const dayDiff = (thousandthsOf(now) ?? 0) / 1000 - (thousandthsOf(was) ?? 0) / 1000;
    const money = rateKnown ? rowCost(now, daily[now.role_key] ?? null) : null;
    const wasMoney = rateKnown ? rowCost(was, daily[was.role_key] ?? null) : null;
    const diff = money !== null && wasMoney !== null ? Math.round((money - wasMoney) * 100) / 100 : null;
    return `You changed it to ${now.people} × ${now.days_each}: ${dayDiff > 0 ? '+' : ''}${dayDiff} team days${diff !== null ? `, ${diff > 0 ? '+' : ''}${naira(diff)}` : ''}${weeks !== null ? `. About ${weeks} weeks in all; the longest role runs ${longest} days.` : '.'}`;
  };
  /** Why? for a role: Tola's reason for her numbers and the effect of the change, as one full-width row directly under the role (7 Dec 2026). */
  const whyPanel = (n: number, r: RoleRow) => {
    const was = wasOf(n);
    const asked = was ?? r;
    const effect = effectText(n);
    return (
      <div className="sl-why sl-why--agent" id={`why-role-${n}`}>
        {r.proposed_by === 'tola' && <AgentAvatar agent="tola" size={32} />}
        <div className="sl-why__text">
          <p>
            <strong>{`${r.proposed_by === 'tola' ? 'Tola' : 'You'} · why ${asked.people} × ${asked.days_each}?`}</strong> {r.reason || 'No reason was given for this row.'}
          </p>
          {effect && <p className="sl-why__effect">{effect}</p>}
        </div>
      </div>
    );
  };
  const backToTolaNumbers = tolaEstimate && (
    <Button kind="link" onClick={() => setEstimates((f) => ({ ...f, roles: tolaEstimate }))}>
      Back to all of Tola’s numbers
    </Button>
  );
  // the running costs: each cost a row of the strip (label, ₦, the amount); the ones at 0 fold away behind one line, as the board says "others are 0"
  const isZero = (v: string) => /^0+(\.0+)?$/.test(v.trim());
  const runningKeys = d.running_cost_labels.map((c) => c.key);
  const zeros = runningKeys.filter((k) => isZero(estimates.running_costs[k] ?? ''));
  const shownCosts = d.running_cost_labels.filter((c) => runAll || !zeros.includes(c.key));
  const estimatesStation = (
    <StationLayout
      id={stationFormId('estimates')}
      label="Estimates"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{phone ? <span><strong>Tola’s estimate.</strong> Tap a line to change it.</span> : 'Tola’s estimate · change anything'}</span>}
      badge={
        <span className="sl-bar">
          {phone && <ReferenceLink />}
          {!phone && changedLines > 0 && <Tag tone="person">{plural(changedLines, 'LINE')} CHANGED</Tag>}
          {estimates.roles.length === 0 && tolaButton('estimates', 'Ask Tola to propose the estimate')}
        </span>
      }
      work={
        <fieldset className="sl-ro" disabled={!estimatesCommand}>
          {/* 7 Dec 2026: when the costing rule can't be read the roles have no names, so the station's reason stands in their place */}
          {d.roles_problem ? <p className="wr-hint">{d.roles_problem}</p> : <>
          <div className="sl-est sl-est--head" aria-hidden="true">
            <span>Role</span>
            <span>People</span>
            <span />
            <span>Days each</span>
            <span />
            <span>Days</span>
            <span>Cost</span>
            <span />
            <span />
          </div>
          <ul className="sl-rows sl-rows--table" aria-label="Roles">
            {estimates.roles.map((r, n) => {
              const was = wasOf(n);
              const cost = rowCost(r, daily[r.role_key] ?? null);
              const rate = daily[r.role_key] ?? null;
              if (phone && r.role_key) {
                // a phone shows a line as one row: "Role 1 × 60 · ₦3,600,000"; the tapped row and a changed row open to the two steppers
                const open = was !== null || openRow === n;
                return (
                  <li key={n} className={was ? 'sl-row sl-row--changed sl-row--stack' : 'sl-row sl-row--stack'}>
                    <button type="button" className="sl-line" aria-expanded={open} onClick={() => setOpenRow(openRow === n ? null : n)}>
                      <strong>{roleName[r.role_key] ?? `Role ${n + 1}`}</strong>
                      <span className="sl-line__fig">{open ? `${totalDays(r) ?? '?'} d` : `${r.people} × ${r.days_each}`}{rateKnown ? ` · ${naira(cost)}` : ''}</span>
                    </button>
                    {open && (
                      <>
                        <div className="sl-pair">
                          <div>
                            <span className="sl-label">People</span>
                            <Stepper label="People" value={r.people} onChange={(v) => setRole(n, { people: v })} />
                          </div>
                          <div>
                            <span className="sl-label">Days each</span>
                            <Stepper label="Days each" value={r.days_each} step={5} from={0} decimal onChange={(v) => setRole(n, { days_each: v })} />
                          </div>
                        </div>
                        <div className="sl-open__foot">
                          {was && (
                            <span className="sl-was">
                              <span className="sl-tag">Changed</span> {`· was ${was.people} × ${was.days_each}`}
                            </span>
                          )}
                          <span className="sl-row__gap" />
                          <Button kind="text" aria-expanded={whyOpen === n} aria-controls={`why-role-${n}`} onClick={() => setWhyOpen(whyOpen === n ? null : n)}>
                            Why?
                          </Button>
                          {was && (
                            <Button kind="text" onClick={() => setRole(n, { people: was.people, days_each: was.days_each })}>
                              Undo
                            </Button>
                          )}
                          {estimatesCommand && removeButton(n, r)}
                        </div>
                        {whyOpen === n && whyPanel(n, r)}
                      </>
                    )}
                  </li>
                );
              }
              return (
                <Fragment key={n}>
                  <li className={was ? 'sl-row sl-row--changed' : 'sl-row'}>
                    <span className="sl-est">
                      {r.role_key ? (
                        <span className="sl-est__name">
                          <strong>{roleName[r.role_key] ?? `Role ${n + 1}`}</strong>
                          {was ? (
                            <span className="sl-was">
                              <span className="sl-tag">Changed</span> {`was ${was.people} × ${was.days_each}`}
                            </span>
                          ) : (
                            rate !== null && <span className="sl-est__rate">{`${naira(Math.round(rate))} a day`}</span>
                          )}
                        </span>
                      ) : (
                        <Select label={`Role ${n + 1}`} hideLabel options={roleOptions} value={undefined} placeholder="Choose a role" onChange={(v) => setRole(n, { role_key: v })} />
                      )}
                      <Stepper label="People" value={r.people} onChange={(v) => setRole(n, { people: v })} />
                      <span className="sl-est__x" aria-hidden="true">×</span>
                      <Stepper label="Days each" value={r.days_each} step={5} from={0} decimal onChange={(v) => setRole(n, { days_each: v })} />
                      <span className="sl-est__x" aria-hidden="true">=</span>
                      <span className="sl-est__days">{`${totalDays(r) ?? '?'} d`}</span>
                      <span className="sl-est__cost">{rateKnown ? naira(cost) : ''}</span>
                      <span>
                        <Button kind="text" aria-expanded={whyOpen === n} aria-controls={`why-role-${n}`} onClick={() => setWhyOpen(whyOpen === n ? null : n)}>
                          Why?
                        </Button>
                      </span>
                      <span>{estimatesCommand && removeButton(n, r)}</span>
                    </span>
                  </li>
                  {whyOpen === n && <li className="sl-whyrow">{whyPanel(n, r)}</li>}
                </Fragment>
              );
            })}
            <li className="sl-row sl-row--add">
              <Button kind="text" icon="plus" disabled={everyRoleUsed} aria-describedby={everyRoleUsed ? 'add-role-why' : undefined} onClick={() => setEstimates((f) => ({ ...f, roles: [...f.roles, NEW_ROLE] }))}>
                Add a role
              </Button>
              {everyRoleUsed && (
                <span id="add-role-why" className="wr-hint">
                  Every role on the costing rule is already here.
                </span>
              )}
            </li>
          </ul>
          </>}
          <div className="sl-strip" role="group" aria-label="Running costs">
            {phone ? (
              <button type="button" className="sl-line sl-line--quiet" aria-expanded={runOpen} onClick={() => setRunOpen(!runOpen)}>
                <span>Running costs</span>
                <span className="sl-line__fig">{naira(mine.running)}</span>
              </button>
            ) : (
              <div className="sl-strip__head">
                <span className="sl-label">{zeros.length > 0 && !runAll ? 'Running costs · others are 0' : 'Running costs · enter 0 if there is none'}</span>
                {tolaEstimate && <span className="sl-label">Tola’s amounts</span>}
              </div>
            )}
            <ul className="sl-costs" hidden={phone && !runOpen}>
              {shownCosts.map((c) => (
                <li key={c.key} className="sl-cost">
                  <span className="sl-cost__label">{c.label}</span>
                  <MoneyBox label={`${c.label} (₦, 0 if none)`} value={estimates.running_costs[c.key] ?? ''} onChange={(v) => setEstimates((f) => ({ ...f, running_costs: { ...f.running_costs, [c.key]: v } }))} />
                </li>
              ))}
            </ul>
            {zeros.length > 0 && (!phone || runOpen) && (
              <div className="sl-strip__foot">
                <Button kind="text" aria-expanded={runAll} onClick={() => setRunAll(!runAll)}>
                  {runAll ? 'Hide the costs at ₦0' : `Show the ${plural(zeros.length, 'cost')} at ₦0`}
                </Button>
              </div>
            )}
          </div>
          <MilestoneRows
            rows={estimates.milestones}
            readOnly={!estimatesCommand}
            onChange={(rows) => setEstimates((f) => ({ ...f, milestones: rows }))}
            ask={d.estimates ? tolaButton('milestones', 'Ask Tola to plan the milestones') : undefined}
          />
        </fieldset>
      }
      receipt={
        <Receipt
          title="Estimate · updates as you change"
          lines={[
            {
              key: 'days',
              label: 'Team days',
              value: (
                <span className="sl-receipt__value">
                  {tolas && tolas.days !== mine.days && <s>{daysText(tolas.days)}</s>}
                  {daysText(mine.days)}
                </span>
              ),
            },
            {
              key: 'cost',
              label: 'Team cost',
              value: (
                <span className="sl-receipt__value">
                  {savedBy !== null && savedBy !== 0 && <span className="sl-chip">{naira(savedBy)}</span>}
                  {rateKnown ? naira(mine.teamCost) : 'Unknown'}
                </span>
              ),
              sub: !rateKnown ? 'Rates are shown to people who can read the costing.' : tolas && tolas.teamCost !== mine.teamCost ? <>Tola had <s>{naira(tolas.teamCost)}</s></> : undefined,
            },
            { key: 'running', label: 'Running costs', value: naira(mine.running) },
            { key: 'sum', label: 'Team + running', value: rateKnown ? naira(mine.subtotal) : 'Unknown', strong: true, sub: 'Margin, contingency and the price are worked out at the next station, Costing.' },
          ]}
          action={primary(estimatesCommand, 'Confirm estimate', estimatesHeld(estimates, runningLabels), () => estimatesBody(estimates))}
          note={
            <>
              {d.estimates && <>{confirmedBy(d.estimates.confirmed_by, d.estimates.confirmed_at)}. </>}
              Records your name and the time when you confirm. Nothing to upload.
            </>
          }
          summary={{
            label: `Team + running · ${weeks !== null ? `≈ ${weeks} weeks` : 'length unknown'}`,
            value: rateKnown ? naira(mine.subtotal) : 'Unknown',
            side: (
              <>
                Days {tolas && tolas.days !== mine.days && <s>{daysText(tolas.days)}</s>} {daysText(mine.days)}
              </>
            ),
          }}
          back={backToTolaNumbers}
          reference={<ReferenceRow keys={['bid', 'rates', 'approvals']} />}
        >
          <div>
            <p className="sl-length">
              <span className="sl-label">Indicative length</span>
              <strong className="sl-receipt__value">{weeks !== null ? `≈ ${weeks} weeks` : 'Unknown'}</strong>
            </p>
            <div className="sl-bars" aria-hidden="true">
              {Array.from({ length: 12 }, (_, i) => (
                <i key={i} className={weeks !== null && i < weeks ? '' : 'off'} />
              ))}
            </div>
            <p className="sl-receipt__note">
              {weeks !== null ? `Longest role is ${longest} days; a week is ${week ?? '?'} working days${assumedWeek ? ' (assumed; PSL to confirm)' : ''}.` : 'Enter the days to see an indicative length.'}
            </p>
          </div>
        </Receipt>
      }
    />
  );

  // ---- Price and billing split
  const total = stagesTotal(stages);
  const setStage = (n: number, change: Partial<Stage>) => setStages((rows) => rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  const splitCommand = find(IDS.split);
  const figures = reads.figures?.figures_visible ? reads.figures.standard : null;
  const cost = amountOf(figures?.project_cost);
  // 7 Dec 2026 (STATION-f-price, "Price · choose one"): the three prices of the costing rule; the chosen one is what the split bills and the approvals see
  const bands = figures
    ? ([
        ['standard', 'Normal price target', figures.price_standard, figures.bands?.standard],
        ['baseline', 'Lowest the PM may offer alone', figures.price_baseline, figures.bands?.baseline],
        ['floor', 'Below this is not offered', figures.price_floor, figures.bands?.floor],
      ] as const)
    : [];
  const levelPrice = (key: PriceLevel) => amountOf(bands.find(([k]) => k === key)?.[2]);
  const levelBand = (key: PriceLevel) => bands.find(([k]) => k === key)?.[3] ?? null;
  const price = figures ? levelPrice(level) : amountOf(d.total);
  const savedLevel = d.split?.price_level ?? 'standard';
  // 7 Dec 2026: a billing stage picks one of the confirmed milestones (its name and weeks). The API keeps a stage as a name, a percentage and
  // when it is billed, with no link to a milestone, so picking one fills the name and "when it is billed" (exception in BUILD-STATE).
  const milestones = d.estimates?.milestones ?? [];
  const milestoneOf = (name: string) => milestones.find((m) => m.name === name.trim()) ?? null;
  const weeksText = (m: { start_week: number; end_week: number }) => (m.start_week === m.end_week ? `week ${m.start_week}` : `weeks ${m.start_week}–${m.end_week}`);
  const pickMilestone = (n: number, name: string) => {
    const m = milestoneOf(name);
    const auto = stages[n] && (stages[n].trigger === '' || milestones.some((x) => stages[n].trigger === `When ${x.name} is complete (week ${x.end_week})`));
    setStage(n, { name, ...(m && auto ? { trigger: `When ${m.name} is complete (week ${m.end_week})` } : {}) });
  };
  const partOf = (s: Stage) => (price !== null && /^\d{1,3}(\.\d{1,2})?$/.test(s.percent.trim()) ? Math.round(price * Number(s.percent)) / 100 : null);
  const splitStation =
    d.proposal_id === null ? (
      <StationLayout id={stationFormId('split')} label="Price and billing split" title="Price and billing split" work={body(d.proposal_reason ?? 'There is no proposal to split yet.')} receipt={<Receipt title="Price · updates as you change" note="The price is worked out at the Costing station once the estimate is confirmed." />} />
    ) : (
      <StationLayout
        id={stationFormId('split')}
        label="Billing split"
        title="Price and billing split · change the steps"
        badge={figures && <Tag tone="agent">PRICE FROM THE COSTING RULE</Tag>}
        work={
          <>
            {figures && (
              <>
                <div className="sl-colhead">
                  <span>{`Price · choose one · total cost ${naira(cost)}`}</span>
                  <span>Margin on total cost</span>
                </div>
                <fieldset className="sl-ro" disabled={!splitCommand}>
                  <legend className="cmp-sr">Price · choose one</legend>
                  <ul className="sl-prices">
                    {bands.map(([key, hint, value, band]) => {
                      const amount = amountOf(value);
                      const why = whyOpen === 200 + PRICE_ORDER.indexOf(key);
                      return (
                        <Fragment key={key}>
                          <li className={key === level ? 'sl-price sl-price--chosen' : 'sl-price'}>
                            {/* eslint-disable-next-line jsx-a11y/label-has-associated-control -- the radio is nested and named by the level text below, which the rule cannot read through an expression */}
                            <label className="sl-price__pick">
                              <input type="radio" name="price-level" value={key} checked={key === level} disabled={amount === null} onChange={() => setLevel(key)} />
                              <span className="sl-price__name">
                                <strong>{`${LEVEL_NAMES[key]}${band ? ` · +${Number(band)}%` : ''}`}</strong>
                                <span>{hint}</span>
                              </span>
                            </label>
                            <span className="sl-price__value">{naira(amount)}</span>
                            <span className="sl-price__margin">{amount !== null && cost !== null ? `margin ${naira(Math.round((amount - cost) * 100) / 100)}` : ''}</span>
                            <Button kind="text" aria-expanded={why} aria-label={`Why ${LEVEL_NAMES[key]}?`} onClick={() => setWhyOpen(why ? null : 200 + PRICE_ORDER.indexOf(key))}>
                              Why?
                            </Button>
                          </li>
                          {why && (
                            <li className="sl-whyrow">
                              <div className="sl-why">
                                <p>
                                  {`${LEVEL_NAMES[key]} is the total cost of ${naira(cost)} plus ${band ? `${Number(band)}%` : 'the costing rule’s margin'}, from PSL’s costing rule. ${hint}.`}
                                </p>
                              </div>
                            </li>
                          )}
                        </Fragment>
                      );
                    })}
                  </ul>
                </fieldset>
              </>
            )}
            <div className="sl-colhead">
              <span>Billing split · edit the steps · must total 100%</span>
              <span>{price !== null ? `of ${naira(price)}` : ''}</span>
            </div>
            {!splitCommand && d.split && body('Decisions have started, so the billing split is fixed. A revised proposal can carry a new one.')}
            <fieldset className="sl-ro" disabled={!splitCommand}>
              {stages.map((_, n) => (
                <datalist key={n} id={`split-milestones-${n}`}>
                  {milestones.filter((x) => !stages.some((o, i) => i !== n && o.name.trim() === x.name)).map((x) => (
                    <option key={x.name} value={x.name} label={`${x.name} · ${weeksText(x)}`} />
                  ))}
                </datalist>
              ))}
              <ul className="sl-rows sl-rows--table" aria-label="Billing stages">
                {stages.map((s, n) => {
                  const m = milestoneOf(s.name);
                  // a milestone is billed once: this stage's picker offers the milestones no other stage has taken
                  const twice = m !== null && stages.some((o, i) => i !== n && o.name.trim() === m.name);
                  return (
                    <Fragment key={n}>
                      <li className="sl-row sl-stage">
                        <span className="sl-stage__name">
                          <input className="psl-input" list={`split-milestones-${n}`} aria-label={`Billing stage ${n + 1}: a milestone`} placeholder="Pick a milestone" value={s.name} maxLength={160} onChange={(e) => pickMilestone(n, e.target.value)} />
                          <span className="sl-stage__weeks">{twice ? 'Already billed in another stage' : m ? `Milestone · ${weeksText(m)}` : s.trigger ? `Billed: ${s.trigger}` : 'Not a milestone'}</span>
                        </span>
                        <Stepper label={`Stage ${n + 1} percent`} value={s.percent} step={5} from={0} decimal onChange={(v) => setStage(n, { percent: v })} />
                        <span className="sl-est__x" aria-hidden="true">%</span>
                        <span className="sl-est__cost">{naira(partOf(s))}</span>
                        <Button kind="text" aria-expanded={whyOpen === 100 + n} onClick={() => setWhyOpen(whyOpen === 100 + n ? null : 100 + n)}>
                          Why?
                        </Button>
                      </li>
                      {whyOpen === 100 + n && (
                        <li className="sl-whyrow">
                          <div className="sl-why">
                            <p>{m ? `Billed against the milestone ${m.name} (${weeksText(m)}) from the confirmed estimate.` : 'A billing step that is not one of the confirmed milestones.'}</p>
                            <TextField label="When it is billed" value={s.trigger} maxLength={160} hint="Shown to the client in the SOW" onChange={(e) => setStage(n, { trigger: e.target.value })} />
                            <p>
                              <Button kind="link" onClick={() => setStages((rows) => rows.filter((_, i) => i !== n))}>{`Remove stage ${n + 1}`}</Button>
                            </p>
                          </div>
                        </li>
                      )}
                    </Fragment>
                  );
                })}
              </ul>
              <div className="sl-stagefoot">
                {splitCommand && (
                  <Button kind="link" onClick={() => setStages((rows) => [...rows, { name: '', percent: '', trigger: '' }])}>
                    + Add a billing step
                  </Button>
                )}
                <span className="sl-row__gap" />
                <strong>{total ? `Total ${total.text.replace('Adds up to ', '').replace(' (must be 100%)', '')}` : 'Total: enter each %'}</strong>
                {total?.exact && <span className="sl-chip sl-chip--ok">✓ Adds to 100%</span>}
                <span className="sl-est__cost">{naira(price)}</span>
              </div>
            </fieldset>
          </>
        }
        receipt={
          <Receipt
            title="Price · updates as you change"
            lines={[
              ...(figures?.breakdown?.resource_cost ? [{ key: 'team', label: 'Team cost', value: naira(amountOf(figures.breakdown.resource_cost)) }] : []),
              ...(figures?.breakdown?.operational_cost ? [{ key: 'run', label: 'Running costs', value: naira(amountOf(figures.breakdown.operational_cost)) }] : []),
              ...(figures?.breakdown?.contingency ? [{ key: 'cont', label: `Contingency${figures.breakdown.contingency_percent ? ` · ${figures.breakdown.contingency_percent}% of team cost` : ''}`, value: naira(amountOf(figures.breakdown.contingency)) }] : []),
              ...(figures?.project_cost ? [{ key: 'cost', label: 'Total cost', value: naira(amountOf(figures.project_cost)) }] : []),
              { key: 'price', label: `Chosen price · ${LEVEL_NAMES[level]}`, value: naira(price), strong: true },
              ...(price !== null && cost !== null ? [{ key: 'margin', label: `Margin${levelBand(level) ? ` · ${Number(levelBand(level))}% on cost` : ''}`, value: naira(Math.round((price - cost) * 100) / 100) }] : []),
              { key: 'split', label: 'Billing split', value: total?.exact ? <span className="sl-chip sl-chip--ok">✓ Adds to 100%</span> : <span className="sl-receipt__plain">{total ? total.text : 'Enter each %'}</span> },
            ]}
            summary={{ label: `Chosen price · ${LEVEL_NAMES[level]}`, value: naira(price), side: total ? (total.exact ? '✓ Adds to 100%' : total.text) : undefined }}
            action={splitCommand ? primary(splitCommand, splitCommand.label, splitHeld(stages, milestones.map((m) => m.name)), () => splitBody(stages, level)) : undefined}
            back={
              splitCommand && (level !== savedLevel || JSON.stringify(stages) !== JSON.stringify(d.split?.billing_stages ?? stages)) && (
                <Button
                  kind="link"
                  onClick={() => {
                    setLevel(savedLevel);
                    if (d.split) setStages(d.split.billing_stages);
                  }}
                >
                  Back to the saved price
                </Button>
              )
            }
            reference={<ReferenceRow keys={['rule', 'estimate', 'approvals']} />}
            note={
              <>
                {d.split && <>{confirmedBy(d.split.recorded_by, d.split.recorded_at)}. </>}
                Records your name and the time. The approvals follow: PM, PMO Lead, Finance, then CEO.
              </>
            }
            lead={figures && <Tag tone="waiting">INTERNAL · NEVER SHOWN TO THE CLIENT</Tag>}
          >
            {d.estimates && <p className="sl-receipt__note">{`Team days ${daysText(mine.days)}${d.estimates.indicative_weeks ? ` · ≈ ${d.estimates.indicative_weeks} weeks` : ''}. Price = total cost × (1 + margin).`}</p>}
          </Receipt>
        }
      />
    );

  // ---- SOW: the twelve sections of PSL's SOW layout as one list (STATION-f-sow). Cover, Overview and Objectives are the PM's to check and save;
  // the others are written from the records confirmed at the earlier stations and open read only.
  const overviewCommand = find(IDS.overview);
  const editable = d.proposal_id !== null && !!overviewCommand;
  const drafted = d.overview?.drafted_by_agent || overview.drafted_by_agent;
  const listOf = (rows: string[]) => (rows.length > 0 ? <ul className="sl-sec__list">{rows.map((r) => <li key={r}>{r}</li>)}</ul> : <p className="wr-hint">Nothing recorded yet.</p>);
  const fromRecords = 'Written in PSL’s layout from the records confirmed at the earlier stations.';
  const sections: { title: string; who: string; body: ReactNode }[] = [
    { title: 'Cover', who: drafted ? 'Tola drafted' : 'You write', body: editable ? <TextField label="One-line brief (cover)" value={overview.brief} maxLength={300} onChange={(e) => setOverview({ ...overview, brief: e.target.value })} /> : <p>{overview.brief || 'Not written yet.'}</p> },
    { title: 'Overview', who: drafted ? 'Tola drafted' : 'You write', body: editable ? <TextArea label="Project overview" limit={3000} value={overview.overview} onChange={(e) => setOverview({ ...overview, overview: e.target.value })} /> : <p>{overview.overview || 'Not written yet.'}</p> },
    { title: 'Objectives', who: drafted ? 'Tola drafted' : 'You write', body: editable ? <TitledList title="Project objectives" one="objective" rows={overview.objectives} onChange={(rows) => setOverview({ ...overview, objectives: rows })} /> : listOf(overview.objectives.map((o) => o.title)) },
    { title: 'Design deliverables', who: 'From the scope', body: listOf((d.scope?.design_deliverables ?? []).map((x) => x.title)) },
    { title: 'Development deliverables', who: 'From the scope', body: listOf((d.scope?.development_deliverables ?? []).map((x) => x.title)) },
    { title: 'Core modules', who: 'From the scope', body: listOf((d.scope?.modules ?? []).map((x) => x.title)) },
    { title: `Timeline${d.estimates?.indicative_weeks ? ` (${d.estimates.indicative_weeks} weeks)` : ''}`, who: 'From the estimate', body: listOf((d.estimates?.milestones ?? []).map((m) => `${m.name} · weeks ${m.start_week}–${m.end_week}`)) },
    { title: 'Pricing & billing', who: 'From the split', body: listOf((d.split?.billing_stages ?? []).map((x) => `${x.name} · ${x.percent}% · ${x.trigger}`)) },
    { title: 'Communication & governance', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
    { title: 'Out of scope', who: 'From the scope', body: listOf(d.scope?.out_of_scope ?? []) },
    { title: 'Client acknowledgement', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
    { title: 'Prepared by', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
  ];
  const overviewStation = (
    <StationLayout
      id={stationFormId('overview')}
      label="SOW overview"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{`Tola’s SOW draft · check it before PMO review`}</span>}
      badge={
        <span className="sl-bar">
          <Tag tone="person">{`${sections.length} SECTIONS · ${secOpen.length} OPEN`}</Tag>
          {editable && !overview.overview && tolaButton('overview', 'Ask Tola to draft the overview')}
        </span>
      }
      work={
        <>
          <div className="sl-colhead">
            <span>Sections in PSL’s SOW layout</span>
            <span>Open a section to check it</span>
          </div>
          {d.proposal_id === null && body(d.proposal_reason ?? 'The SOW overview is saved once the proposal is ready.')}
          <ol className="sl-secs" aria-label="Sections in PSL’s SOW layout">
            {sections.map((sec, n) => {
              const isOpen = secOpen.includes(n);
              return (
                <li key={sec.title} className={isOpen ? 'sl-sec sl-sec--open' : 'sl-sec'}>
                  <button type="button" className="sl-sec__head" aria-expanded={isOpen} onClick={() => setSecOpen(isOpen ? secOpen.filter((x) => x !== n) : [...secOpen, n])}>
                    <span className="sl-sec__num">{String(n + 1).padStart(2, '0')}</span>
                    <strong>{sec.title}</strong>
                    <span className="sl-row__gap" />
                    <span className="sl-sec__who">{sec.who}</span>
                    <Icon name="chev" />
                  </button>
                  {isOpen && <div className="sl-sec__body">{sec.body}</div>}
                </li>
              );
            })}
          </ol>
        </>
      }
      receipt={
        <Receipt
          title={d.overview ? 'SOW · PM checks · saved' : editable ? 'SOW · PM checks · your turn' : 'SOW · PM checks'}
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? 'Unknown' },
            { key: 'billing', label: 'Billing', value: d.split ? d.split.billing_stages.map((x) => x.percent).join(' / ') : 'Not proposed' },
            { key: 'len', label: 'Length', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          lead={
            <div className="sl-receipt__row">
              <span className="sl-label">What the client will see</span>
              {pdfLink}
            </div>
          }
          action={primary(overviewCommand, overviewCommand?.label ?? 'Save the SOW overview', overviewHeld(overview), () => overviewBody(overview))}
          reference={<ReferenceRow keys={['bid', 'rule', 'approvals']} />}
          note={
            <>
              {d.overview && <>{`Saved by ${d.overview.recorded_by} · ${formatDayTime(d.overview.recorded_at)}. `}</>}
              Records your name and the time. The SOW is then drafted in PSL’s layout for the PMO Lead’s review.
            </>
          }
        >
          <p className="sl-state sl-state--done">✓ Internal figures (cost, contingency, margin) never reach the client</p>
        </Receipt>
      }
    />
  );

  const other = (
    <StationsAfter station={station} d={d} reads={reads} find={find} primary={primary} send={send} pdfLink={pdfLink} daily={daily} confirmedBy={confirmedBy} caseId={ctx.caseId} />
  );
  const page = station === 'scope' ? scopeStation : station === 'estimates' ? estimatesStation : station === 'split' ? splitStation : station === 'sow' ? overviewStation : ['costing', 'bid', 'signs'].includes(station) ? other : null;

  // 7 Dec 2026: what a press or Tola's draft could not do is one line in the receipt, under its button; the page has no other cards
  const problemLine = draftProblem ?? (problem ? `${problem.text}${problem.detail ? ` ${problem.detail}` : ''}` : null);
  if (!page) return null;
  return (
    <div className="wr-actions">
      <ReceiptProblem.Provider value={problemLine}>{page}</ReceiptProblem.Provider>
    </div>
  );
}
