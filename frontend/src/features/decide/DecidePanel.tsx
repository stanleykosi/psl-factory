'use client';

// SCR-03 "Your decision": the evidence the person relies on, the note, and Approve, Return and Reject. Rendered only
// for a task the server says the person can decide. Nothing is pre-selected; the note rules are checked before any
// request; one write at a time.
import { useId, useRef, useState } from 'react';
import Link from 'next/link';

import type { LiveTaskRead } from '@/api/types';
import { Button, Callout, Panel, RadioGroup, TextArea, TextField } from '@/components';

import { NOTE_MAX, roleWords, shortHash, VERDICT_WORDS, type Verdict } from './liveFormat';
import type { ClaimState, SubmitState } from './useLiveDecision';

type Props = {
  read: LiveTaskRead;
  claim: ClaimState;
  submit: SubmitState;
  /** True while a decision's effect is unconfirmed: every control stays off. */
  locked: boolean;
  onDecide: (verdict: Verdict, evidenceId: number | null, note: string) => void;
  onSaveReference: (reference: string) => void;
  onRetryClaim: () => void;
};

export function DecidePanel({ read, claim, submit, locked, onDecide, onSaveReference, onRetryClaim }: Props) {
  const { task, review_evidence: evidence, invoice_packet: packet } = read;
  const [chosen, setChosen] = useState<string | undefined>(undefined);
  const [note, setNote] = useState('');
  const [reference, setReference] = useState('');
  const [noteError, setNoteError] = useState<string | null>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const ids = { reason: useId(), evidence: useId() };

  const busy = submit.status === 'busy';
  const ready = claim.status === 'ready';
  const savingReference = submit.status === 'saving-reference';
  const referenceUnknown = submit.status === 'reference-unknown';
  const hold = !ready || locked || savingReference || referenceUnknown;
  const picked = evidence.find((item) => String(item.id) === chosen);
  const noteOffered = packet?.can_review_by_note === true;
  const identityHold = noteOffered && packet.identity_state !== 'ready';
  const validReference = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/.test(reference.trim());
  const byNote = noteOffered && (evidence.length === 0 || chosen === 'review-note');
  const disabled = hold || (!picked && !byNote) || (byNote && !note.trim());
  const serverFields = submit.status === 'invalid' ? submit.fields : [];
  const fieldMessage = (match: (name: string) => boolean) => serverFields.find((f) => match(f.name))?.message;
  const evidenceError = fieldMessage((name) => name.includes('evidence'));
  const serverNoteError = fieldMessage((name) => name === 'note');

  function press(verdict: Verdict) {
    if (disabled || busy || (verdict === 'approve' && identityHold)) return;
    let problem: string | null = null;
    if (note.length > NOTE_MAX) problem = 'Keep the note to 2000 characters or fewer.';
    else if (verdict !== 'approve' && note.trim() === '') problem = 'Add a note to return or reject.';
    if (problem) {
      setNoteError(problem);
      noteRef.current?.focus();
      // on a phone the note sits behind the pinned action bar: once the message has drawn, bring the whole field, the
      // message included, above the bar
      const field = noteRef.current?.closest('.psl-field') ?? noteRef.current;
      requestAnimationFrame(() => field?.scrollIntoView?.({ block: 'nearest' }));
      return;
    }
    setNoteError(null);
    if (byNote || picked) onDecide(verdict, picked?.id ?? null, note);
  }

  // Why the buttons are off, in words beside them (never a disabled button with no reason).
  const why = claim.status === 'pending' ? 'Getting this decision ready…' : !ready || locked ? null
    : byNote ? (note.trim() ? null : 'Describe what you checked on this invoice to continue.')
    : evidence.length === 0 ? 'There is no evidence to cite yet, so this can’t be decided.'
    : !picked ? 'Choose the evidence you are relying on to turn on these buttons.' : null;
  const reasonFor = why ? ids.reason : undefined;
  // One write at a time: while one decision is recorded the pressed button shows busy and the others wait.
  const state = (verdict: Verdict) => ({
    busy: busy && submit.verdict === verdict,
    busyLabel: VERDICT_WORDS[verdict].busy,
    disabled: disabled || (verdict === 'approve' && identityHold) || (busy && submit.verdict !== verdict),
    'aria-describedby': reasonFor,
  });
  const offered = (verdict: Verdict) => task.verdicts.includes(verdict);

  return (
    <Panel kind="decide" head="Your decision" className="decide-panel">
      <p className="decide-plain decide-who">
        {noteOffered ? 'Check the customer, charges and register recipient. Your decision is saved with this invoice version.' : `Only a ${roleWords(task.role)} can decide.`}
      </p>
      {referenceUnknown ? (
        <Callout kind="warning">
          We couldn’t confirm whether the reference was saved. <Link href={`/work/${read.work_id}`}>Check the current invoice</Link> before trying again.
        </Callout>
      ) : identityHold && packet.identity_state === 'needs_reference' ? (
        <>
          <TextField
            label="Source billing reference"
            hint="Use the unique reference from the billing record. Saving opens a fresh review before approval."
            maxLength={100}
            value={reference}
            onChange={event => setReference(event.target.value)}
            disabled={hold || busy}
            error={reference && !validReference ? 'Start with a letter or number. Only letters, numbers, dots, underscores, colons and hyphens are allowed.' : undefined}
          />
          <Button kind="secondary" block disabled={hold || busy || !validReference} busy={savingReference} busyLabel="Saving…" onClick={() => onSaveReference(reference.trim())}>
            Save reference and review
          </Button>
        </>
      ) : identityHold ? (
        <Callout kind="warning">
          {packet.identity_state === 'setup_required'
            ? 'Finance needs to confirm the billing reference rules before approval.'
            : 'The billing reference needs checking before approval. Return the invoice if it needs a correction.'}
        </Callout>
      ) : null}
      {evidence.length > 0 && (
        <RadioGroup
          legend="Evidence you are relying on"
          className="decide-evidence"
          options={[...evidence.map((item) => ({
            value: String(item.id),
            label: `${item.source}, version ${item.version}`,
            detail: `checksum ${shortHash(item.sha256)}`,
          })), ...(noteOffered ? [{ value: 'review-note', label: 'Use my review note', detail: 'Record what you checked on this version.' }] : [])]}
          value={chosen}
          onChange={setChosen}
          disabled={busy || locked || savingReference || referenceUnknown}
          error={evidenceError}
        />
      )}
      <TextArea
        ref={noteRef}
        label={
          <>
            Note <span className="psl-opt">{byNote ? '(required for this review)' : '(needed to return or reject)'}</span>
          </>
        }
        value={note}
        limit={NOTE_MAX}
        error={noteError ?? serverNoteError ?? undefined}
        onChange={(e) => {
          setNote(e.target.value);
          setNoteError(null);
        }}
      />
      {claim.status === 'invalid' && <Callout kind="problem">{claim.message}</Callout>}
      {claim.status === 'failed' && (
        // announced: it answers the person's press (a warning Callout has no live role of its own)
        <div role="alert">
          <Callout kind="warning" className="decide-retry">
            We couldn&rsquo;t get this decision ready. Try again.{' '}
            <Button kind="secondary" size="sm" onClick={onRetryClaim}>
              Try again
            </Button>
          </Callout>
        </div>
      )}
      {submit.status === 'invalid' && <Callout kind="problem">{submit.message}</Callout>}
      <div className="psl-actionbar decide-actions">
        {why && (
          <p className="psl-hint decide-reason" id={ids.reason} role="status">
            {why}
          </p>
        )}
        {offered('approve') && (
          <Button size="lg" block className="decide-approve" {...state('approve')} onClick={() => press('approve')}>
            {packet ? `Approve v${packet.version}` : VERDICT_WORDS.approve.button}
          </Button>
        )}
        {(offered('return') || offered('reject')) && (
          <div className="psl-actionbar__pair">
            {offered('return') && (
              <Button kind="secondary" size="lg" {...state('return')} onClick={() => press('return')}>
                {VERDICT_WORDS.return.button}
              </Button>
            )}
            {offered('reject') && (
              <Button kind="reject" size="lg" {...state('reject')} onClick={() => press('reject')}>
                {VERDICT_WORDS.reject.button}
              </Button>
            )}
          </div>
        )}
        {offered('approve') && <p className="psl-doesnt decide-doesnt">{noteOffered ? 'Approval and sending are separate. Confirm sending after you approve.' : 'Approving earns APPROVED only.'}</p>}
      </div>
    </Panel>
  );
}
