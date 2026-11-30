'use client';

// F-115B: the review step for a drafted criteria set. The one button drawn is the transition the policy read offers this viewer
// (validate, or make active); a viewer with none sees "Waiting for a reviewer". Making them active asks first. The result is told from
// a re-read of the policy list and the stability read, never from the 200.
import { useState } from 'react';

import { Dialog } from '@/components';

import { readStability } from './ObservationForm';
import { reviewCommand } from './hypercareForms';
import { HypercarePress, type Outcome, type Send } from './HypercarePress';
import { nextStep, pendingItem, type PolicyRead, type PolicyState } from './useCriteriaPolicy';

export const REVIEW_TEXT = {
  saved: 'Draft saved. It takes effect only after review.',
  waitingDraft: 'A draft of the criteria is waiting for review.',
  noStep: 'Draft saved. We couldn’t load the review step. Reload to continue.',
  waiting: 'Waiting for a reviewer',
  notConfirmed: 'Sent. We couldn’t confirm the new state yet. Check the page before trying again.',
} as const;

export function CriteriaReview({ caseId, workId, policy, refresh, drafted, send, onStart, onOutcome }: {
  caseId: string;
  workId: number;
  policy: PolicyState;
  refresh: () => Promise<PolicyRead | null>;
  /** null: no draft was just saved; 'found': the read shows it; 'missing': it was saved but the read does not show it. */
  drafted: 'found' | 'missing' | null;
  send: Send;
  onStart: () => void;
  onOutcome: (o: Outcome) => void;
}) {
  const [asking, setAsking] = useState(false);
  if (drafted === 'missing' || (drafted !== null && policy.status === 'failed')) return <p className="wr-line">{REVIEW_TEXT.noStep}</p>;
  if (policy.status !== 'ready') return null;
  const item = pendingItem(policy.items);
  if (!item) return null;
  const step = nextStep(item);

  const run = async () => {
    setAsking(false);
    if (step === null) return;
    onStart();
    const command = reviewCommand(caseId, item.id, policy.caseRevision, step === 'active' ? 'Make these the hypercare criteria' : 'Mark as validated');
    const outcome = await send.run(command, { state_id: item.state_id, transition: step });
    if (outcome === 'refused' || outcome === 'skipped') return;
    const [read, fresh] = await Promise.all([refresh(), readStability(workId)]);
    const now = read?.items.find((i) => i.id === item.id);
    const confirmed = step === 'validated' ? now?.state === 'validated' : !!fresh && fresh.criteria !== null && fresh.configuration_id === item.id;
    if (confirmed) onOutcome({ done: step === 'validated' ? 'Validated. Waiting for activation.' : 'Criteria are now active.', settled: true });
    else if (outcome === 'sent') onOutcome({ problem: REVIEW_TEXT.notConfirmed });
  };

  return (
    <section className="wr-block" aria-label="Review the draft">
      <h3 className="wr-head">Review the draft</h3>
      <p className="wr-line">{drafted === 'found' ? REVIEW_TEXT.saved : REVIEW_TEXT.waitingDraft}</p>
      {step === null ? (
        <p className="wr-line">{REVIEW_TEXT.waiting}</p>
      ) : (
        <div className="wr-buttons">
          <HypercarePress
            send={send}
            command={reviewCommand(caseId, item.id, policy.caseRevision, step === 'active' ? 'Make these the hypercare criteria' : 'Mark as validated')}
            label={step === 'active' ? 'Make these the hypercare criteria' : 'Mark as validated'}
            held={null}
            onPress={() => (step === 'active' ? setAsking(true) : void run())}
          />
        </div>
      )}
      {asking && (
        <Dialog title="Make these the hypercare criteria?" actionLabel="Make active" cancelLabel="Go back" onAction={() => void run()} onCancel={() => setAsking(false)}>
          They decide whether this project qualifies.
        </Dialog>
      )}
    </section>
  );
}
