'use client';

// 10 Dec 2026: the L07 "Request a change" boards, one station at a time. 1 The change (what was logged: read only, it is logged before
// this work starts), 2 Impact (the four teams in one grid), 3 Decide, 4 Authorise, 5 Change notice, 6 Execution and evidence (with the
// go-live note), 7 Close with signatures. What each station may do is the read's answer (`assessors`, each row's `verdicts`,
// `can_authorize`, each document's `verdicts`, `can_close`); the page has no rule about who may act, and a past station reads the
// record and changes nothing. Unknown is never No and never zero. The board's re-pricing, "Tola's version" comparison, notice wording,
// per-step evidence found by Tola, signer details and dates are not in the server's read, so they are not drawn ("PSL to confirm" where
// the rule is missing).
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, formatDayTime, Select, Tag, TextArea, useIsPhone, type SelectOption } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowText, Stepper } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { Receipt, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { deliveryWords, documentOf, EXECUTION_KINDS, FOLLOW_TEXT } from './changeBodies';
import {
  asksProduction,
  assessHeld,
  assessInputs,
  authorizeHeld,
  authorizeOffered,
  changeSections,
  decideHeld,
  emptyOutputs,
  impactRows,
  isApproved,
  NOTE_LIMIT,
  OUTPUT_KEYS,
  recordedCount,
  registerRow,
  statusTag,
  TEAMS,
  TEXT,
  type AssessChoice,
  type Change,
  type Choice,
  type Decider,
  type Readback,
  type Team,
  type Verdict,
} from './changeModel';
import { useFollow } from './FollowActions';
import { followSections } from './followSections';

import './change-stations.css';
import '@/features/stations/stations.css';

export type StationKey = 'change' | 'impact' | 'decide' | 'authorize' | 'notice' | 'execution' | 'close';
const KEYS: readonly string[] = ['change', 'impact', 'decide', 'authorize', 'notice', 'execution', 'close'];
const STAGE_STATION: Record<string, StationKey> = { source: 'impact', impact: 'impact', authorization: 'decide', notice: 'notice', execution: 'execution', go_live: 'execution', signatures: 'close', complete: 'close' };
const NOT_SHOWN = 'Not shown yet';
const TEAM_WORDS: Record<Team, string> = { Engineering: 'Engineering', QA: 'QA', Infra: 'Infrastructure', Security: 'Security' };
const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve', return: 'Return', reject: 'Reject' };
const YES_NO = [{ value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }];
const flag = (v: boolean | null | undefined): string | null => (v === true ? 'yes' : v === false ? 'no' : null);

/** The station to show when the work page does not say (its tracking read is not in). */
export function stationOf(c: Change): StationKey {
  if (c.stage === 'authorization') return c.authorization_id !== null || (c.decisions.length > 0 && c.decisions.every(isApproved)) ? 'authorize' : 'decide';
  return STAGE_STATION[c.stage] ?? 'impact';
}

/** Who answered Yes to a question: their names, "No" when every team said No, else not known. */
function flagWords(rows: { team: Team; v: boolean | null | undefined }[]): string {
  const yes = rows.filter((r) => r.v === true).map((r) => TEAM_WORDS[r.team]);
  if (yes.length > 0) return yes.join(' and ');
  return rows.length === TEAMS.length && rows.every((r) => r.v === false) ? 'No' : 'Not known';
}
const yesNo = (words: string) => (words === 'No' || words === 'Not known' ? words : 'Yes');

export type Ctl = {
  rb: Readback;
  commands: CommandDescriptor[];
  blocked: (id: string) => string | null;
  busy: boolean;
  pending: string | null;
  run: (id: string, inputs: Record<string, unknown>) => Promise<boolean>;
  proofs: SelectOption[];
  /** The note and proof typed for a decider's row, and the one-press and confirmed-press senders. */
  draftOf: (role: string) => { note: string; evidence: string | undefined };
  setDraft: (role: string, patch: { note?: string; evidence?: string }) => void;
  sendDecision: (role: Decider['role'], verdict: Verdict) => void;
  askDecision: (role: Decider['role'], verdict: Verdict) => void;
  commercial: string | undefined;
  setCommercial: (v: string | undefined) => void;
  askAuthorize: () => void;
  /** The staff records block (decisions the system's staff record for roles that do not sign in). */
  staff: ReactNode;
};

export function ChangeStations({ ctl }: { ctl: Ctl }) {
  const { c } = { c: ctl.rb.change };
  const viewed = useViewedStation();
  const station: StationKey = viewed !== null && KEYS.includes(viewed) ? (viewed as StationKey) : stationOf(c);
  const phone = useIsPhone();
  const records = (
    <>
      {[...changeSections(ctl.rb), ...followSections(ctl.rb)].map((section) => (
        <SectionView key={section.key} section={section} level={3} />
      ))}
    </>
  );
  const reference = useReference([{ key: 'records', label: 'The change’s records', body: records }]);
  const props: StationProps = { ctl, phone, reference: reference.links };
  return (
    <div className="wr-actions">
      {station === 'change' && <ChangeStation {...props} />}
      {station === 'impact' && <ImpactStation {...props} />}
      {station === 'decide' && <DecideStation {...props} />}
      {station === 'authorize' && <AuthoriseStation {...props} />}
      {station === 'notice' && <NoticeStation {...props} />}
      {station === 'execution' && <ExecutionStation {...props} />}
      {station === 'close' && <CloseStation {...props} />}
      {reference.drawer}
    </div>
  );
}

type StationProps = { ctl: Ctl; phone: boolean; reference: ReactNode };

function Title({ phone, tola = true, children }: { phone: boolean; tola?: boolean; children: ReactNode }) {
  return (
    <span className="sl-work__who">
      {tola && <AgentAvatar agent="tola" size={32} />}
      {phone ? <span>{children}</span> : children}
    </span>
  );
}

/** The change's own words from the project's change list: the reference, module and description. */
const wordsOf = (rb: Readback) => {
  const row = registerRow(rb);
  return { reference: row?.reference ?? null, module: row?.module ?? null, description: row?.description ?? null };
};

/** The effort total across the four teams as served; "so far" when a team has none recorded. */
function totalDays(c: Change): { text: string; known: boolean } {
  const rows = impactRows(c);
  const nums = rows.map((r) => (r.effort === null || r.effort.trim() === '' ? null : Number(r.effort)));
  const known = nums.filter((n): n is number => n !== null && Number.isFinite(n));
  if (known.length === 0) return { text: TEXT.notRecorded, known: false };
  const sum = Math.round(known.reduce((a, b) => a + b, 0) * 100) / 100;
  return { text: `${sum} days${known.length < TEAMS.length ? ' so far' : ''}`, known: known.length === TEAMS.length };
}

const mark = (ok: boolean) => (
  <span className={ok ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">
    {ok ? '✓' : '!'}
  </span>
);
function Line({ ok, title, text, when }: { ok: boolean; title: string; text: ReactNode; when?: string }) {
  return (
    <div className="st-line">
      {mark(ok)}
      <span className="st-line__body">
        <strong>{title}</strong>
        <span>{text}</span>
      </span>
      {when && <span className="st-line__when">{when}</span>}
    </div>
  );
}

// --- station 1: the change ---------------------------------------------------------------------------------------------------

function ChangeStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const w = wordsOf(ctl.rb);
  const lines: ReceiptLine[] = [
    { key: 'module', label: 'Module', value: w.module ?? TEXT.notRecorded },
    { key: 'category', label: 'Category', value: `${c.category} change` },
    { key: 'ref', label: 'Reference', value: w.reference ?? TEXT.notRecorded },
  ];
  return (
    <StationLayout
      id="station-change"
      label="The change"
      title={<Title phone={phone}>{phone ? <><strong>The change as logged.</strong> Nothing to change here.</> : 'The change as logged · read only'}</Title>}
      badge={<Tag tone="done">LOGGED</Tag>}
      work={
        <>
          <ColHead title="The change" note="As logged" />
          <FieldRow label="Change" why="The reference and module the change was logged with." note={w.reference ? undefined : 'Not recorded'}>
            <RowText label="Change">{[w.reference, w.module].filter(Boolean).join(' · ') || TEXT.notRecorded}</RowText>
          </FieldRow>
          <FieldRow label="What changes" why="What the change should do, as it was logged." note={w.description ? undefined : 'Not recorded'}>
            <RowText label="What changes">{w.description ?? TEXT.notRecorded}</RowText>
          </FieldRow>
          <FieldRow label="Category" why="Standard changes follow a procedure PSL has already approved; Normal changes need the teams’ impact and a decision.">
            <ChoiceGroup label="Category" choices={[{ value: 'Standard', label: 'Standard' }, { value: 'Normal', label: 'Normal' }]} value={c.category} onChange={() => undefined} readOnly />
          </FieldRow>
          <FieldRow label="Logged by" why="Who logged the change and when.">
            <RowText label="Logged by">{c.logged_by}</RowText>
          </FieldRow>
          <p className="st-foot">The change was recorded when it was logged. Nothing needs to be confirmed or uploaded here.</p>
        </>
      }
      receipt={
        <Receipt title="Change · what is recorded" lines={lines} card={phone} summary={{ label: 'Module', value: w.module ?? TEXT.notRecorded }} note="Next, each team records what it thinks the change will take." reference={reference}>
          <p className="sl-receipt__note">{c.next_action}</p>
        </Receipt>
      }
    />
  );
}

// --- station 2: impact -------------------------------------------------------------------------------------------------------

const blank = (team: Team): AssessChoice => ({ team, note: '', effort: '', cost: undefined, timeline: undefined, clientFacing: undefined, production: undefined, scope: '', outputs: emptyOutputs(), evidence: undefined });
const OUTPUT_LABELS: Record<(typeof OUTPUT_KEYS)[number], string> = { discipline: 'Discipline note', timeline: 'Timeline note', cost_resource: 'Cost and resource note', risk: 'Risk note', dependency: 'Dependency note' };

function ImpactStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const rows = impactRows(c);
  const [drafts, setDrafts] = useState<Partial<Record<Team, AssessChoice>>>({});
  const draftOf = (team: Team) => drafts[team] ?? blank(team);
  const set = (team: Team, patch: Partial<AssessChoice>) => setDrafts((d) => ({ ...d, [team]: { ...draftOf(team), ...patch } }));
  const command = ctl.commands.find((x) => x.id === 'change.assess');
  const normal = c.category === 'Normal';
  const recorded = recordedCount(c);
  const view = rows.map((r) => {
    const mine = c.assessors.includes(r.team);
    const d = draftOf(r.team);
    const editing = mine && command !== undefined;
    return {
      r,
      editing,
      d,
      effort: editing ? d.effort : (r.effort ?? ''),
      cost: editing ? (d.cost === 'yes' ? true : d.cost === 'no' ? false : null) : (r.cost_impact ?? null),
      timeline: editing ? (d.timeline === 'yes' ? true : d.timeline === 'no' ? false : null) : (r.timeline_impact ?? null),
      client: editing ? (d.clientFacing === 'yes' ? true : d.clientFacing === 'no' ? false : null) : (r.client_facing ?? null),
    };
  });
  const sum = totalDays({ ...c, impact: view.map((v) => ({ ...v.r, effort: v.effort })) });
  const costWords = flagWords(view.map((v) => ({ team: v.r.team, v: v.cost })));
  const timeWords = flagWords(view.map((v) => ({ team: v.r.team, v: v.timeline })));
  const clientWords = flagWords(view.map((v) => ({ team: v.r.team, v: v.client })));
  const send = (team: Team) => {
    const own = assessHeld(c, draftOf(team));
    if (own !== null || !command) return;
    void ctl.run('change.assess', assessInputs(draftOf(team))).then((ok) => ok && setDrafts((d) => ({ ...d, [team]: undefined })));
  };
  const tag = statusTag(c);
  return (
    <StationLayout
      id="station-impact"
      label="Impact by team"
      title={<Title phone={phone}>{phone ? <><strong>Impact by team.</strong> Tap a value to change it.</> : 'Impact by team · change anything'}</Title>}
      badge={<Tag tone={recorded === TEAMS.length ? 'done' : 'waiting'}>{recorded === TEAMS.length ? 'ALL 4 TEAMS RECORDED' : `${recorded} OF 4 TEAMS RECORDED`}</Tag>}
      work={
        <>
          <div className="cs-grid cs-grid--head" aria-hidden="true">
            <span>Team</span>
            <span>Effort days</span>
            <span>Adds cost</span>
            <span>Moves timeline</span>
            <span>Client affected</span>
            <span>Recorded by the team</span>
          </div>
          {view.map(({ r, editing, d, effort, cost, timeline, client }) => {
            const own = assessHeld(c, d);
            const reason = command?.disabledReason ?? ctl.blocked('change.assess') ?? own;
            const recordedRow = r.assessment_id !== null;
            return (
              <div key={r.team} className="cs-team" role="group" aria-label={`${TEAM_WORDS[r.team]} assessment`}>
                <div className="cs-grid">
                  <strong className="cs-grid__team">{TEAM_WORDS[r.team]}</strong>
                  <span className="cs-cell" data-label="Effort days">
                    {editing ? <Stepper label={`${TEAM_WORDS[r.team]} days`} value={effort} onChange={(v) => set(r.team, { effort: v })} from={0} step={1} decimal /> : <RowText label={`${TEAM_WORDS[r.team]} days`}>{effort.trim() === '' ? NOT_SHOWN : effort}</RowText>}
                  </span>
                  <span className="cs-cell" data-label="Adds cost">
                    <ChoiceGroup label={`${TEAM_WORDS[r.team]} adds cost`} choices={YES_NO} value={flag(cost)} onChange={(v) => set(r.team, { cost: v as Choice })} readOnly={!editing} />
                  </span>
                  <span className="cs-cell" data-label="Moves timeline">
                    <ChoiceGroup label={`${TEAM_WORDS[r.team]} moves the timeline`} choices={YES_NO} value={flag(timeline)} onChange={(v) => set(r.team, { timeline: v as Choice })} readOnly={!editing} />
                  </span>
                  <span className="cs-cell" data-label="Client affected">
                    <ChoiceGroup label={`${TEAM_WORDS[r.team]} affects the client`} choices={YES_NO} value={flag(client)} onChange={(v) => set(r.team, { clientFacing: v as Choice })} readOnly={!editing} />
                  </span>
                  <span className="cs-cell cs-cell--who" data-label="Recorded by the team">
                    {recordedRow ? (
                      <>
                        <Tag tone="done">Recorded</Tag>
                        <small>{[r.recorded_by, r.recorded_at ? formatDayTime(r.recorded_at) : null].filter(Boolean).join(' · ')}</small>
                      </>
                    ) : (
                      <Tag tone="waiting">{editing ? 'Not recorded' : r.status}</Tag>
                    )}
                  </span>
                </div>
                {r.summary && <p className="cs-summary">{r.summary}</p>}
                {editing && (
                  <div className="st-add cs-record">
                    {asksProduction(r.team) && (
                      <FieldRow label="Affects production" bare>
                        <ChoiceGroup label={`${TEAM_WORDS[r.team]} affects production`} choices={YES_NO} value={flag(d.production === 'yes' ? true : d.production === 'no' ? false : null)} onChange={(v) => set(r.team, { production: v as Choice })} />
                      </FieldRow>
                    )}
                    <details className="cs-more">
                    <summary>Note, proof and detail for {TEAM_WORDS[r.team]}</summary>
                    <TextArea label={`${TEAM_WORDS[r.team]} assessment`} limit={NOTE_LIMIT} value={d.note} onChange={(e) => set(r.team, { note: e.target.value })} />
                    {ctl.proofs.length === 0 ? (
                      <p className="wr-line">{TEXT.noProof}</p>
                    ) : (
                      <Select label={`${TEAM_WORDS[r.team]} proof`} placeholder="Choose the proof" options={ctl.proofs} value={d.evidence} onChange={(evidence) => set(r.team, { evidence })} />
                    )}
                    {(normal || r.team === 'Engineering') && r.team === 'Engineering' && <TextArea label="Scope items, one per line" optional={!normal} limit={NOTE_LIMIT} value={d.scope} onChange={(e) => set(r.team, { scope: e.target.value })} />}
                    {normal && OUTPUT_KEYS.map((k) => <TextArea key={k} label={`${TEAM_WORDS[r.team]} ${OUTPUT_LABELS[k].toLowerCase()}`} limit={NOTE_LIMIT} value={d.outputs[k]} onChange={(e) => set(r.team, { outputs: { ...d.outputs, [k]: e.target.value } })} />)}
                    </details>
                    <Button kind="secondary" aria-label={`Record ${TEAM_WORDS[r.team]} assessment`} disabled={ctl.busy || reason !== null} reason={reason} busy={ctl.pending === 'change.assess'} busyLabel="Working…" onClick={() => send(r.team)}>
                      Confirm row
                    </Button>
                  </div>
                )}
              </div>
            );
          })}
          <p className="st-foot">
            {recorded === TEAMS.length ? 'Every team has recorded its impact. The change moves to Decide.' : `${recorded === 0 ? 'No team has' : `${recorded} of ${TEAMS.length} teams have`} recorded its impact yet. The change moves to Decide when all four have.`}
            {tag ? ` ${tag.label}.` : ''}
          </p>
        </>
      }
      receipt={
        <Receipt
          title="Impact · updates as you change"
          lines={[
            { key: 'effort', label: 'Total effort', value: sum.text },
            { key: 'cost', label: 'Adds cost', sub: costWords !== 'No' && costWords !== 'Not known' ? costWords : undefined, value: yesNo(costWords) },
            { key: 'timeline', label: 'Moves the go-live', sub: timeWords !== 'No' && timeWords !== 'Not known' ? timeWords : undefined, value: yesNo(timeWords) },
            { key: 'client', label: 'Client has to act', value: yesNo(clientWords) },
            { key: 'rows', label: 'Team rows recorded', value: `${recorded} of ${TEAMS.length}` },
          ]}
          card={phone}
          summary={{ label: 'Total effort', value: sum.text }}
          note="Each team’s row records the person and the time. When all four are in, the change goes to Decide by itself."
          reference={reference}
        >
          <p className="sl-receipt__note">{c.next_action}</p>
        </Receipt>
      }
    />
  );
}

// --- station 3: decide -------------------------------------------------------------------------------------------------------

function DecideStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const w = wordsOf(ctl.rb);
  const rows = impactRows(c);
  const decide = ctl.commands.find((x) => x.id === 'change.decide');
  const open = c.decisions.filter((d) => d.verdicts.length > 0 || ctl.draftOf(d.role).note.trim() !== '');
  const approved = c.decisions.filter(isApproved).length;
  const costWords = flagWords(rows.map((r) => ({ team: r.team, v: r.cost_impact })));
  const timeWords = flagWords(rows.map((r) => ({ team: r.team, v: r.timeline_impact })));
  const sum = totalDays(c);
  return (
    <StationLayout
      id="station-decide"
      label="What you are deciding"
      title={<Title phone={phone} tola={false}>{phone ? <><strong>What you are deciding.</strong></> : 'What you are deciding'}</Title>}
      badge={<Tag tone={open.length > 0 ? 'person' : approved === c.decisions.length && c.decisions.length > 0 ? 'done' : 'waiting'}>{open.length > 0 ? 'YOUR TURN' : c.decisions.length > 0 ? `${approved} OF ${c.decisions.length} APPROVED` : 'WAITING'}</Tag>}
      work={
        <>
          <ColHead title="What" note="As the teams recorded it" />
          <FieldRow label="The change" why="The change as it was logged.">
            <RowText label="The change">{[w.reference, w.module, w.description].filter(Boolean).join(' · ') || TEXT.notRecorded}</RowText>
          </FieldRow>
          {rows.map((r) => (
            <FieldRow key={r.team} label={TEAM_WORDS[r.team]} why={r.summary ?? 'What this team recorded for the change.'}>
              <RowText label={TEAM_WORDS[r.team]}>
                {r.assessment_id === null ? 'Not recorded' : `${r.effort && r.effort.trim() !== '' ? `${r.effort} d` : 'Days not recorded'} · cost ${r.cost_impact === null || r.cost_impact === undefined ? 'not known' : r.cost_impact ? 'added' : 'not added'} · timeline ${r.timeline_impact === null || r.timeline_impact === undefined ? 'not known' : r.timeline_impact ? 'moves' : 'holds'}`}
              </RowText>
            </FieldRow>
          ))}
          <FieldRow label="Price" why={c.repricing_note ?? 'PSL has not set how changes are re-priced.'} note="PSL to confirm">
            <RowText label="Price">{costWords === 'No' ? 'No team marked this as adding cost' : 'PSL to confirm'}</RowText>
          </FieldRow>
          <ColHead title="Who decides" note={c.decisions.length === 0 ? 'No decision is asked for' : `${approved} of ${c.decisions.length} approved`} />
          {c.decisions.map((d) => {
            const draft = ctl.draftOf(d.role);
            const row = (
              <FieldRow key={d.role} label={d.role} bare why={`${d.role}’s decision on this change.`}>
                <RowText label={`${d.role} decision`}>
                  <strong>{d.role}</strong> · <Tag tone={isApproved(d) ? 'done' : /^(rejected|not approved)/i.test(d.status) ? 'neutral' : 'waiting'}>{d.status}</Tag>
                </RowText>
              </FieldRow>
            );
            if (d.verdicts.length === 0 && draft.note.trim() === '') return row;
            return (
              <div key={d.role} role="group" aria-label={`${d.role} decision`}>
                {row}
                <div className="st-add">
                  {d.verdicts.length === 0 ? (
                    <>
                      <p className="wr-line">This decision is no longer open to you. Your note was not sent:</p>
                      <p className="wr-text">{draft.note}</p>
                    </>
                  ) : (
                    <>
                      {ctl.proofs.length === 0 ? (
                        <p className="wr-line">{TEXT.noProof}</p>
                      ) : (
                        <Select label={`${d.role} proof`} placeholder="Choose the proof" options={ctl.proofs} value={draft.evidence} onChange={(evidence) => ctl.setDraft(d.role, { evidence })} />
                      )}
                      <TextArea label={`${d.role} note`} limit={NOTE_LIMIT} value={draft.note} onChange={(e) => ctl.setDraft(d.role, { note: e.target.value })} />
                      <div className="cs-verdicts">
                        {d.verdicts.map((verdict) => {
                          const reason = decide?.disabledReason ?? ctl.blocked('change.decide') ?? decideHeld(c, { role: d.role, verdict, note: draft.note, evidence: draft.evidence });
                          return (
                            <Button
                              key={verdict}
                              kind={verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary'}
                              disabled={ctl.busy || reason !== null}
                              busy={ctl.pending === 'change.decide'}
                              busyLabel="Working…"
                              reason={reason}
                              aria-label={`${VERDICT_WORDS[verdict]} for ${d.role}`}
                              onClick={() => (verdict === 'approve' ? ctl.sendDecision(d.role, verdict) : ctl.askDecision(d.role, verdict))}
                            >
                              {VERDICT_WORDS[verdict]}
                            </Button>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
              </div>
            );
          })}
          {ctl.staff}
          <p className="st-foot">Approve moves the change to Authorise. Return or Reject goes back with your note. Each row below is one decision.</p>
        </>
      }
      receipt={
        <Receipt
          title="Decide · who decides"
          lines={c.decisions.map((d) => ({ key: d.role, label: d.role, value: d.status }))}
          card={phone}
          summary={{ label: 'Approved', value: `${approved} of ${c.decisions.length}` }}
          note="Records the person and the time with each decision. A return or rejection goes back with its note."
          reference={reference}
        >
          <p className="sl-receipt__note">
            Total effort {sum.text}. Cost: {yesNo(costWords) === 'Yes' ? costWords : costWords}. Timeline: {yesNo(timeWords) === 'Yes' ? timeWords : timeWords}.
          </p>
          <p className="sl-receipt__note">{c.next_action}</p>
        </Receipt>
      }
    />
  );
}

// --- station 4: authorise ----------------------------------------------------------------------------------------------------

function AuthoriseStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const w = wordsOf(ctl.rb);
  const rows = impactRows(c);
  const sum = totalDays(c);
  const costWords = flagWords(rows.map((r) => ({ team: r.team, v: r.cost_impact })));
  const command = ctl.commands.find((x) => x.id === 'change.authorize');
  const offered = authorizeOffered(c);
  const authorised = c.authorization_id !== null;
  const held = c.commercial_required && c.authorization_choices.length === 0 && !authorised;
  const choices: SelectOption[] = c.authorization_choices.map((id) => ({ value: String(id), label: `Commercial item #${id}` }));
  const reason = command?.disabledReason ?? ctl.blocked('change.authorize') ?? authorizeHeld(c, ctl.commercial);
  const action: PrimaryAction | undefined = offered && command ? { label: 'Authorise the change', onClick: ctl.askAuthorize, reason, busy: ctl.pending === 'change.authorize', busyLabel: 'Working…', disabled: ctl.busy } : undefined;
  const approved = c.decisions.filter(isApproved).length;
  return (
    <StationLayout
      id="station-authorize"
      label="Authorise the change"
      title={<Title phone={phone} tola={false}>{held ? 'Authorise the change · held for a price rule' : 'Authorise the change'}</Title>}
      badge={<Tag tone={authorised ? 'done' : held ? 'waiting' : offered ? 'person' : 'waiting'}>{authorised ? 'AUTHORISED' : held ? 'HELD · PRICE RULE NEEDED' : offered ? 'YOUR TURN' : 'WAITING'}</Tag>}
      work={
        <>
          <ColHead title="What is being authorised" note={c.decisions.length > 0 ? `${approved} of ${c.decisions.length} decisions approved` : undefined} />
          <Line ok title="The change" text={[w.reference, w.module, w.description].filter(Boolean).join(' · ') || TEXT.notRecorded} />
          <Line ok={sum.known} title="Effort" text={sum.text} />
          <ColHead title="The price" note={c.commercial_required ? 'Cost changes' : undefined} />
          {c.commercial_required || c.repricing_note ? (
            <>
              <FieldRow label="Extra fee" why={c.repricing_note ?? 'PSL has not set how changes are re-priced. Nothing is invented here.'} note="PSL to confirm">
                <RowText label="Extra fee">PSL to confirm</RowText>
              </FieldRow>
              {c.repricing_note && <p className="st-foot">{c.repricing_note}</p>}
            </>
          ) : (
            <p className="st-foot">{costWords === 'No' ? 'No team marked the change as adding cost.' : 'No cost change is recorded.'}</p>
          )}
          {offered && choices.length > 0 && (
            <div className="st-add">
              <Select label="Linked commercial item" optional placeholder="None" options={choices} value={ctl.commercial} onChange={ctl.setCommercial} />
            </div>
          )}
          {authorised && <p className="st-foot">The change is authorised. Authorisation record {c.authorization_id}.</p>}
        </>
      }
      receipt={
        <Receipt
          title="Authorise · what is recorded"
          lines={[
            { key: 'decisions', label: 'Decisions approved', value: `${approved} of ${c.decisions.length}` },
            { key: 'fee', label: 'Extra fee', value: c.commercial_required ? 'PSL to confirm' : 'None recorded' },
            { key: 'effort', label: 'Effort', value: sum.text },
          ]}
          card={phone}
          summary={{ label: 'Extra fee', value: c.commercial_required ? 'PSL to confirm' : 'None recorded' }}
          action={action}
          held={held}
          note={authorised ? 'Authorised. The change notice is next.' : offered ? 'Records you and the time. This commits the change.' : 'Waiting for the change’s authoriser.'}
          reference={reference}
        >
          {held && <p className="sl-receipt__note">A re-pricing rule in Setup unlocks this. Until then the change cannot be authorised as agreed.</p>}
        </Receipt>
      }
    />
  );
}

// --- station 5: the change notice ----------------------------------------------------------------------------------------------

function documentLines(c: Change, purpose: 'notice' | 'go_live'): { lines: ReceiptLine[]; doc: ReturnType<typeof documentOf> } {
  const doc = documentOf(c, purpose);
  return { doc, lines: [{ key: `delivery-${purpose}`, label: purpose === 'notice' ? 'Change notice' : 'Go-live note', value: doc ? deliveryWords(doc) : FOLLOW_TEXT.notDrafted }] };
}

/** The follow-through controls of a station: its rows, its buttons for the confirm bar and its confirmation dialogs. */
function useStationFollow(ctl: Ctl, only: 'notice' | 'execution' | 'close') {
  return useFollow({ change: ctl.rb.change, commands: ctl.commands, blocked: ctl.blocked, busy: ctl.busy, pending: ctl.pending, run: ctl.run, only });
}

function NoticeStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const w = wordsOf(ctl.rb);
  const { doc, lines } = documentLines(c, 'notice');
  const reviewing = doc !== null && doc.verdicts.length > 0;
  const follow = useStationFollow(ctl, 'notice');
  const names = [w.reference, w.module].filter(Boolean).join(' · ');
  const checks: ReceiptLine[] = [
    { key: 'names', label: 'Names the change and the module', value: names ? '✓' : '!', sub: names || TEXT.notRecorded },
    { key: 'authorised', label: 'Authorised', value: c.authorization_id !== null ? '✓' : '!', sub: c.authorization_id !== null ? `Authorisation record ${c.authorization_id}` : 'Not yet' },
    { key: 'price', label: 'Price line', value: c.commercial_required ? '!' : '✓', sub: c.commercial_required ? 'Amount follows PSL’s re-pricing rule: PSL to confirm' : 'No extra fee recorded' },
    { key: 'pdf', label: 'Download PDF', value: 'PSL to confirm' },
  ];
  return (
    <StationLayout
      id="station-notice"
      label="Change notice"
      title={<Title phone={phone}>{reviewing ? (phone ? <><strong>Tola’s change notice.</strong> Review it.</> : 'Tola’s change notice · review before sending') : 'Change notice'}</Title>}
      badge={<Tag tone={reviewing ? 'person' : doc && doc.receipt_ids.length > 0 ? 'done' : 'waiting'}>{reviewing ? 'YOUR TURN · REVIEW' : doc && doc.receipt_ids.length > 0 ? 'DELIVERED' : doc ? 'IN REVIEW' : 'TOLA IS DRAFTING'}</Tag>}
      work={
        <>
          <ColHead title="The notice" note={doc ? deliveryWords(doc) : FOLLOW_TEXT.notDrafted} />
          <FieldRow label="Wording" why="Tola drafts the notice from the change and the teams’ impact. Its words are reviewed from the document; they are not shown on this page yet.">
            <RowText label="Wording">
              <span className="st-note">PSL to confirm</span>
            </RowText>
          </FieldRow>
          <FieldRow label="Price and next step" why="The extra fee follows PSL’s re-pricing rule. PSL has not set it, so no amount is shown or sent.">
            <RowText label="Price and next step">{c.commercial_required ? <span className="st-note">PSL to confirm the amount</span> : 'No extra fee recorded'}</RowText>
          </FieldRow>
          {follow.work}
          <p className="st-foot">{doc ? 'Return goes back to Tola with your note.' : 'Tola drafts the notice once the change is authorised.'}</p>
          {follow.dialogs}
        </>
      }
      receipt={
        <Receipt title="Notice · review before sending" lines={[...lines, ...checks]} card={phone} action={follow.action} more={follow.more} summary={{ label: 'Notice', value: doc ? deliveryWords(doc) : FOLLOW_TEXT.notDrafted }} note="Records you, the time and the exact copy sent. Return goes back to Tola with your note." reference={reference}>
          <p className="sl-receipt__note">{doc && doc.receipt_ids.length > 0 ? `${doc.receipt_ids.length === 1 ? '1 receipt' : `${doc.receipt_ids.length} receipts`} recorded. The sent copy is kept with the project.` : 'The sent copy is kept with the project once it is delivered.'}</p>
        </Receipt>
      }
    />
  );
}

// --- station 6: execution and evidence ---------------------------------------------------------------------------------------

function ExecutionStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const note = documentLines(c, 'notice').lines[0];
  const golive = documentLines(c, 'go_live');
  const at = c.stage === 'execution';
  const follow = useStationFollow(ctl, 'execution');
  return (
    <StationLayout
      id="station-execution"
      label="Execution and go-live evidence"
      title={<Title phone={phone}>{phone ? <><strong>Execution and evidence.</strong></> : 'Execution and go-live evidence'}</Title>}
      badge={<Tag tone={at || (golive.doc?.verdicts.length ?? 0) > 0 ? 'person' : c.stage === 'signatures' || c.stage === 'complete' ? 'done' : 'waiting'}>{at ? 'YOUR TURN · RECORD EVIDENCE' : c.stage === 'go_live' ? 'GO-LIVE NOTE' : c.stage === 'signatures' || c.stage === 'complete' ? 'DONE' : 'NOT YET'}</Tag>}
      work={
        <>
          <ColHead title="Work done" note="Recorded one step at a time" />
          {EXECUTION_KINDS.map(([kind, label]) => (
            <FieldRow key={kind} label={label} why="Each step is recorded with its own proof. The record does not say which steps are already recorded, so none is shown as done.">
              <RowText label={label}>{c.stage === 'execution' ? NOT_SHOWN : c.stage === 'signatures' || c.stage === 'complete' || c.stage === 'go_live' ? 'Recorded before this step' : 'Not yet'}</RowText>
            </FieldRow>
          ))}
          <ColHead title="Go-live" note={golive.doc ? deliveryWords(golive.doc) : FOLLOW_TEXT.notDrafted} />
          <Line ok={golive.doc !== null && golive.doc.receipt_ids.length > 0} title="Go-live note" text={golive.doc ? deliveryWords(golive.doc) : FOLLOW_TEXT.notDrafted} />
          {follow.work}
          <p className="st-foot">Evidence recorded here is not yet accepted. Closing the change needs the signatures in the next station. What Tola finds in the project records for each step is PSL to confirm.</p>
          {follow.dialogs}
        </>
      }
      receipt={
        <Receipt title="Evidence · updates as you change" lines={[note, ...golive.lines, { key: 'proofs', label: 'Proofs on file', value: c.evidence.length }]} card={phone} action={follow.action} more={follow.more} summary={{ label: 'Go-live note', value: golive.doc ? deliveryWords(golive.doc) : FOLLOW_TEXT.notDrafted }} note="Records you and the time with each step. The proof is kept with the change." reference={reference}>
          <p className="sl-receipt__note">{c.next_action}</p>
        </Receipt>
      }
    />
  );
}

// --- station 7: close with signatures ----------------------------------------------------------------------------------------

function CloseStation({ ctl, phone, reference }: StationProps) {
  const c = ctl.rb.change;
  const w = wordsOf(ctl.rb);
  const sum = totalDays(c);
  const closed = c.closure_id !== null;
  const notice = documentOf(c, 'notice');
  const golive = documentOf(c, 'go_live');
  const follow = useStationFollow(ctl, 'close');
  return (
    <StationLayout
      id="station-close"
      label="Close with signatures"
      title={<Title phone={phone} tola={false}>{closed ? 'The change is closed' : 'Sign off the change'}</Title>}
      badge={<Tag tone={closed ? 'done' : c.can_close ? 'person' : 'waiting'}>{closed ? 'CLOSED' : c.can_close ? 'YOUR TURN' : 'NOT YET'}</Tag>}
      work={
        <>
          <ColHead title="What is being signed" note="Checked against the records" />
          <Line ok={notice !== null && notice.receipt_ids.length > 0} title="Change delivered as noticed" text={[w.reference, w.module].filter(Boolean).join(' · ') || TEXT.notRecorded} />
          <Line ok={golive !== null && golive.receipt_ids.length > 0} title="Go-live note" text={golive ? deliveryWords(golive) : FOLLOW_TEXT.notDrafted} />
          <Line ok={sum.known} title="Effort" text={sum.text} />
          <Line ok={!c.commercial_required} title="Price" text={c.commercial_required ? 'PSL to confirm: follows the re-pricing rule' : 'No extra fee recorded'} />
          {follow.work}
          <p className="st-foot">{closed ? 'Everything is done. The change is kept in the project history.' : 'The PM’s and the client’s signatures close the change. The client does not sign in: the signed copy is recorded as proof.'}</p>
          {follow.dialogs}
        </>
      }
      receipt={
        <Receipt
          title="Close · what is recorded"
          lines={[
            { key: 'notice', label: 'Notice', value: notice ? deliveryWords(notice) : FOLLOW_TEXT.notDrafted },
            { key: 'golive', label: 'Go-live note', value: golive ? deliveryWords(golive) : FOLLOW_TEXT.notDrafted },
            { key: 'closure', label: 'Closure', value: closed ? 'Closed' : 'Not yet' },
          ]}
          card={phone}
          action={follow.action}
          more={follow.more}
          summary={{ label: 'Closure', value: closed ? 'Closed' : 'Not yet' }}
          note="The change is kept in the project history and shown in the next weekly report."
          reference={reference}
        />
      }
    />
  );
}
