'use client';

// F-114 and F-114B (confirm the milestone, correct or withdraw a reply): the go-live page's own controls (the adapter's `Actions` slot): record the signatures, prepare v2 after a request for changes
// and the decline panel. Which of them is drawn is the reads' answer; the page has no rule about who may sign. Sending, locking and error
// words are useWorkCommand's. The result is told from the re-read (the sections), never from the 200, so no success text is drawn here.
import { useState } from 'react';

import { Callout, DateField, Select, TextArea, TextField, useToastWhen } from '@/components';
import { StaffRecordsBlock } from '@/features/staff-records/StaffRecordsBlock';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { DeclinePanel, SuccessorForm } from './DeclinePanel';
import { canRecordSent, declineReplies, NOTE_LIMIT, reviewVerdictsOf, showConfirm, showSignoff, showSuccessor, type Readback } from './goLiveModel';
import { MilestoneConfirmActions } from './MilestoneConfirmActions';
import { Press, type Send } from './Press';
import { ReplyCorrectionActions } from './ReplyCorrectionActions';
import { SignoffForm } from './SignoffForm';

const HOW_OPTIONS = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];

function ReviewGoLiveForm({ verdicts, send, command }: { verdicts: ('approve' | 'return' | 'reject')[]; send: Send; command: CommandDescriptor }) {
  const [note, setNote] = useState('');
  const decide = async (verdict: 'approve' | 'return' | 'reject') => {
    const finalNote = note.trim() || (verdict === 'approve' ? 'Approved' : '');
    if (verdict !== 'approve' && finalNote === '') return;
    if ((await send.run(command, { verdict, note: finalNote })) === 'sent') setNote('');
  };
  return (
    <section className="wr-block" aria-label="Review go-live document">
      <h3 className="wr-head">Review go-live document</h3>
      <TextArea label="Note (needed to return or refuse)" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      <div className="wr-buttons">
        {verdicts.map((v) => (
          <Press
            key={v}
            send={send}
            command={command}
            label={v === 'approve' ? 'Approve document' : v === 'return' ? 'Return with a note' : 'Refuse'}
            kind={v === 'approve' ? 'primary' : 'secondary'}
            held={v !== 'approve' && note.trim() === '' ? 'Add a note first.' : null}
            onPress={() => void decide(v)}
          />
        ))}
      </div>
    </section>
  );
}

function RecordSentForm({ send, command }: { send: Send; command: CommandDescriptor }) {
  const [sentTo, setSentTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(() => new Date().toISOString().slice(0, 10));
  const held = sentTo.trim() === '' ? 'Add who the document was sent to.' : sentOn === '' ? 'Add the date sent.' : null;
  const press = async () => {
    if (held !== null) return;
    const operationKey = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `00000000-0000-4000-8000-${String(Date.now()).slice(-12).padStart(12, '0')}`;
    if ((await send.run(command, { sent_to: sentTo.trim(), how, where: where.trim(), sent_on: sentOn, operation_key: operationKey })) === 'sent') {
      setSentTo('');
      setWhere('');
    }
  };
  return (
    <section className="wr-block" aria-label="Record go-live document sent">
      <h3 className="wr-head">Record that the go-live document was sent</h3>
      <TextField label="Sent to" maxLength={160} value={sentTo} onChange={(ev) => setSentTo(ev.target.value)} />
      <Select label="How it was sent" placeholder="Choose how it was sent" options={HOW_OPTIONS} value={how} onChange={setHow} />
      <TextField label="Where it was sent" optional maxLength={300} value={where} onChange={(ev) => setWhere(ev.target.value)} />
      <DateField label="Date sent" value={sentOn} onChange={setSentOn} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Record sent to client" kind="primary" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}

export function GoLiveActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const { signoff, replies, decline } = readback;
  const notice = send.notice;
  useToastWhen(notice?.kind === 'success' ? notice.text : null);
  const reviewCmd = commands.find((c) => c.id === 'go-live.review');
  const sentCmd = commands.find((c) => c.id === 'go-live.record_sent');
  const reviewVerdicts = reviewVerdictsOf(signoff);
  return (
    <div className="wr-actions">
      <StaffRecordsBlock staff={readback.staff} />
      {reviewCmd && reviewVerdicts.length > 0 && <ReviewGoLiveForm verdicts={reviewVerdicts} send={send} command={reviewCmd} />}
      {sentCmd && canRecordSent(signoff) && <RecordSentForm send={send} command={sentCmd} />}
      {signoff && showSignoff(readback) && <SignoffForm s={signoff} caseId={ctx.caseId} send={send} commands={commands} />}
      {showSuccessor(replies) && <SuccessorForm send={send} command={commands.find((c) => c.id === 'go-live.successor')} />}
      {decline && <DeclinePanel replies={declineReplies(readback)} d={decline} send={send} commands={commands} />}
      {replies && showConfirm(replies) && <MilestoneConfirmActions m={replies.milestone} send={send} command={commands.find((c) => c.id === 'go-live.confirm_milestone')} />}
      {replies && <ReplyCorrectionActions r={replies} send={send} command={commands.find((c) => c.id === 'go-live.record_reply')} />}
      {notice?.kind === 'error' && (
        <Callout kind="problem">
          {notice.text}
          {notice.detail && <> {notice.detail}</>}
        </Callout>
      )}
    </div>
  );
}
