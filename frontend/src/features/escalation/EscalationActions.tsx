'use client';

// F-121: the escalation page's own controls (the adapter's `Actions` slot): decide, send the message for review, review it, check the
// original delivery and recover a stuck job. Which control is drawn is only what the read lists (client_decisions, review_verdicts,
// can_request_communication_review, jobs[].operations); the page has no rule about who may act. The only success text is the sender's
// "Done. This item is now: …" from the re-read; a delivery is shown only from the receipts the sections draw. Sending, the press
// lock and error words are useWorkCommand's. A refused press keeps the typed note.
import { useState } from 'react';

import { Button, Callout, TextArea } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { ALL_IDS, canReview, checkable, IDS, isClientEscalation, noteHeld, NOTE_LIMIT, offeredVerdicts, reasonHeld, VERDICT_BUTTON, type ClientVerdict, type Readback } from './escalationModel';

const LOCKED = 'Check the page before trying again.';
const TARGET_NOTE = 'Escalating means a formal message to the client’s sponsor, reviewed before it is sent.';

export function EscalationActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [reviewNote, setReviewNote] = useState('');
  const [reason, setReason] = useState('');
  const [confirming, setConfirming] = useState<number | null>(null);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const locked = ALL_IDS.some((id) => id !== IDS.check && send.lockedReason(id) !== null);
  // why a control may not be pressed: the descriptor's own reason, a lock on this write, then the form's
  const why = (c: CommandDescriptor, held: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? (locked && c.id !== IDS.check ? LOCKED : null) ?? held;
  const press = (c: CommandDescriptor, label: string, held: string | null, onPress: () => void, kind: 'primary' | 'secondary' = 'primary') => {
    const reasonText = why(c, held);
    return (
      <Button key={label} kind={kind} disabled={send.busy || reasonText !== null} busy={send.pending === c.id} busyLabel="Working…" reason={reasonText} onClick={onPress}>
        {label}
      </Button>
    );
  };

  const decide = cmd(IDS.decide);
  const requestReview = cmd(IDS.requestReview);
  const check = cmd(IDS.check);
  const recover = cmd(IDS.recover);
  const review = cmd(IDS.review);
  const reviewVerdicts = (['approve', 'return'] as const).filter((v) => readback.review_verdicts.includes(v));

  const decideWith = async (role: string, verdict: ClientVerdict) => {
    if (!decide || noteHeld(verdict, notes[role] ?? '') !== null) return;
    if ((await send.run(decide, { role, verdict, note: (notes[role] ?? '').trim() })) === 'sent') setNotes((n) => ({ ...n, [role]: '' }));
  };
  const reviewWith = async (verdict: 'approve' | 'return') => {
    if (!review || noteHeld(verdict, reviewNote) !== null) return;
    if ((await send.run(review, { verdict, note: reviewNote.trim() })) === 'sent') setReviewNote('');
  };
  const recoverWith = async (jobId: number, operation: string) => {
    if (!recover || reasonHeld(reason) !== null) return;
    setConfirming(null);
    if ((await send.run(recover, { job_id: jobId, operation, reason: reason.trim() })) === 'sent') setReason('');
  };

  const failure = send.notice?.kind === 'error' ? send.notice : null;
  const done = send.notice?.kind === 'success' ? send.notice : null;

  return (
    <div className="wr-actions">
      {decide &&
        readback.client_decisions.map((entry) => {
          const verdicts = offeredVerdicts(entry.verdicts);
          if (verdicts.length === 0) return null;
          const note = notes[entry.role] ?? '';
          return (
            <section key={entry.role} className="wr-block" aria-label={`Decide · ${entry.role}`}>
              <h3 className="wr-head">Decide · {entry.role}</h3>
              {isClientEscalation(readback) && <p className="wr-line">{TARGET_NOTE}</p>}
              <TextArea label="Note (needed to return or refuse)" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNotes((n) => ({ ...n, [entry.role]: ev.target.value }))} />
              <div className="wr-buttons">{verdicts.map((v) => press(decide, VERDICT_BUTTON[v], noteHeld(v, note), () => void decideWith(entry.role, v), v === 'approve' ? 'primary' : 'secondary'))}</div>
            </section>
          );
        })}
      {requestReview && readback.communication && readback.can_request_communication_review && (
        <div className="wr-buttons">{press(requestReview, 'Send for review', null, () => void send.run(requestReview))}</div>
      )}
      {review && readback.communication && canReview(readback) && (
        <section className="wr-block" aria-label="Review the message">
          <h3 className="wr-head">Your review</h3>
          <TextArea label="Note (needed to return or refuse)" limit={NOTE_LIMIT} value={reviewNote} onChange={(ev) => setReviewNote(ev.target.value)} />
          <div className="wr-buttons">
            {reviewVerdicts.map((v) => press(review, v === 'approve' ? 'Approve and send' : 'Return with a note', noteHeld(v, reviewNote), () => void reviewWith(v), v === 'approve' ? 'primary' : 'secondary'))}
          </div>
        </section>
      )}
      {(readback.jobs.length > 0 || (check && checkable(ctx.state))) && (
        <section className="wr-block" aria-label="Delivery jobs">
          <h3 className="wr-head">Delivery</h3>
          {check && checkable(ctx.state) && <div className="wr-buttons">{press(check, 'Check original delivery', null, () => void send.run(check), 'secondary')}</div>}
          {readback.jobs.length > 0 && recover && <TextArea label="Reason (needed to retry or cancel)" limit={NOTE_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />}
          {readback.jobs.map((job) => (
            <div key={job.id} className="wr-block">
              <p className="wr-line">
                Job {job.id} · {job.state}
              </p>
              {recover && confirming === job.id && (
                <div className="wr-buttons">
                  <p className="wr-line">Cancel this job?</p>
                  {press(recover, 'Yes, cancel', reasonHeld(reason), () => void recoverWith(job.id, 'cancel'))}
                  <Button kind="secondary" onClick={() => setConfirming(null)}>
                    No
                  </Button>
                </div>
              )}
              {recover && confirming !== job.id && (
                <div className="wr-buttons">
                  {job.operations.includes('retry') && press(recover, 'Retry', reasonHeld(reason), () => void recoverWith(job.id, 'retry'), 'secondary')}
                  {job.operations.includes('cancel') && press(recover, 'Cancel', reasonHeld(reason), () => setConfirming(job.id), 'secondary')}
                </div>
              )}
            </div>
          ))}
        </section>
      )}
      {done && <Callout kind="success">{done.text}</Callout>}
      {failure && (
        <Callout kind="problem">
          {failure.text}
          {failure.detail && <> {failure.detail}</>}
        </Callout>
      )}
    </div>
  );
}
