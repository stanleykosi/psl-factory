'use client';

// F-115: what the stability panel draws after its own sections: the open issues (their own read, with their own Try again) and the next
// step. F-115B adds the panel's three write controls after them: Log an observation, Set the criteria and the review of a drafted set.
// Each is drawn only when the stability read (or the policy read) says this person may use it; the page checks no role. Sending, locking
// and error words are useWorkCommand's, and a result is told from a re-read, never from the answer to the press. Pause and continue
// are the work item's own controls (F-87), listed by the item's `actions`.
import { useState } from 'react';

import { Button, Callout, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { CriteriaForm } from './CriteriaForm';
import { CriteriaReview } from './CriteriaReview';
import { CRITERIA_ID, OBSERVE_ID, REVIEW_ID } from './hypercareForms';
import { type Outcome } from './HypercarePress';
import { criteriaOf, issuesSection, nextSection, type Stability } from './hypercareModel';
import { ObservationForm } from './ObservationForm';
import { pendingItem, useCriteriaPolicy } from './useCriteriaPolicy';
import { useHypercareIssues } from './useHypercareIssues';

export function HypercareActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Stability>) {
  const { state, retry } = useHypercareIssues(ctx.caseId, readback.assessment_id);
  const next = nextSection(readback);
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const policy = useCriteriaPolicy(ctx.caseId, readback.can_draft_criteria);
  const [last, setLast] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome>({});
  const [drafted, setDrafted] = useState<'found' | 'missing' | null>(null);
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
  const criteria = commands.find((c) => c.id === CRITERIA_ID);

  const afterDraft = async () => {
    const before = new Set(policy.state.status === 'ready' ? policy.state.items.map((i) => i.id) : []);
    const got = await policy.refresh();
    const found = got ? pendingItem(got.items) : null;
    setDrafted(found && !before.has(found.id) ? 'found' : 'missing');
  };

  return (
    <>
      {state.status === 'ready' && <SectionView section={issuesSection(state.open, criteriaOf(readback))} level={2} />}
      {state.status === 'failed' && (
        <Callout kind="warning">
          Open issues couldn’t be loaded.{' '}
          <Button kind="secondary" size="sm" onClick={retry}>
            Try again
          </Button>
        </Callout>
      )}
      {next && <SectionView section={next} level={2} />}
      {(observe || criteria || readback.can_draft_criteria) && (
        <div className="wr-actions">
          {observe && (
            <>
              {problem(OBSERVE_ID)}
              <ObservationForm readback={readback} workId={ctx.workId} send={send} command={observe} onStart={start(OBSERVE_ID)} onOutcome={setOutcome} />
            </>
          )}
          {criteria && (
            <>
              {problem(CRITERIA_ID)}
              <CriteriaForm readback={readback} send={send} command={criteria} onStart={start(CRITERIA_ID)} onDrafted={() => void afterDraft()} />
            </>
          )}
          {problem(REVIEW_ID)}
          <CriteriaReview caseId={ctx.caseId} workId={ctx.workId} policy={policy.state} refresh={policy.refresh} drafted={drafted} send={send} onStart={start(REVIEW_ID)} onOutcome={setOutcome} />
        </div>
      )}
    </>
  );
}
