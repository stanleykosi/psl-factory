'use client';

// F-121: the escalation page's own controls (the adapter's `Actions` slot): decide, send the message for review, review it, check the
// original delivery and recover a stuck job. Which control is drawn is only what the read lists (client_decisions, review_verdicts,
// can_request_communication_review, jobs[].operations); the page has no rule about who may act. The only success text is the sender's
// "Done. This item is now: …" from the re-read; a delivery is shown only from the receipts the sections draw. Sending, the press
// lock and error words are useWorkCommand's. A refused press keeps the typed note.
import { useState } from 'react';

import { Button, Callout, DateField, Select, TextArea, TextField, useToastWhen } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { ALL_IDS, canReview, checkable, IDS, isClientEscalation, noteHeld, NOTE_LIMIT, offeredVerdicts, reasonHeld, VERDICT_BUTTON, type ClientVerdict, type Readback } from './escalationModel';

const LOCKED = 'Check the page before trying again.';
const TARGET_NOTE = 'Escalating to the client means Tola writes a note for the client’s sponsor, and a PMO Lead checks it before it is sent.';
const HOW = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];
const today = () => new Date().toISOString().slice(0, 10);

export function EscalationActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [reviewNote, setReviewNote] = useState('');
  const [reason, setReason] = useState('');
  const [confirming, setConfirming] = useState<number | null>(null);
  const [to, setTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(today());
  const [answer, setAnswer] = useState('');
  const [answeredOn, setAnsweredOn] = useState(today());
  const [again, setAgain] = useState('');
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
  const recordSent = cmd(IDS.recordSent);
  const recordAnswer = cmd(IDS.recordAnswer);
  const writeAgain = cmd(IDS.writeAgain);
  const sending = readback.sending;
  const recording = sending?.mode === 'record';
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
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);

  return (
    <div className="wr-actions">
      {decide &&
        readback.client_decisions.map((entry) => {
          const verdicts = offeredVerdicts(entry.verdicts);
          if (verdicts.length === 0) return null;
          const note = notes[entry.role] ?? '';
          return (
            <section key={entry.role} className="wr-block" aria-label="Decide whether to escalate">
              <h3 className="wr-head">Decide whether to escalate</h3>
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
            {reviewVerdicts.map((v) => press(review, v === 'approve' ? recording ? 'Approve the note' : 'Approve and send' : 'Return with a note', noteHeld(v, reviewNote), () => void reviewWith(v), v === 'approve' ? 'primary' : 'secondary'))}
          </div>
        </section>
      )}
      {writeAgain && readback.rework?.can_write_again && !readback.rework.asked && (
        <section className="wr-block" aria-label="Ask Tola to write it again">
          <h3 className="wr-head">Returned for rework</h3>
          <p className="wr-line">{readback.rework.by} asked for changes: {readback.rework.note}</p>
          <TextArea label="What should change (Tola rewrites the note with this)" limit={2000} value={again} onChange={(ev) => setAgain(ev.target.value)} />
          <div className="wr-buttons">
            {press(writeAgain, 'Ask Tola to write it again', again.trim() === '' ? 'Say what should change' : null, () => void send.run(writeAgain, { reason: again.trim() }).then((r) => r === 'sent' && setAgain('')))}
          </div>
        </section>
      )}
      {recordSent && sending?.can_record_sent && (
        <section className="wr-block" aria-label="Record that the note was sent" id="station-send">
          <h3 className="wr-head">Record that the note was sent</h3>
          <p className="wr-line">Sending from the factory is not set up for this project. Send the approved note yourself, then record it here.</p>
          <TextField label="Who it was sent to" value={to} maxLength={160} onChange={(e) => setTo(e.target.value)} />
          <Select label="How" options={HOW} value={how} onChange={setHow} placeholder="Choose" />
          <TextField label="Where (address, link or place)" optional value={where} maxLength={300} onChange={(e) => setWhere(e.target.value)} />
          <DateField label="Date sent" value={sentOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date sent can’t be in the future' : undefined)} onChange={setSentOn} />
          <div className="wr-buttons">
            {press(recordSent, 'Record that it was sent', to.trim() === '' ? 'Say who it was sent to' : sentOn === '' ? 'Choose the date sent' : null, () => void send.run(recordSent, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn }))}
          </div>
        </section>
      )}
      {!sending?.can_record_sent && recording && !sending?.sent && sending?.record_reason && <p className="wr-line">{sending.record_reason}</p>}
      {recordAnswer && sending?.can_record_answer && (
        <section className="wr-block" aria-label="Record the client’s answer">
          <h3 className="wr-head">The client’s answer (optional)</h3>
          <TextArea label="What the client said" limit={2000} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <DateField label="Date of the answer" value={answeredOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date can’t be in the future' : undefined)} onChange={setAnsweredOn} />
          <div className="wr-buttons">
            {press(recordAnswer, 'Record the answer', answer.trim() === '' ? 'Write the answer' : null, () => void send.run(recordAnswer, { answer: answer.trim(), answered_on: answeredOn }).then((r) => r === 'sent' && setAnswer('')), 'secondary')}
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
      {failure && (
        <Callout kind="problem">
          {failure.text}
          {failure.detail && <> {failure.detail}</>}
        </Callout>
      )}
    </div>
  );
}
