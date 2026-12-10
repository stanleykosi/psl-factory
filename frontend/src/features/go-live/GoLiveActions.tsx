'use client';

// F-114 and F-114B (confirm the milestone, correct or withdraw a reply): the go-live page's own controls (the adapter's `Actions` slot).
// 10 Dec 2026 (L14 boards): Go-live acceptance is four stations, one on screen at a time: Go-live document, Review, Send to the client,
// and Signatures. Which station is on screen comes from the work page's station bar (useViewedStation), falling back to the live state.
// All existing writes (review, record sent, proof upload, signatures, successor, decline handling, milestone confirm, reply corrections)
// and useWorkCommand locking/error rules stay unchanged; the full records stay behind the Reference drawer.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Callout, DateField, formatDayTime, Select, Tag, TextArea, TextField, useIsPhone, useToastWhen } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { StaffRecordsBlock } from '@/features/staff-records/StaffRecordsBlock';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { DeclinePanel, SuccessorForm } from './DeclinePanel';
import {
  canRecordSent,
  declineReplies,
  goLiveSections,
  isAccepted,
  isSentToClient,
  latestReceipt,
  latestReply,
  NOTE_LIMIT,
  reviewVerdictsOf,
  sentRecordOf,
  showConfirm,
  showSignoff,
  showSuccessor,
  type Readback,
} from './goLiveModel';
import { MilestoneConfirmActions } from './MilestoneConfirmActions';
import { Press, type Send } from './Press';
import { ReplyCorrectionActions } from './ReplyCorrectionActions';
import { SignoffForm } from './SignoffForm';

import '@/features/stations/stations.css';
import './go-live.css';

type Station = 'document' | 'review' | 'send' | 'signatures';
const STATIONS: Station[] = ['document', 'review', 'send', 'signatures'];
const PSL_TO_CONFIRM = 'PSL to confirm';

const HOW_OPTIONS = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

function stationOf(rb: Readback): Station {
  const s = rb.signoff;
  if (rb.access === 'not_pm' || (s && isSentToClient(s)) || isAccepted(rb.replies)) return 'signatures';
  if (s && reviewVerdictsOf(s).length > 0) return 'review';
  if (s && s.version_id !== null) return 'send';
  return 'document';
}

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
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const { signoff, replies, decline } = readback;
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(readback);
  const notice = send.notice;
  useToastWhen(notice?.kind === 'success' ? notice.text : null);

  const reviewCmd = commands.find((c) => c.id === 'go-live.review');
  const sentCmd = commands.find((c) => c.id === 'go-live.record_sent');
  const reviewVerdicts = reviewVerdictsOf(signoff);
  const accepted = isAccepted(replies);
  const sent = signoff !== null && isSentToClient(signoff);
  const receipt = signoff ? latestReceipt(signoff) : null;
  const sentRecord = signoff ? sentRecordOf(signoff) : null;
  const reply = replies ? latestReply(replies) : null;
  const versionId = signoff?.version_id ?? null;

  const reference = useReference([
    {
      key: 'records',
      label: 'Go-live records',
      body: (
        <>
          {goLiveSections(readback, ctx).map((section) => (
            <SectionView key={section.key} section={section} level={3} />
          ))}
        </>
      ),
    },
  ]);

  const errorBanner = notice?.kind === 'error' && (
    <Callout kind="problem">
      {notice.text}
      {notice.detail && <> {notice.detail}</>}
    </Callout>
  );

  const sentSummary = receipt
    ? formatDayTime(receipt.recorded_at)
    : sentRecord
      ? `${sentRecord.sent_to} · ${sentRecord.sent_on}`
      : 'Not sent yet';

  const docLines: ReceiptLine[] = [
    { key: 'version', label: 'Document version', value: versionId !== null ? `#${versionId}` : 'Drafting' },
    { key: 'review', label: 'Review', value: reviewVerdicts.length > 0 ? 'Waiting for review' : sent ? 'Approved' : versionId !== null ? 'Ready for review' : 'Not yet' },
    { key: 'sent', label: 'Sent to client', value: sent ? 'Yes' : 'Not yet' },
    { key: 'accepted', label: 'Accepted', value: accepted ? `Yes (#${replies?.milestone.acceptance_id})` : 'Not yet' },
    { key: 'next', label: 'Next step', value: accepted ? 'Done' : sent ? 'Signatures' : versionId !== null ? 'Review and send' : 'Tola drafts' },
  ];

  const reviewLines: ReceiptLine[] = [
    { key: 'doc', label: 'Go-live document', value: versionId !== null ? `Version #${versionId}` : 'Not drafted yet' },
    { key: 'status', label: 'Review state', value: reviewVerdicts.length > 0 ? 'Your review is needed' : sent ? 'Approved' : 'Waiting' },
    { key: 'next', label: 'Next step', value: sent ? 'Signatures' : 'Send to the client' },
  ];

  const sendLines: ReceiptLine[] = [
    { key: 'doc', label: 'Go-live document', value: versionId !== null ? `Version #${versionId}` : 'Not drafted yet' },
    { key: 'delivery', label: 'Delivery', value: sentSummary },
    { key: 'signatures', label: 'Signatures next', value: accepted ? 'Recorded' : '2 (PM and client)' },
  ];

  const sigLines: ReceiptLine[] = [
    { key: 'delivery', label: 'Delivery', value: sentSummary },
    { key: 'proofs', label: 'Signature copies on file', value: signoff ? signoff.proofs.length : 'Not available' },
    { key: 'accepted', label: 'Accepted', value: accepted ? `Yes · #${replies?.milestone.acceptance_id}` : reply ? reply.outcome.replaceAll('_', ' ') : 'Not yet' },
    {
      key: 'milestone',
      label: 'Milestone',
      value: replies?.milestone.recorded_id !== null && replies?.milestone.recorded_id !== undefined ? `Completed (#${replies.milestone.recorded_id})` : replies?.milestone.name ?? 'Not recorded yet',
    },
  ];

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {errorBanner}
        {station === 'document' && (
          <StationLayout
            id="station-document"
            label="Go-live document"
            title={who(versionId !== null ? (phone ? <span><strong>Tola’s go-live document.</strong> Read only</span> : 'Tola’s go-live document · read only') : 'Tola is drafting the go-live document')}
            badge={versionId !== null ? <Tag tone="done">VERSION #{versionId}</Tag> : <Tag tone="agent">TOLA IS WORKING</Tag>}
            work={
              <>
                <ColHead title="The go-live document" note={versionId !== null ? `Version #${versionId}` : 'Drafting'} />
                <FieldRow label="What was delivered" why="Tola reads the delivered items from the release record and SOW when drafting the document.">
                  <RowText label="What was delivered">{PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <FieldRow label="Acceptance criteria" why="Criteria come from the SOW and test evidence.">
                  <RowText label="Acceptance criteria">{replies?.milestone.name ?? PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <FieldRow label="Known open items" why="Any open defects or blockers stay visible on the record.">
                  <RowText label="Known open items">{signoff?.finding || replies?.finding || PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <FieldRow label="Go-live date and window" why="Taken from the release booking when set.">
                  <RowText label="Go-live date and window">{PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <FieldRow label="Support after go-live" why="Follow-up support terms come from the signed SOW.">
                  <RowText label="Support after go-live">{PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <p className="st-foot">Tola prepares the go-live document from the release evidence. Editing individual sections directly on this screen is held (PSL to confirm).</p>
              </>
            }
            receipt={
              <Receipt
                title="Document · updates as you change"
                lines={docLines}
                card={phone}
                note="The document reviewer checks Tola’s draft before it goes to the client."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'review' && (
          <StationLayout
            id="station-review"
            label="Document review"
            title={phone ? <span><strong>What goes to the client.</strong> Read only</span> : 'What goes to the client · read only'}
            badge={reviewVerdicts.length > 0 ? <Tag tone="person">YOUR REVIEW IS NEEDED</Tag> : sent ? <Tag tone="done">APPROVED</Tag> : undefined}
            work={
              <>
                <ColHead title="Review status" note={versionId !== null ? `Version #${versionId}` : 'Waiting for draft'} />
                <FieldRow label="Go-live document" why="The reviewer approves or returns the drafted version before it is sent to the client.">
                  <RowText label="Go-live document">{versionId !== null ? `Version #${versionId}` : 'Not drafted yet'}</RowText>
                </FieldRow>
                <FieldRow label="Changes from Tola’s draft" why="Direct section edits are not stored yet, so the draft is reviewed as Tola prepared it.">
                  <RowText label="Changes from Tola’s draft">{PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <StaffRecordsBlock staff={readback.staff} />
                {reviewCmd && reviewVerdicts.length > 0 && <ReviewGoLiveForm verdicts={reviewVerdicts} send={send} command={reviewCmd} />}
                <p className="st-foot">Returning the document sends it back with your note. Approving clears it to be sent to the client.</p>
              </>
            }
            receipt={
              <Receipt
                title="Review · your turn"
                lines={reviewLines}
                card={phone}
                note={reviewVerdicts.length > 0 ? 'Approve to allow sending to the client, or return with a note.' : 'Nothing to review from you on this station right now.'}
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'send' && (
          <StationLayout
            id="station-send"
            label="Send to the client"
            title={who(phone ? <span><strong>Send to the client.</strong> {canRecordSent(signoff) ? 'Record the send' : 'Read only'}</span> : `Send to the client · ${canRecordSent(signoff) ? 'record the send' : 'read only'}`)}
            badge={sent ? <Tag tone="done">SENT</Tag> : canRecordSent(signoff) ? <Tag tone="person">YOUR TURN</Tag> : undefined}
            work={
              <>
                <ColHead title="Delivery to the client" note={sent ? 'Recorded' : 'Not sent yet'} />
                <FieldRow label="Status" why="The document must be sent to the client before signatures can be recorded.">
                  <RowText label="Status">{sent ? sentSummary : signoff?.finding || 'Waiting to be sent to the client.'}</RowText>
                </FieldRow>
                {sentRecord && (
                  <>
                    <FieldRow label="Sent to">
                      <RowText label="Sent to">{sentRecord.sent_to}</RowText>
                    </FieldRow>
                    <FieldRow label="How and when">
                      <RowText label="How and when">
                        {sentRecord.how} · {sentRecord.sent_on}
                      </RowText>
                    </FieldRow>
                  </>
                )}
                {sentCmd && canRecordSent(signoff) && <RecordSentForm send={send} command={sentCmd} />}
                <p className="st-foot">After the document is sent, both the PM and client signatures are recorded on the next station.</p>
              </>
            }
            receipt={
              <Receipt
                title="Send · updates as you change"
                lines={sendLines}
                card={phone}
                note="Nothing is recorded as accepted until both signatures are in."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'signatures' && (
          <StationLayout
            id="station-signatures"
            label="Signatures"
            title={phone ? <span><strong>Signatures.</strong> PM and client</span> : 'Signatures · PM and client'}
            badge={accepted ? <Tag tone="done">ACCEPTED</Tag> : sent ? <Tag tone="person">WAITING FOR SIGNATURES</Tag> : undefined}
            work={
              <>
                <ColHead title="Signatures and client reply" note={accepted ? `Acceptance #${replies?.milestone.acceptance_id}` : sent ? 'In progress' : 'Waiting for send'} />
                {readback.access === 'not_pm' && (
                  <FieldRow label="Signature access">
                    <RowText label="Signature access">Recorded by the appointed PM.</RowText>
                  </FieldRow>
                )}
                {signoff?.prior_acceptance_id !== null && signoff?.prior_acceptance_id !== undefined && !accepted && (
                  <FieldRow label="Earlier acceptance">
                    <RowText label="Earlier acceptance">Prior acceptance #{signoff.prior_acceptance_id} on file.</RowText>
                  </FieldRow>
                )}
                {!sent && readback.access === 'ok' && (
                  <FieldRow label="Delivery status">
                    <RowText label="Delivery status">Waiting to be sent to the client.</RowText>
                  </FieldRow>
                )}
                <StaffRecordsBlock staff={readback.staff} />
                {signoff && showSignoff(readback) && <SignoffForm s={signoff} caseId={ctx.caseId} send={send} commands={commands} />}
                {showSuccessor(replies) && <SuccessorForm send={send} command={commands.find((c) => c.id === 'go-live.successor')} />}
                {decline && <DeclinePanel replies={declineReplies(readback)} d={decline} send={send} commands={commands} />}
                {replies && showConfirm(replies) && <MilestoneConfirmActions m={replies.milestone} send={send} command={commands.find((c) => c.id === 'go-live.confirm_milestone')} />}
                {replies && <ReplyCorrectionActions r={replies} send={send} command={commands.find((c) => c.id === 'go-live.record_reply')} />}
                <p className="st-foot">Acceptance is complete once both sides have signed. Finance raises any rollout invoice separately; PMO does not raise invoices here.</p>
              </>
            }
            receipt={
              <Receipt
                title="Acceptance · updates as you change"
                lines={sigLines}
                card={phone}
                note="Full delivery history, replies and unlock details sit behind Reference."
                reference={reference.links}
              />
            }
          />
        )}

        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}
