'use client';

// F-109: the decision panel (SCR-37). Shows what the API supplies for one opened correction and records Approve, Return or Reject.
// One request per press, a second press while one runs does nothing, and "Decision recorded" is said only from the re-read.
import { useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, Panel, RadioGroup, Select, Skeleton, useToastWhen } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { decideCommand, decideInputs } from './correctionCommands';
import { sendCommand } from './correctionsApi';
import {
  answerLost, DECISION_WORDS, decideBlock, fieldWord, matchingCorrection, NO_ACCESS, proofLabel, REFRESH_FAILED, UNCERTAIN_DECIDE, VERDICTS, writeMessage,
  type PendingRow,
} from './model';
import type { HrList, Verdict } from './types';
import { useDisclosure } from './useCorrections';

type Notice = { kind: 'problem' | 'warning'; text: string };

export function DecisionPanel({ caseId, row, list, reload, onAccessLost, onBack }: {
  caseId: string;
  row: PendingRow;
  list: HrList;
  /** Re-reads the list and handoffs; resolves true when it landed. */
  reload: () => Promise<boolean>;
  onAccessLost: (error: ApiError) => void;
  onBack: () => void;
}) {
  const disclosure = useDisclosure(caseId, row.contractId);
  const [verdict, setVerdict] = useState<Verdict | undefined>(undefined);
  const [proof, setProof] = useState<string | undefined>(undefined);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const busy = useRef(false);
  // the command of an attempt whose answer was lost: pressing again sends the same key
  const lost = useRef<CommandDescriptor | null>(null);
  useToastWhen(done);

  const waiting = list.pending_corrections.some((p) => p.id === row.id);
  const proofs = list.proofs.decide_correction;
  const block = decideBlock(list);
  const noAction = !list.actions.includes('decide_correction');
  const body = disclosure.state.status === 'ready' ? disclosure.state.body : null;
  const mine = matchingCorrection(body, row.id);
  const decidedWord = mine?.decision ? DECISION_WORDS[mine.decision] : undefined;

  // a changed choice is a new attempt: the key of a lost one is not reused
  const chooseVerdict = (v: string) => {
    lost.current = null;
    setVerdict(v as Verdict);
  };
  const chooseProof = (v: string) => {
    lost.current = null;
    setProof(v);
  };

  async function press() {
    const proofId = Number(proof);
    if (busy.current || block !== null || !verdict || !proof || !proofs.some((p) => p.id === proofId)) return;
    busy.current = true;
    setSending(true);
    setNotice(null);
    setDone(null);
    const command = lost.current ?? decideCommand(caseId, list);
    try {
      await sendCommand(command, decideInputs({ requestId: row.id, verdict, proofId, correction: mine }));
      lost.current = null;
      const [listOk, fresh] = await Promise.all([reload(), disclosure.reload()]);
      const decision = fresh ? matchingCorrection(fresh, row.id)?.decision : undefined;
      if (!listOk || !fresh) setNotice({ kind: 'warning', text: REFRESH_FAILED });
      else if (decision) setDone(`Decision recorded: ${DECISION_WORDS[decision] ?? decision}`);
      else setNotice({ kind: 'warning', text: 'Recorded. This page doesn’t show the result yet. Check it before deciding again.' });
    } catch (caught) {
      const error = caught instanceof ApiError ? caught : new ApiError(0, 'network', 'network', UNCERTAIN_DECIDE);
      // a lost answer keeps its key; any other answer ends the attempt
      lost.current = answerLost(error) ? command : null;
      if (error.kind === 'unauthenticated') onAccessLost(error);
      else {
        setNotice({ kind: error.kind === 'stale' ? 'warning' : 'problem', text: writeMessage(error, UNCERTAIN_DECIDE) });
        // the chosen verdict stays; what is true now is read again
        if (error.kind === 'stale') void Promise.all([reload(), disclosure.reload()]);
      }
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  const locked = noAction || sending || !waiting;
  return (
    <Panel head={`Correction #${row.id}`} headingLevel={2} className="pcorr-panel">
      <Button kind="text" className="pcorr-back" onClick={onBack}>
        ← Back to the list
      </Button>
      {disclosure.state.status === 'loading' && <Skeleton widths={[80, 60, 70]} />}
      {disclosure.state.status === 'error' && (
        <p role="alert">{disclosure.state.error.kind === 'forbidden' || disclosure.state.error.kind === 'not_found' ? NO_ACCESS : 'We couldn’t load this correction. Close it and open it again.'}</p>
      )}
      {body && (
        <dl className="pcorr-facts">
          <div>
            <dt>Entity</dt>
            <dd>{body.entity}</dd>
          </div>
          <div>
            <dt>Period</dt>
            <dd>{body.period}</dd>
          </div>
          <div>
            <dt>Shared with Finance</dt>
            <dd>{body.fields.map(fieldWord).join(', ')}</dd>
          </div>
        </dl>
      )}
      {body && body.questions.filter((q) => q.snapshot_id === row.snapshotId).length > 0 && (
        <section aria-label="Open questions">
          <h3 className="pcorr-sub">Open questions</h3>
          <ul className="pcorr-list">
            {body.questions
              .filter((q) => q.snapshot_id === row.snapshotId)
              .map((q) => (
                <li key={q.task_id}>
                  {q.question} <span className="pcorr-muted">({q.status.replace(/_/g, ' ')})</span>
                </li>
              ))}
          </ul>
        </section>
      )}
      {body && body.snapshots.filter((s) => s.id === row.snapshotId && s.findings.length > 0).length > 0 && (
        <section aria-label="Findings">
          <h3 className="pcorr-sub">Findings</h3>
          <ul className="pcorr-list">
            {body.snapshots
              .filter((s) => s.id === row.snapshotId)
              .flatMap((s) => s.findings)
              .map((f, i) => (
                <li key={i}>{f}</li>
              ))}
          </ul>
        </section>
      )}
      {!waiting && body && <p className="pcorr-result">{decidedWord ? `Decision: ${decidedWord}` : 'This correction is no longer waiting for you.'}</p>}
      {waiting && (
        <>
          <RadioGroup legend="Your decision" value={verdict} onChange={chooseVerdict} disabled={locked} options={VERDICTS.map((v) => ({ value: v.value, label: v.label }))} />
          {proofs.length > 0 && (
            <Select
              label="Proof"
              placeholder="Choose the proof"
              value={proof}
              onChange={chooseProof}
              disabled={locked}
              options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))}
            />
          )}
          <Button kind="primary" size="lg" disabled={block !== null || !verdict || !proof || sending} busy={sending} busyLabel="Working…" reason={block ?? (!verdict || !proof ? 'Choose a decision and a proof first.' : null)} onClick={() => void press()}>
            Record decision
          </Button>
        </>
      )}
      {notice && (
        <Callout kind={notice.kind === 'problem' ? 'problem' : 'warning'}>{notice.text}</Callout>
      )}
    </Panel>
  );
}

