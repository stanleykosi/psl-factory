'use client';

// F-115 and F-115B: the hypercare station pages (L15 boards, 10 Dec 2026): Observations (readings, prerequisite checks, open issues
// and Log an observation) and Evaluate (criteria evaluation, Tola's verdict, Set the criteria and review). Which station is on screen
// comes from the work page's station bar (useViewedStation), falling back to the live state. Sending, locking and error words stay
// useWorkCommand's, and a result is told from a re-read, never from the answer to the press.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, formatDayTime, Tag, useIsPhone, useToastWhen } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { CriteriaForm } from './CriteriaForm';
import { CriteriaReview } from './CriteriaReview';
import { CRITERIA_ID, OBSERVE_ID, REVIEW_ID } from './hypercareForms';
import { type Outcome } from './HypercarePress';
import { criteriaOf, hypercareState, issuesSection, nextSection, stabilitySections, STATE_WORDS, type Stability } from './hypercareModel';
import { ObservationForm } from './ObservationForm';
import { pendingItem, useCriteriaPolicy } from './useCriteriaPolicy';
import { useHypercareIssues } from './useHypercareIssues';

import '@/features/stations/stations.css';
import './hypercare.css';

type Station = 'observations' | 'evaluate';
const PSL_TO_CONFIRM = 'PSL to confirm';

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

function stationOf(s: Stability): Station {
  if (s.qualified !== null || s.verified) return 'evaluate';
  if (s.can_draft_criteria && s.observation_owners.length === 0) return 'evaluate';
  return 'observations';
}

export function HypercareActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Stability>) {
  const { state: issuesState, retry } = useHypercareIssues(ctx.caseId, readback.assessment_id);
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = viewed === 'observations' || viewed === 'evaluate' ? viewed : stationOf(readback);
  const next = nextSection(readback);
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const policy = useCriteriaPolicy(ctx.caseId, readback.can_draft_criteria);
  const [last, setLast] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome>({});
  const [drafted, setDrafted] = useState<'found' | 'missing' | null>(null);
  const [refOpen, setRefOpen] = useState(false);
  useToastWhen(outcome.done);

  const start = (id: string) => () => {
    setLast(id);
    setOutcome({});
  };
  const sendError = send.notice?.kind === 'error' && !outcome.settled ? send.notice : null;
  const problem = (id: string) => {
    if (last !== id) return null;
    const text = outcome.problem ?? sendError?.text;
    return text ? (
      <Callout kind="problem">
        {text}
        {!outcome.problem && sendError?.detail && <> {sendError.detail}</>}
      </Callout>
    ) : null;
  };
  const observe = commands.find((c) => c.id === OBSERVE_ID);
  const criteriaCmd = commands.find((c) => c.id === CRITERIA_ID);

  const afterDraft = async () => {
    const before = new Set(policy.state.status === 'ready' ? policy.state.items.map((i) => i.id) : []);
    const got = await policy.refresh();
    const found = got ? pendingItem(got.items) : null;
    setDrafted(found && !before.has(found.id) ? 'found' : 'missing');
  };

  const hcState = hypercareState(readback);
  const criteria = criteriaOf(readback);
  const allSections = stabilitySections(readback);
  const byKey = new Map(allSections.map((s) => [s.key, s]));
  const visibleKeys =
    station === 'observations'
      ? new Set(['checks', 'readings', ...(hcState === 'setup' ? ['state', 'result'] : [])])
      : new Set(['state', 'result', 'criteria', 'readings']);
  const refSections = allSections.filter((s) => !visibleKeys.has(s.key));
  // Local supporting-records drawer avoids colliding with ObservationForm's "Reference" text input label
  const refLinks =
    refSections.length === 0 ? null : (
      <p className="sl-reference">
        <span className="sl-receipt__head">Supporting records</span>
        <Button kind="link" onClick={() => setRefOpen(true)}>
          Hypercare records
        </Button>
      </p>
    );
  const refDrawer =
    refSections.length === 0 ? null : (
      <aside className="sl-drawer" hidden={!refOpen} aria-label="Hypercare supporting records">
        <div className="sl-drawer__head">
          <h2 className="sl-work__title">Supporting records</h2>
          <Button kind="secondary" onClick={() => setRefOpen(false)}>
            Close
          </Button>
        </div>
        <section className="sl-drawer__section" aria-label="Hypercare records">
          <h3 className="sl-group__head">Hypercare records</h3>
          {refSections.map((section) => (
            <SectionView key={section.key} section={section} level={3} />
          ))}
        </section>
      </aside>
    );

  const expectedOwners = new Set([...readback.observations.map((o) => o.owner as string), ...(criteria?.confirmation_owners ?? [])]).size;
  const recordedOwners = new Set(readback.observations.map((o) => o.owner as string)).size;
  const readyChecks = readback.checks.filter((c) => c.status === 'ready').length;
  const metCount = readback.criterion_results.filter((r) => r.status === 'met').length;
  const totalResults = readback.criterion_results.length;
  const windowValue = readback.due_at
    ? formatDayTime(readback.due_at)
    : criteria
      ? `${criteria.minimum_hours} ${criteria.minimum_hours === 1 ? 'hour' : 'hours'}`
      : PSL_TO_CONFIRM;

  const obsLines: ReceiptLine[] = [
    { key: 'state', label: 'Status', value: STATE_WORDS[hcState] },
    { key: 'readings', label: 'Readings entered', value: expectedOwners > 0 ? `${recordedOwners} of ${expectedOwners}` : 'None yet' },
    { key: 'checks', label: 'Checks ready', value: `${readyChecks} of ${readback.checks.length}` },
    { key: 'window', label: 'Window', value: windowValue },
    { key: 'next', label: 'Next station', value: hcState === 'qualified' ? 'Done' : 'Evaluate' },
  ];

  const evalLines: ReceiptLine[] = [
    { key: 'met', label: 'Criteria met', value: totalResults > 0 ? `${metCount} of ${totalResults}` : criteria ? 'Not evaluated yet' : PSL_TO_CONFIRM },
    { key: 'verdict', label: 'Status', value: STATE_WORDS[hcState] },
    { key: 'window', label: 'Window', value: windowValue },
    ...(hcState === 'qualified' ? [] : [{ key: 'after', label: 'Follow-up', value: hcState === 'not_met' ? 'Resolve findings' : 'Evaluate' }]),
  ];

  const openIssuesBlock = (
    <>
      {issuesState.status === 'ready' && <SectionView section={issuesSection(issuesState.open, criteria)} level={2} />}
      {issuesState.status === 'failed' && (
        <Callout kind="warning">
          Open issues couldn’t be loaded.{' '}
          <Button kind="secondary" size="sm" onClick={retry}>
            Try again
          </Button>
        </Callout>
      )}
    </>
  );

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {station === 'observations' && (
          <StationLayout
            id="station-observations"
            label="Hypercare observations"
            title={who(phone ? <span><strong>Tola’s readings.</strong> Record observations</span> : 'Tola’s readings · record observations')}
            badge={
              hcState === 'qualified' ? (
                <Tag tone="done">QUALIFIED</Tag>
              ) : hcState === 'setup' ? (
                <Tag tone="person">SETUP NEEDED</Tag>
              ) : (
                <Tag tone="agent">{STATE_WORDS[hcState].toUpperCase()}</Tag>
              )
            }
            work={
              <>
                {hcState === 'setup' && byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {hcState === 'setup' && byKey.get('result') && <SectionView section={byKey.get('result')!} level={2} />}
                {byKey.get('checks') && <SectionView section={byKey.get('checks')!} level={2} />}
                {byKey.get('readings') && <SectionView section={byKey.get('readings')!} level={2} />}
                {observe && (
                  <>
                    {problem(OBSERVE_ID)}
                    <ObservationForm readback={readback} workId={ctx.workId} send={send} command={observe} onStart={start(OBSERVE_ID)} onOutcome={setOutcome} />
                  </>
                )}
                {openIssuesBlock}
                {next && <SectionView section={next} level={2} />}
                {viewed === null && criteriaCmd && (
                  <>
                    {problem(CRITERIA_ID)}
                    <CriteriaForm readback={readback} send={send} command={criteriaCmd} onStart={start(CRITERIA_ID)} onDrafted={() => void afterDraft()} />
                  </>
                )}
                {viewed === null && readback.can_draft_criteria && (
                  <>
                    {problem(REVIEW_ID)}
                    <CriteriaReview caseId={ctx.caseId} workId={ctx.workId} policy={policy.state} refresh={policy.refresh} drafted={drafted} send={send} onStart={start(REVIEW_ID)} onOutcome={setOutcome} />
                  </>
                )}
                <p className="st-foot">Engineering and Infrastructure record their readings here. Tola compares them with the hypercare criteria on the Evaluate station.</p>
              </>
            }
            receipt={
              <Receipt
                title="Hypercare · updates as you change"
                lines={obsLines}
                card={phone}
                note="Tola compares these readings with the hypercare criteria on the next station. Missing criteria values stay PSL to confirm."
                reference={refLinks}
              />
            }
          />
        )}

        {station === 'evaluate' && (
          <StationLayout
            id="station-evaluate"
            label="Hypercare evaluation"
            title={who(phone ? <span><strong>Tola’s verdict.</strong> {STATE_WORDS[hcState]}</span> : 'Tola’s verdict · evaluation')}
            badge={
              hcState === 'qualified' ? (
                <Tag tone="done">QUALIFIED</Tag>
              ) : hcState === 'not_met' ? (
                <Tag tone="person">NOT MET</Tag>
              ) : (
                <Tag tone="agent">{STATE_WORDS[hcState].toUpperCase()}</Tag>
              )
            }
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {byKey.get('result') && <SectionView section={byKey.get('result')!} level={2} />}
                {byKey.get('criteria') && <SectionView section={byKey.get('criteria')!} level={2} />}
                {criteria === null && (
                  <>
                    <ColHead title="Hypercare targets" note={PSL_TO_CONFIRM} />
                    <FieldRow label="Targets" why="PSL sets hypercare criteria before Tola can evaluate stability.">
                      <RowText label="Targets">{PSL_TO_CONFIRM}</RowText>
                    </FieldRow>
                  </>
                )}
                {byKey.get('readings') && <SectionView section={byKey.get('readings')!} level={2} />}
                {openIssuesBlock}
                {next && <SectionView section={next} level={2} />}
                {criteriaCmd && (
                  <>
                    {problem(CRITERIA_ID)}
                    <CriteriaForm readback={readback} send={send} command={criteriaCmd} onStart={start(CRITERIA_ID)} onDrafted={() => void afterDraft()} />
                  </>
                )}
                {readback.can_draft_criteria && (
                  <>
                    {problem(REVIEW_ID)}
                    <CriteriaReview caseId={ctx.caseId} workId={ctx.workId} policy={policy.state} refresh={policy.refresh} drafted={drafted} send={send} onStart={start(REVIEW_ID)} onOutcome={setOutcome} />
                  </>
                )}
                <p className="st-foot">Every criterion is evaluated against the recorded readings. Unknown values never count as met.</p>
              </>
            }
            receipt={
              <Receipt
                title="Verdict · updates as you change"
                lines={evalLines}
                card={phone}
                note="Failed or unknown criteria stay visible until resolved."
                reference={refLinks}
              />
            }
          />
        )}

        {refDrawer}
      </div>
    </ReceiptProblem.Provider>
  );
}
