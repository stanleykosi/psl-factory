'use client';
/* eslint-disable no-restricted-syntax -- the boards draw the message's paragraphs and the client's answer as growing text boxes in a row (labelled by aria-label), which the shared fields, which always show a label above, cannot draw */

// F-121: the escalation page's own controls (the adapter's `Actions` slot). 10 Dec 2026 (L09 boards): the line is five stations, one on screen
// at a time: the problem (what was raised and what Tola read, read only), the decision, the draft (checked by the PM, sent for review), the
// review (the note as the client will see it, with Download PDF) and the send (recorded by the PM, with the delivery and the client's answer).
// Which station is on screen is the work page's (useViewedStation). Which control is drawn is only what the read lists (client_decisions,
// review_verdicts, can_request_communication_review, rework, sending, jobs[].operations); the page has no rule about who may act. Sending,
// the press lock and error words are useWorkCommand's. The only success is the re-read: a delivery is shown only from the receipts, a send
// only from the recorded send, and a decision only from the history. A refused press keeps the typed note.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, formatDate, formatDateTime, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { EscalationDocument } from './EscalationDocument';
import {
  ALL_IDS,
  canReview,
  checkable,
  DECIDE_BUTTON,
  escalationSections,
  goesTo,
  howWords,
  IDS,
  latestDecision,
  noteHeld,
  NOTE_LIMIT,
  offeredVerdicts,
  plural,
  PSL_TO_CONFIRM,
  reasonHeld,
  RECIPIENTS_HIDDEN,
  REVIEW_BUTTON,
  SEND_HOW,
  stationOf,
  verdictWord,
  wordCount,
  type ClientVerdict,
  type Readback,
  type Station,
} from './escalationModel';

import '@/features/stations/stations.css';
import './escalation.css';

const STATIONS: Station[] = ['problem', 'decide', 'draft', 'review', 'send'];
const LOCKED = 'Check the page before trying again.';
const NOT_RECORDED = 'Not recorded';
const today = () => new Date().toISOString().slice(0, 10);

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

export function EscalationActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(readback);
  const [note, setNote] = useState('');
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
  const reference = useReference([{ key: 'records', label: 'The escalation’s records', body: <>{escalationSections(readback, ctx).map((section) => <SectionView key={section.key} section={section} level={3} />)}</> }]);

  const cmd = (id: string) => commands.find((c) => c.id === id);
  const locked = ALL_IDS.some((id) => id !== IDS.check && send.lockedReason(id) !== null);
  // why a control may not be pressed: the descriptor's own reason, a lock on this write, then the form's
  const why = (c: CommandDescriptor, held: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? (locked && c.id !== IDS.check ? LOCKED : null) ?? held;
  const action = (c: CommandDescriptor, label: string, held: string | null, onClick: () => void, kind: PrimaryAction['kind'] = 'primary'): PrimaryAction => ({
    label,
    kind,
    reason: why(c, held),
    busy: send.pending === c.id,
    busyLabel: 'Working…',
    disabled: send.busy,
    onClick,
  });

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

  const decideEntry = readback.client_decisions.find((e) => offeredVerdicts(e.verdicts).length > 0);
  const decideWith = async (verdict: ClientVerdict) => {
    if (!decide || !decideEntry || noteHeld(verdict, note) !== null) return;
    if ((await send.run(decide, { role: decideEntry.role, verdict, note: note.trim() })) === 'sent') setNote('');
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

  const message = readback.communication;
  const printed = message && <EscalationDocument message={message} drafted={readback.trail?.drafted_at ?? null} label="The escalation, as the client will see it" />;
  const common = { r: readback, phone, reference: reference.links };

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {failure && (
          <Callout kind="problem">
            <span role="alert">
              {failure.text}
              {failure.detail && <> {failure.detail}</>}
            </span>
          </Callout>
        )}
        {station === 'problem' && <ProblemStation {...common} />}
        {station === 'decide' && (
          <DecideStation
            {...common}
            offered={decideEntry && decide ? offeredVerdicts(decideEntry.verdicts) : []}
            note={note}
            onNote={setNote}
            action={(v) => (decide ? action(decide, DECIDE_BUTTON[v], noteHeld(v, note), () => void decideWith(v), v === 'approve' ? 'primary' : 'secondary') : null)}
          />
        )}
        {station === 'draft' && (
          <DraftStation
            {...common}
            again={again}
            onAgain={setAgain}
            askAgain={writeAgain && readback.rework?.can_write_again && !readback.rework.asked ? action(writeAgain, 'Ask Tola to write it again', again.trim() === '' ? 'Say what should change' : null, () => void send.run(writeAgain, { reason: again.trim() }).then((x) => x === 'sent' && setAgain(''))) : null}
            toReview={requestReview && readback.can_request_communication_review && message ? action(requestReview, 'Send for review', null, () => void send.run(requestReview)) : null}
          />
        )}
        {station === 'review' && (
          <ReviewStation
            {...common}
            printed={printed}
            note={reviewNote}
            onNote={setReviewNote}
            buttons={review && message && canReview(readback) ? (['approve', 'return'] as const).filter((v) => readback.review_verdicts.includes(v)).map((v) => action(review, REVIEW_BUTTON[v], noteHeld(v, reviewNote), () => void reviewWith(v), v === 'approve' ? 'primary' : 'secondary')) : []}
          />
        )}
        {station === 'send' && (
          <SendStation
            {...common}
            state={ctx.state}
            printed={printed}
            form={{ to, how, where, sentOn, answer, answeredOn }}
            set={{ to: setTo, how: setHow, where: setWhere, sentOn: setSentOn, answer: setAnswer, answeredOn: setAnsweredOn }}
            record={
              recordSent && sending?.can_record_sent
                ? action(recordSent, 'Record the send', to.trim() === '' ? 'Say who it was sent to' : sentOn === '' ? 'Choose the date sent' : null, () => void send.run(recordSent, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn }))
                : null
            }
            saveAnswer={
              recordAnswer && sending?.can_record_answer
                ? action(recordAnswer, 'Record the answer', answer.trim() === '' ? 'Write the answer' : null, () => void send.run(recordAnswer, { answer: answer.trim(), answered_on: answeredOn }).then((x) => x === 'sent' && setAnswer('')), 'secondary')
                : null
            }
            recording={recording}
            delivery={{
              reason,
              onReason: setReason,
              confirming,
              onConfirm: setConfirming,
              canRecover: recover !== undefined,
              checkAction: check && checkable(ctx.state) ? action(check, 'Check original delivery', null, () => void send.run(check), 'secondary') : null,
              recoverAction: (label, operation, jobId) => (recover ? action(recover, label, reasonHeld(reason), () => (operation === 'cancel' && label === 'Cancel' ? setConfirming(jobId) : void recoverWith(jobId, operation)), 'secondary') : null),
            }}
          />
        )}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { r: Readback; phone: boolean; reference: ReactNode };

const buttonOf = (a: PrimaryAction) => (
  <Button kind="secondary" disabled={a.reason !== null || a.busy || a.disabled} busy={a.busy} busyLabel={a.busyLabel} reason={a.reason} onClick={a.onClick}>
    {a.label}
  </Button>
);

// --- station 1: the problem --------------------------------------------------------------------------------------------------

function ProblemStation({ r, phone, reference }: Common) {
  const p = r.problem ?? null;
  const read = p !== null;
  const lines: ReceiptLine[] = [
    { key: 'issue', label: 'Issue', value: p?.reference ?? NOT_RECORDED },
    { key: 'days', label: 'Days open', value: p ? p.days_open : NOT_RECORDED },
    { key: 'severity', label: 'Severity', value: p?.severity ?? NOT_RECORDED },
    { key: 'to', label: 'Going to', value: goesTo(r) },
    { key: 'other', label: 'Plan, mail and changes', sub: 'Not read into the escalation yet', value: PSL_TO_CONFIRM },
  ];
  return (
    <StationLayout
      id="station-problem"
      label="The problem"
      title={who(phone ? <span><strong>Tola read it.</strong> {p?.reference ?? 'The issue'}</span> : `${p ? `${p.reference} · ${p.title}` : 'The problem'} · Tola read it`)}
      badge={read ? <Tag tone="done">READ</Tag> : r.stage === 'investigating' ? <Tag tone="agent">TOLA IS WORKING</Tag> : undefined}
      work={
        <>
          <ColHead title="The problem" note={p ? `Raised ${formatDate(p.raised_at)}` : undefined} />
          <FieldRow label="What is the problem?" note={p?.reason == null ? NOT_RECORDED : undefined}>
            <RowText label="What is the problem?">
              <span className="esc-text">{p?.reason ?? (p ? 'The reason is not shown to you.' : 'The issue’s record isn’t available to you here.')}</span>
            </RowText>
          </FieldRow>
          <ColHead title="What Tola found in the project records" note="From the issue log" />
          {p ? (
            <>
              <FieldRow label={p.reference} why="Tola read the issue’s own record: its title, status, severity, owner and next step.">
                <RowText label={`${p.reference} issue`}>
                  {p.title} · {p.status}
                </RowText>
              </FieldRow>
              <FieldRow label="Open for" why="Counted from the date the issue was opened.">
                <RowText label="Open for">{plural(p.days_open, 'day', 'days')}</RowText>
              </FieldRow>
              <FieldRow label="Owner">
                <RowText label="Owner">{p.owner}</RowText>
              </FieldRow>
              {p.next_action && (
                <FieldRow label="Next step">
                  <RowText label="Next step">{p.next_action}</RowText>
                </FieldRow>
              )}
              {p.milestone && (
                <FieldRow label="Holding up" why="The milestone this issue is linked to in the plan.">
                  <RowText label="Holding up">{p.milestone}</RowText>
                </FieldRow>
              )}
            </>
          ) : (
            <p className="st-foot">Tola is reading the issue’s record. It appears here once it is read, if you may read the project’s issues.</p>
          )}
          <p className="st-foot">Tola reads the issue’s record. What the plan, the mail and the change log say about it is {PSL_TO_CONFIRM}. The reason above is the one given when the escalation was started.</p>
        </>
      }
      receipt={
        <Receipt
          title="The problem · updates as you change"
          lines={lines}
          card={phone}
          note={p ? `Raised by ${p.raised_by}, ${formatDayTime(p.raised_at)}. ${r.next_action}` : r.next_action || 'Tola is reading the problem. Nothing is needed from you now.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 2: decide to escalate -------------------------------------------------------------------------------------------

function DecideStation({ r, phone, reference, offered, note, onNote, action }: Common & { offered: ClientVerdict[]; note: string; onNote: (v: string) => void; action: (v: ClientVerdict) => PrimaryAction | null }) {
  const last = latestDecision(r.history);
  const mine = offered.length > 0;
  const buttons = offered.map(action).filter((a): a is PrimaryAction => a !== null);
  const p = r.problem ?? null;
  const lines: ReceiptLine[] = [
    { key: 'to', label: 'To', value: goesTo(r) },
    { key: 'urgency', label: 'Urgency', value: PSL_TO_CONFIRM },
    { key: 'reply', label: 'Reply needed by', value: PSL_TO_CONFIRM },
    { key: 'copied', label: 'Copied', value: PSL_TO_CONFIRM },
    { key: 'decision', label: 'Decision', value: last ? verdictWord(last.verdict) : 'Not yet', strong: true },
  ];
  return (
    <StationLayout
      id="station-decide"
      label="Decide to escalate"
      title={mine ? 'Tola’s suggestion · your decision' : last ? `${verdictWord(last.verdict)} · decided` : 'Waiting for the decision'}
      badge={mine ? <Tag tone="person">YOUR TURN</Tag> : last ? <Tag tone={last.verdict === 'approve' ? 'done' : 'waiting'}>{verdictWord(last.verdict).toUpperCase()}</Tag> : <Tag tone="waiting">NOT YET</Tag>}
      work={
        <>
          <ColHead title="What is being decided" note={mine ? 'Your decision' : undefined} />
          <FieldRow label="Escalate to" why="Who receives the note is set by PSL’s recipient settings, not chosen here. The recipients are shown once the note is drafted.">
            <RowText label="Escalate to">{goesTo(r)}</RowText>
          </FieldRow>
          <FieldRow label="Urgency" note={PSL_TO_CONFIRM}>
            <RowText label="Urgency">Not recorded</RowText>
          </FieldRow>
          <FieldRow label="Reply needed by" note={PSL_TO_CONFIRM}>
            <RowText label="Reply needed by">Not recorded</RowText>
          </FieldRow>
          <FieldRow label="Copy to" note={PSL_TO_CONFIRM}>
            <RowText label="Copy to">Not recorded</RowText>
          </FieldRow>
          <FieldRow label="Who decides">
            <RowText label="Who decides">{r.deciders.length > 0 ? r.deciders.join(', ') : NOT_RECORDED}</RowText>
          </FieldRow>
          <ColHead title="Evidence to include" note={p ? 'From the previous station' : undefined} />
          {p ? (
            <FieldRow label={p.reference} why="The issue’s own record goes with the escalation as its evidence.">
              <RowText label={`${p.reference} evidence`}>
                {p.title} · {p.status}
              </RowText>
            </FieldRow>
          ) : (
            <p className="st-foot">The issue’s record isn’t available to you here.</p>
          )}
          {last && (
            <>
              <ColHead title="The decision" note={formatDayTime(last.created_at)} />
              <FieldRow label={verdictWord(last.verdict)}>
                <RowText label="Decision">
                  <span className="esc-text">
                    {last.role}
                    {last.by ? ` · ${last.by}` : ''}
                    {last.note ? ` · “${last.note}”` : ''}
                  </span>
                </RowText>
              </FieldRow>
            </>
          )}
          <p className="st-foot">Urgency, the reply date and who is copied are not recorded by the factory yet, so they read {PSL_TO_CONFIRM}. Escalating makes Tola draft the note; nothing is sent to anyone from here.</p>
        </>
      }
      receipt={
        <Receipt
          title={mine ? 'Decision · your turn' : 'Decision · updates as you change'}
          lines={lines}
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          note={mine ? 'Records you and the time. Don’t escalate ends it and the issue stays with its owner. Return sends it back with your reason.' : last ? `Decided ${formatDayTime(last.created_at)}.` : r.next_action || 'Waiting for the project’s PM or a PMO Lead to decide.'}
          reference={reference}
        >
          {mine && <TextArea label="Reason, needed to return or not escalate" limit={NOTE_LIMIT} value={note} onChange={(e) => onNote(e.target.value)} />}
        </Receipt>
      }
    />
  );
}

// --- station 3: draft the message --------------------------------------------------------------------------------------------

function DraftStation({ r, phone, reference, again, onAgain, askAgain, toReview }: Common & { again: string; onAgain: (v: string) => void; askAgain: PrimaryAction | null; toReview: PrimaryAction | null }) {
  const m = r.communication;
  const drafted = r.document_version_id !== null;
  const words = m ? m.sections.reduce((sum, s) => sum + wordCount(s.text), 0) : 0;
  const rework = r.rework && !r.rework.asked ? r.rework : null;
  const lines: ReceiptLine[] = [
    { key: 'paragraphs', label: 'Paragraphs', value: m ? m.sections.length : NOT_RECORDED },
    { key: 'words', label: 'Words', value: m ? words : NOT_RECORDED },
    { key: 'version', label: 'Version', value: m ? `v${m.version}` : NOT_RECORDED },
    { key: 'tone', label: 'Tone', value: PSL_TO_CONFIRM },
    { key: 'goes', label: 'Goes to', value: 'The PMO Lead, to review' },
  ];
  const mine = toReview !== null || askAgain !== null;
  return (
    <StationLayout
      id="station-draft"
      label="Draft the message"
      title={who(drafted ? (phone ? <span><strong>Tola’s draft.</strong> {mine ? 'Check it' : 'Read only'}</span> : `Tola’s draft · ${mine ? 'check it' : 'read only'}`) : 'Tola is drafting the message')}
      badge={mine ? <Tag tone="person">YOUR TURN</Tag> : drafted ? undefined : <Tag tone="agent">TOLA IS WORKING</Tag>}
      work={
        drafted && m ? (
          <>
            {rework && (
              <>
                <ColHead title="Returned for rework" note={rework.by} />
                <FieldRow label="What to change">
                  <RowText label="What to change">
                    <span className="esc-text">{rework.note}</span>
                  </RowText>
                </FieldRow>
                {askAgain && (
                  <FieldRow label="Tell Tola">
                    <textarea className="esc-area" aria-label="What should change (Tola rewrites the note with this)" maxLength={2000} value={again} onChange={(e) => onAgain(e.target.value)} />
                  </FieldRow>
                )}
              </>
            )}
            <ColHead title="Tola’s draft" note={`Version ${m.version}`} />
            <FieldRow label="To">
              <RowText label="To">{m.recipients && m.recipients.length > 0 ? m.recipients.join(', ') : RECIPIENTS_HIDDEN}</RowText>
            </FieldRow>
            <FieldRow label="Cc" note={PSL_TO_CONFIRM}>
              <RowText label="Cc">Not recorded</RowText>
            </FieldRow>
            <FieldRow label="Subject">
              <RowText label="Subject">{m.title}</RowText>
            </FieldRow>
            <ColHead title="The message" note={plural(m.sections.length, 'paragraph', 'paragraphs')} />
            {m.sections.map((s, i) => (
              <FieldRow key={i} label={s.heading}>
                <RowText label={s.heading}>
                  <span className="esc-text">{s.text}</span>
                </RowText>
              </FieldRow>
            ))}
            <p className="st-foot">Tola wrote this from the issue’s record. Changing a paragraph, the tone or who is copied is {PSL_TO_CONFIRM}; to change the note, return it for rework and Tola writes it again.</p>
          </>
        ) : (
          <p className="st-foot">{r.next_action || 'Tola is drafting the message. It appears here once it is written.'}</p>
        )
      }
      receipt={
        <Receipt
          title="Message · updates as you change"
          lines={lines}
          card={phone}
          action={toReview ?? askAgain ?? undefined}
          note={mine ? 'Records you and the time when you send it for review. Nothing goes to the client yet.' : drafted ? 'Waiting for the project’s PM to send the draft for review.' : 'Tola is drafting the message. Nothing is needed from you now.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 4: the review ---------------------------------------------------------------------------------------------------

const VERDICT_WORDS = { approve: 'Approved', return: 'Returned', reject: 'Refused' } as const;

function ReviewStation({ r, phone, reference, printed, note, onNote, buttons }: Common & { printed: ReactNode; note: string; onNote: (v: string) => void; buttons: PrimaryAction[] }) {
  const m = r.communication;
  const decision = r.trail?.decision ?? null;
  const mine = buttons.length > 0;
  const last = latestDecision(r.history);
  const chain = [
    { key: 'draft', state: r.document_version_id !== null ? 'done' : 'todo', who: 'Tola', words: r.trail ? `Drafted · ${formatDayTime(r.trail.drafted_at)}` : r.document_version_id !== null ? 'Drafted' : 'Drafting the message' },
    {
      key: 'review',
      state: decision ? 'done' : mine ? 'you' : 'todo',
      who: 'The PMO Lead',
      words: decision ? `${VERDICT_WORDS[decision.verdict]} by ${decision.by} · ${formatDayTime(decision.at)}` : mine ? 'Your approval is needed' : 'Waiting for the review',
    },
    { key: 'send', state: r.sending?.sent ? 'done' : 'todo', who: 'The project’s PM', words: r.sending?.sent ? 'Sent' : 'Sends it after approval' },
  ];
  const download = m && (
    <Button kind="secondary" className="esc-download" onClick={() => window.print()}>
      Download PDF
    </Button>
  );
  return (
    <StationLayout
      id="station-review"
      label="Review"
      title={phone ? <span><strong>Read only.</strong> The note as the client will see it</span> : 'Read only · the note as the client will see it'}
      badge={decision ? <Tag tone={decision.verdict === 'approve' ? 'done' : 'waiting'}>{VERDICT_WORDS[decision.verdict].toUpperCase()}</Tag> : mine ? <Tag tone="person">YOUR TURN</Tag> : undefined}
      work={
        <>
          {m ? (
            <>
              <ColHead title="The note as it will read" note={plural(m.sections.length, 'paragraph', 'paragraphs')} />
              <FieldRow label="To and copy" why="Who receives the note is set by PSL’s recipient settings.">
                <RowText label="To and copy">{m.recipients && m.recipients.length > 0 ? m.recipients.join(', ') : RECIPIENTS_HIDDEN}</RowText>
              </FieldRow>
              {m.sections.map((s, i) => (
                <FieldRow key={i} label={s.heading}>
                  <RowText label={s.heading}>
                    <span className="esc-text">{s.text}</span>
                  </RowText>
                </FieldRow>
              ))}
              {last && (
                <>
                  <ColHead title="The decision behind it" note={`From the ${last.role}`} />
                  <FieldRow label={verdictWord(last.verdict)}>
                    <RowText label="The decision behind it">
                      <span className="esc-text">
                        {last.by ? `Decided by ${last.by}, ` : 'Decided '}
                        {formatDayTime(last.created_at)}.{last.note ? ` “${last.note}”` : ''}
                      </span>
                    </RowText>
                  </FieldRow>
                </>
              )}
              <p className="st-foot">Tola wrote the note and it is shown as written. Nothing here can be changed by the reviewer; Return sends it back with your reason and Tola writes it again.</p>
            </>
          ) : (
            <p className="st-foot">{r.document_version_id === null ? 'The message isn’t drafted yet.' : 'The note’s text isn’t available to you here.'}</p>
          )}
          {printed}
        </>
      }
      receipt={
        <Receipt
          title={mine ? 'Review · your turn' : 'Review'}
          lead={
            m ? (
              <>
                <p className="sl-label">What the client will see</p>
                {download}
              </>
            ) : undefined
          }
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          note={mine ? 'Records you and the time. Return sends it back to the project’s PM with your reason, and Tola rewrites.' : decision ? `${VERDICT_WORDS[decision.verdict]} by ${decision.by}, ${formatDayTime(decision.at)}.` : 'Waiting for the PMO Lead to review the note.'}
          reference={reference}
        >
          <ol className="esc-chain" aria-label="Review">
            {chain.map((c, i) => (
              <li key={c.key} data-state={c.state}>
                <b aria-hidden="true">{c.state === 'done' ? '✓' : i + 1}</b>
                <span>
                  <strong>{c.who}</strong>
                  {c.words}
                </span>
              </li>
            ))}
          </ol>
          {mine && <TextArea label="Reason, needed only if you return it" limit={NOTE_LIMIT} value={note} onChange={(e) => onNote(e.target.value)} />}
        </Receipt>
      }
    />
  );
}

// --- station 5: send and confirm ---------------------------------------------------------------------------------------------

type Delivery = {
  reason: string;
  onReason: (v: string) => void;
  confirming: number | null;
  onConfirm: (id: number | null) => void;
  canRecover: boolean;
  checkAction: PrimaryAction | null;
  recoverAction: (label: string, operation: string, jobId: number) => PrimaryAction | null;
};

function SendStation({ r, phone, reference, printed, state, form, set, record, saveAnswer, recording, delivery }: Common & {
  printed: ReactNode;
  state: string | undefined;
  form: { to: string; how: string; where: string; sentOn: string; answer: string; answeredOn: string };
  set: { to: (v: string) => void; how: (v: string) => void; where: (v: string) => void; sentOn: (v: string) => void; answer: (v: string) => void; answeredOn: (v: string) => void };
  record: PrimaryAction | null;
  saveAnswer: PrimaryAction | null;
  recording: boolean;
  delivery: Delivery;
}) {
  const sending = r.sending;
  const sent = sending?.sent ?? null;
  const answers = sending?.answers ?? [];
  const receipts = r.receipts.length;
  const m = r.communication;
  const recipients = m?.recipients ?? [];
  const approved = r.trail?.decision?.verdict === 'approve' ? r.trail.decision : null;
  const arrived = receipts > 0;
  const status = state === 'verified' ? 'Verified' : arrived ? 'Received' : sent ? 'Sent, waiting for the reply' : r.jobs.length > 0 ? 'Sending' : 'Not sent yet';
  const lines: ReceiptLine[] = [
    { key: 'sent', label: 'Sent', value: sent ? formatDate(sent.sent_on) : 'Not yet' },
    { key: 'received', label: 'Received', value: recording ? (sent ? 'Not tracked' : 'Not yet') : arrived ? plural(receipts, 'receipt', 'receipts') : 'Not yet' },
    { key: 'reply', label: 'Reply', value: answers.length > 0 ? formatDate(answers[answers.length - 1].answered_on) : 'Not yet' },
    { key: 'follow', label: 'Follow up on', value: PSL_TO_CONFIRM },
    { key: 'status', label: 'Status', value: status, strong: true },
  ];
  const writing = record !== null;
  return (
    <StationLayout
      id="station-send"
      label="Send and confirm"
      title={sent ? `Sent ${formatDate(sent.sent_on)}${sent.to ? ` · to ${sent.to}` : ''}` : arrived ? 'It arrived · a receipt is recorded' : writing ? 'Send it and confirm it arrived' : 'Waiting for the note to be sent'}
      badge={state === 'verified' ? <Tag tone="done">VERIFIED</Tag> : sent || arrived ? <Tag tone="done">SENT</Tag> : approved ? <Tag tone="done">APPROVED</Tag> : writing ? <Tag tone="person">YOUR TURN</Tag> : undefined}
      work={
        <>
          <ColHead title="Send it" note={approved ? `Approved by ${approved.by}` : undefined} />
          {sent ? (
            <>
              <FieldRow label="Sent to">
                <RowText label="Sent to">{sent.to}</RowText>
              </FieldRow>
              <FieldRow label="Sent by">
                <RowText label="Sent by">{howWords(sent.how)}</RowText>
              </FieldRow>
              {sent.where && (
                <FieldRow label="Where">
                  <RowText label="Where">{sent.where}</RowText>
                </FieldRow>
              )}
              <FieldRow label="Sent on">
                <RowText label="Sent on">
                  {formatDate(sent.sent_on)} · recorded by {sent.by}
                </RowText>
              </FieldRow>
            </>
          ) : writing ? (
            <>
              <FieldRow label="Sent to">
                <RowInput label="Who it was sent to" maxLength={160} value={form.to} onChange={set.to} />
              </FieldRow>
              <FieldRow label="Sent by">
                <ChoiceGroup label="Sent by" choices={SEND_HOW} value={form.how} onChange={set.how} />
              </FieldRow>
              <FieldRow label="Where" note="Optional">
                <RowInput label="Where (address, link or place)" maxLength={300} value={form.where} onChange={set.where} />
              </FieldRow>
              <FieldRow label="Sent on">
                <RowInput label="Date sent" type="date" value={form.sentOn} onChange={set.sentOn} />
              </FieldRow>
              <p className="st-foot">Sending from the factory is not set up for this project. Send the approved note yourself, then record it here.</p>
            </>
          ) : (
            <p className="st-foot">{sending?.record_reason || (recording ? 'Waiting for the project’s PM to send the approved note and record it.' : r.next_action || 'The note is not sent yet.')}</p>
          )}
          <ColHead title="Did it arrive?" note={recording ? 'Recorded by the PM' : arrived ? plural(receipts, 'receipt', 'receipts') : 'Receipts from the factory'} />
          {recipients.length > 0 ? (
            recipients.map((name) => (
              <FieldRow key={name} label={name}>
                <RowText label={`${name} received`}>{recording ? (sent ? 'Recorded as sent' : 'Not sent yet') : arrived ? 'Received' : 'No receipt yet'}</RowText>
              </FieldRow>
            ))
          ) : (
            <FieldRow label="Recipients">
              <RowText label="Recipients">{recording && sent ? `Recorded as sent to ${sent.to}` : RECIPIENTS_HIDDEN}</RowText>
            </FieldRow>
          )}
          <FieldRow label="Follow up if no reply" note={PSL_TO_CONFIRM}>
            <RowText label="Follow up if no reply">Not recorded</RowText>
          </FieldRow>
          {(answers.length > 0 || saveAnswer) && <ColHead title="The client’s reply" note="Optional" />}
          {answers.map((a) => (
            <FieldRow key={a.id} label={formatDate(a.answered_on)}>
              <RowText label={`Answer ${formatDate(a.answered_on)}`}>
                <span className="esc-text">{a.text}</span> · recorded by {a.by}
              </RowText>
            </FieldRow>
          ))}
          {saveAnswer && (
            <>
              <FieldRow label="What the client said">
                <textarea className="esc-area" aria-label="What the client said" maxLength={2000} value={form.answer} onChange={(e) => set.answer(e.target.value)} />
              </FieldRow>
              <FieldRow label="Date of the answer">
                <RowInput label="Date of the answer" type="date" value={form.answeredOn} onChange={set.answeredOn} />
              </FieldRow>
              <div className="st-line">{buttonOf(saveAnswer)}</div>
              <p className="st-foot">Uploading the client’s reply as a file is {PSL_TO_CONFIRM}; write what they said and when.</p>
            </>
          )}
          {(r.jobs.length > 0 || delivery.checkAction) && (
            <>
              <ColHead title="Delivery" note={plural(r.jobs.length, 'job', 'jobs')} />
              {delivery.checkAction && <div className="st-line">{buttonOf(delivery.checkAction)}</div>}
              {r.jobs.length > 0 && delivery.canRecover && (
                <FieldRow label="Reason">
                  <RowInput label="Reason (needed to retry or cancel)" maxLength={NOTE_LIMIT} value={delivery.reason} onChange={delivery.onReason} />
                </FieldRow>
              )}
              {r.jobs.map((job) => {
                const retry = job.operations.includes('retry') ? delivery.recoverAction('Retry', 'retry', job.id) : null;
                const cancel = job.operations.includes('cancel') ? delivery.recoverAction('Cancel', 'cancel', job.id) : null;
                const yes = delivery.recoverAction('Yes, cancel', 'cancel', job.id);
                return (
                  <div key={job.id} className="st-line">
                    <span className="st-line__body">
                      <strong>Job {job.id}</strong>
                      <span>{job.state}</span>
                    </span>
                    {delivery.confirming === job.id ? (
                      <span className="esc-job">
                        <span>Cancel this job?</span>
                        {yes && buttonOf(yes)}
                        <Button kind="secondary" onClick={() => delivery.onConfirm(null)}>
                          No
                        </Button>
                      </span>
                    ) : (
                      <span className="esc-job">
                        {retry && buttonOf(retry)}
                        {cancel && buttonOf(cancel)}
                      </span>
                    )}
                  </div>
                );
              })}
            </>
          )}
          {receipts > 0 && (
            <div className="st-line">
              <span className="st-line__body">
                <strong>Delivery recorded {formatDateTime(r.receipts[r.receipts.length - 1].recorded_at)}</strong>
                <span>A receipt records that the message was received; it doesn’t resolve the issue.</span>
              </span>
              {state === 'verified' && <Tag tone="done">VERIFIED</Tag>}
            </div>
          )}
          {printed}
        </>
      }
      receipt={
        <Receipt
          title="Send · updates as you change"
          lines={lines}
          card={phone}
          action={record ?? undefined}
          note={
            writing
              ? 'Records you, the time and who received it. Nothing to upload.'
              : sent
                ? 'The send is recorded. The problem closes only when the issue is resolved; that is tracked on the issue.'
                : recording
                  ? 'Waiting for the project’s PM to send the approved note and record it.'
                  : 'The factory sends the approved note by itself. Nothing is needed from you now.'
          }
          reference={reference}
        />
      }
    />
  );
}
