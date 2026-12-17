'use client';

// SCR-32 Payment reminder, one invoice: the live GET /projects/{case}/invoices/{issue}/reminder and its two writes. The page
// shows what the read returns; the server decides the hold, the recipient, who may prepare, schedule and confirm, and the
// follow-up timing. A press sends one request (useReminder); a delivery is "sent" only when the re-read shows it, and an
// uncertain one is settled by checking the mailbox or recording delivery, never by sending again.
import { useState } from 'react';

import { Breadcrumb, Button, Callout, Checkbox, DateField, formatDateTime, Link, PageTitle, RadioGroup, Select, Skeleton, Table, TextArea, TextField, Unknown, UNKNOWN, useToastWhen } from '@/components';
import { PAYMENTS_PATH, linkOf } from '@/features/finance/payments/model';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';
import { usePhoneBack } from '@/shell/AppShell';
import { SignedOutState } from '@/shell/FrameStates';

import {
  activeDraft,
  cancelBody,
  checkBody,
  checkDraft,
  checkReason,
  checkReference,
  confirmBody,
  dispatchLine,
  dispatchState,
  draftBody,
  dueText,
  MODE_LABEL,
  openDispatch,
  owedText,
  scheduleIso,
  sendBlock,
  sendBody,
  sentCount,
  setAsideBody,
  TEXT,
  timingLines,
  validIds,
} from './model';
import type { HistoryItem, Reminder } from './types';
import { useReminder } from './useReminder';

import './reminder.css';

type Hook = ReturnType<typeof useReminder>;

const Value = ({ text }: { text: string }) => (text === UNKNOWN ? <Unknown /> : <>{text}</>);

function Back() {
  return (
    <Link href={PAYMENTS_PATH} quiet>
      ← Payments
    </Link>
  );
}

function NotFound({ message }: { message: string }) {
  return (
    <section className="reminder__state" aria-labelledby="reminder-gone">
      <h1 id="reminder-gone" className="shell-title">
        We can’t show this invoice
      </h1>
      <p>{message}</p>
      <Back />
    </section>
  );
}

/** One facts row. */
function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="reminder__fact">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Facts({ read }: { read: Reminder }) {
  const sent = sentCount(read.history);
  return (
    <dl className="reminder__facts">
      <Fact label="Invoice">
        <span className="psl-mono">{read.reference}</span>
      </Fact>
      <Fact label="Amount owed">
        <Value text={owedText(read.balance)} />
      </Fact>
      <Fact label="Due date">
        <Value text={dueText(read.balance)} />
      </Fact>
      <Fact label="To">{read.recipient ? `${read.recipient.name} · ${read.recipient.email}` : TEXT.noRecipient}</Fact>
      <Fact label="Reminders sent">{sent === 0 ? TEXT.nothingYet : sent}</Fact>
    </dl>
  );
}

/** The editor: subject, message and the attachment, kept as typed across a failed save or a re-read. */
function Editor({ read, initial, hook, onSaved, onCancel }: { read: Reminder; initial: { subject: string; message: string }; hook: Hook; onSaved: () => void; onCancel?: () => void }) {
  const [subject, setSubject] = useState(initial.subject);
  const [message, setMessage] = useState(initial.message);
  const [attachment, setAttachment] = useState('');
  const [checked, setChecked] = useState(false);
  const [problems, setProblems] = useState<{ subject?: string; message?: string }>({});
  const served = (name: string) => hook.notice?.fields?.find((f) => f.name === name)?.message;
  const reason = read.hold ?? hook.lockedReason('draft');

  const save = async () => {
    const found = checkDraft(subject, message);
    setProblems(found);
    if (found.subject || found.message) return;
    const outcome = await hook.saveDraft(draftBody(read.revision, subject, message, attachment === '' ? null : Number(attachment), attachment !== '' && checked));
    if (outcome === 'sent') onSaved();
  };

  return (
    <form
      className="reminder__editor"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <TextField label="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} error={problems.subject ?? served('subject')} />
      <TextArea label="Message" value={message} onChange={(e) => setMessage(e.target.value)} error={problems.message ?? served('message')} limit={10000} />
      {read.attachments.length > 0 && (
        <>
          <Select
            label="Attachment"
            optional
            placeholder="No attachment"
            value={attachment}
            onChange={setAttachment}
            options={[{ value: '', label: 'No attachment' }, ...read.attachments.map((a) => ({ value: String(a.id), label: a.label }))]}
          />
          {attachment !== '' && <Checkbox label="I checked the attachment" checked={checked} onChange={(e) => setChecked(e.target.checked)} />}
        </>
      )}
      <div className="reminder__row">
        <Button type="submit" disabled={hook.busy || reason !== null} busy={hook.pending === 'draft'} busyLabel="Saving…">
          Save draft
        </Button>
        {onCancel && (
          <Button kind="secondary" disabled={hook.busy} onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
      {reason && <p className="reminder__why">{reason}</p>}
    </form>
  );
}

/** The reminder as it will go: subject, message and the attachment link. */
function Message({ item }: { item: Pick<HistoryItem, 'subject' | 'message' | 'attachment_url'> }) {
  const attachment = linkOf(item.attachment_url);
  return (
    <div className="reminder__message">
      <p className="reminder__subject">{item.subject}</p>
      <p className="reminder__body">{item.message}</p>
      {attachment && (
        <a href={attachment} className="psl-link reminder__attachment">
          Open the attachment
        </a>
      )}
    </div>
  );
}

/** Not now: the reason the reminder is set aside, then the one request. */
function SetAside({ draft, read, hook, onDone }: { draft: HistoryItem; read: Reminder; hook: Hook; onDone: () => void }) {
  const [reason, setReason] = useState('');
  const [problem, setProblem] = useState<string | undefined>();
  const press = async () => {
    const found = checkReason(reason);
    setProblem(found);
    if (found) return;
    if ((await hook.act(`set_aside:${draft.id}`, setAsideBody(draft.id, read.revision, reason))) === 'sent') onDone();
  };
  return (
    <div className="reminder__panel">
      <TextArea label="Why is this being set aside?" value={reason} onChange={(e) => setReason(e.target.value)} error={problem ?? hook.notice?.fields?.find((f) => f.name === 'reason')?.message} limit={1000} />
      <div className="reminder__row">
        <Button disabled={hook.busy || hook.lockedReason(`set_aside:${draft.id}`) !== null} busy={hook.pending === `set_aside:${draft.id}`} busyLabel="Setting aside…" onClick={() => void press()}>
          Set aside
        </Button>
        <Button kind="secondary" disabled={hook.busy} onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function Schedule({ draft, read, hook, onDone }: { draft: HistoryItem; read: Reminder; hook: Hook; onDone: () => void }) {
  const [when, setWhen] = useState('');
  const [problem, setProblem] = useState<string | undefined>();
  const press = async () => {
    const iso = scheduleIso(when);
    setProblem(iso ? undefined : 'Choose the date and time to send');
    if (!iso) return;
    if ((await hook.act(`send:${draft.id}`, sendBody(draft.id, read.revision, iso))) !== 'skipped') onDone();
  };
  return (
    <div className="reminder__panel">
      <DateField label="Send on" time value={when} onChange={setWhen} error={problem ?? hook.notice?.fields?.find((f) => f.name === 'scheduled_for')?.message} />
      <div className="reminder__row">
        <Button disabled={hook.busy || hook.lockedReason(`send:${draft.id}`) !== null} busy={hook.pending === `send:${draft.id}`} busyLabel="Scheduling…" onClick={() => void press()}>
          Schedule send
        </Button>
        <Button kind="secondary" disabled={hook.busy} onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** A reminder is ready: Send, Schedule, Edit, Not now. Off while the hold, a missing recipient or version, a write or a lock says so. */
function DraftReady({ read, draft, hook }: { read: Reminder; draft: HistoryItem; hook: Hook }) {
  const [panel, setPanel] = useState<'none' | 'edit' | 'schedule' | 'aside'>('none');
  const block = sendBlock(read);
  const locked = hook.lockedReason(`send:${draft.id}`);
  const reason = block ?? locked;
  const off = hook.busy || reason !== null;
  const why = 'reminder-why';
  const close = () => setPanel('none');

  if (panel === 'edit') return <Editor read={read} initial={draft} hook={hook} onSaved={close} onCancel={close} />;
  return (
    <>
      <Message item={draft} />
      <div className="reminder__row">
        <div className="reminder__send">
          <Button disabled={off} aria-describedby={reason ? why : undefined} busy={hook.pending === `send:${draft.id}`} busyLabel="Sending…" onClick={() => void hook.act(`send:${draft.id}`, sendBody(draft.id, read.revision))}>
            Send reminder
          </Button>
          <span className="reminder__hint">This sends to the client.</span>
        </div>
        {read.can_schedule && (
          <Button kind="secondary" disabled={off} aria-describedby={reason ? why : undefined} onClick={() => setPanel('schedule')}>
            Schedule
          </Button>
        )}
        <Button kind="secondary" disabled={hook.busy || read.hold !== null || !Number.isInteger(read.revision)} aria-describedby={read.hold ? why : undefined} onClick={() => setPanel('edit')}>
          Edit
        </Button>
        <Button kind="secondary" disabled={hook.busy || !Number.isInteger(read.revision)} onClick={() => setPanel('aside')}>
          Not now
        </Button>
      </div>
      {reason && (
        <p id={why} className="reminder__why">
          {reason}
        </p>
      )}
      {panel === 'schedule' && <Schedule draft={draft} read={read} hook={hook} onDone={close} />}
      {panel === 'aside' && <SetAside draft={draft} read={read} hook={hook} onDone={close} />}
    </>
  );
}

function RecordDelivery({ dispatchId, read, hook, onDone }: { dispatchId: number; read: Reminder; hook: Hook; onDone: () => void }) {
  const [proof, setProof] = useState('');
  const [delivered, setDelivered] = useState<string | undefined>();
  const [reference, setReference] = useState('');
  const [problems, setProblems] = useState<{ proof?: string; delivered?: string; reference?: string }>({});
  const id = `confirm:${dispatchId}`;
  const press = async () => {
    const found = { proof: proof === '' ? 'Choose the proof' : undefined, delivered: delivered === undefined ? 'Say whether it was delivered' : undefined, reference: checkReference(reference) };
    setProblems(found);
    if (found.proof || found.delivered || found.reference) return;
    if ((await hook.act(id, confirmBody(dispatchId, read.revision, Number(proof), delivered === 'yes', reference.trim()))) === 'sent') onDone();
  };
  return (
    <div className="reminder__panel">
      <Select label="Proof" placeholder="Choose the proof" value={proof} onChange={setProof} options={read.receipt_proofs.map((p) => ({ value: String(p.id), label: p.label }))} error={problems.proof} />
      <RadioGroup
        legend="Was it delivered?"
        value={delivered}
        onChange={setDelivered}
        error={problems.delivered}
        options={[
          { value: 'yes', label: 'Delivered' },
          { value: 'no', label: 'Not delivered' },
        ]}
      />
      <TextField label="Reference" value={reference} onChange={(e) => setReference(e.target.value)} error={problems.reference ?? hook.notice?.fields?.find((f) => f.name === 'reference')?.message} />
      <div className="reminder__row">
        <Button disabled={hook.busy || hook.lockedReason(id) !== null} busy={hook.pending === id} busyLabel="Recording…" onClick={() => void press()}>
          Record delivery
        </Button>
        <Button kind="secondary" disabled={hook.busy} onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** The dispatch that has no receipt yet: its status, mode and send time, and what can settle it. A resend is never offered. */
function Delivery({ read, hook }: { read: Reminder; hook: Hook }) {
  const { now } = hook;
  const [recording, setRecording] = useState(false);
  const dispatch = openDispatch(read.history);
  if (!dispatch) return null;
  const state = dispatchState(dispatch, now);
  const off = hook.busy || !Number.isInteger(read.revision);
  const cancelId = `cancel_schedule:${dispatch.id}`;
  return (
    <section className="reminder__delivery" aria-labelledby="reminder-delivery">
      <h2 id="reminder-delivery" className="reminder__h2">
        Delivery
      </h2>
      <p className="reminder__status">{dispatchLine(dispatch, now)}</p>
      <dl className="reminder__facts">
        <Fact label="Delivery mode">{MODE_LABEL[dispatch.mode]}</Fact>
        <Fact label="Send time">{dispatch.scheduled_for ? formatDateTime(dispatch.scheduled_for) : 'Not scheduled'}</Fact>
      </dl>
      <div className="reminder__row">
        {dispatch.scheduled_for && (
          <Button kind="secondary" disabled={off || hook.lockedReason(cancelId) !== null} busy={hook.pending === cancelId} busyLabel="Cancelling…" onClick={() => void hook.act(cancelId, cancelBody(dispatch.id, read.revision))}>
            Cancel schedule
          </Button>
        )}
        {dispatch.mode === 'synthetic_mailbox' && (
          <Button kind="secondary" disabled={off} busy={hook.pending === `check_mailbox:${dispatch.id}`} busyLabel="Checking…" onClick={() => void hook.act(`check_mailbox:${dispatch.id}`, checkBody(dispatch.id))}>
            Check mailbox
          </Button>
        )}
        {read.can_confirm && state !== 'scheduled' && (
          <Button kind="secondary" disabled={off} onClick={() => setRecording(true)}>
            Record delivery
          </Button>
        )}
      </div>
      {state === 'unconfirmed' && !read.can_confirm && dispatch.mode === 'manual_evidence' && <p className="reminder__why">Only someone who can confirm deliveries can record this one.</p>}
      {recording && read.can_confirm && <RecordDelivery dispatchId={dispatch.id} read={read} hook={hook} onDone={() => setRecording(false)} />}
    </section>
  );
}

function History({ history, now }: { history: HistoryItem[]; now: number }) {
  if (history.length === 0) return null;
  return (
    <section aria-labelledby="reminder-history">
      <h2 id="reminder-history" className="reminder__h2">
        Reminders
      </h2>
      <Table
        caption="Reminders"
        empty="No reminders yet."
        rows={[...history].sort((a, b) => b.number - a.number)}
        rowKey={(item) => String(item.id)}
        columns={[
          { key: 'reminder', header: 'Reminder', cell: (item) => `Reminder ${item.number} · ${item.subject}` },
          { key: 'state', header: 'State', cell: (item) => (item.set_aside ? TEXT.setAside : item.dispatch ? dispatchLine(item.dispatch, now) : 'Draft, not sent') },
        ]}
      />
    </section>
  );
}

function Body({ read, hook }: { read: Reminder; hook: Hook }) {
  const [preparing, setPreparing] = useState(false);
  // D-151: what a press did is a toast; a failure stays a callout
  useToastWhen(hook.notice?.kind === 'success' ? hook.notice.text : null);
  const draft = activeDraft(read.history);
  const lines = timingLines(read.timing);
  const empty = read.history.length === 0;
  let main;
  if (draft) main = <DraftReady key={draft.id} read={read} draft={draft} hook={hook} />;
  else if ((empty || preparing) && read.can_prepare) {
    main = <Editor read={read} initial={{ subject: read.suggested_subject, message: read.suggested_message }} hook={hook} onSaved={() => setPreparing(false)} onCancel={empty ? undefined : () => setPreparing(false)} />;
  } else if (empty) main = <Message item={{ subject: read.suggested_subject, message: read.suggested_message, attachment_url: null }} />;
  else if (read.can_prepare) {
    main = (
      <Button kind="secondary" disabled={hook.busy} onClick={() => setPreparing(true)}>
        Prepare another reminder
      </Button>
    );
  }
  return (
    <>
      {read.hold && <Callout kind="warning">{read.hold}</Callout>}
      {!read.recipient && <Callout kind="warning">{TEXT.noRecipient}</Callout>}
      <Facts read={read} />
      {hook.notice?.kind === 'error' && <Callout kind="problem">{hook.notice.text}</Callout>}
      <section className="reminder__main" aria-label="The reminder">
        {main}
      </section>
      <Delivery read={read} hook={hook} />
      {lines.length > 0 && (
        <ul className="reminder__timing" aria-label="Follow-up">
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <History history={read.history} now={hook.now} />
    </>
  );
}

function Loaded({ caseId, issueId }: { caseId: string; issueId: number }) {
  const hook = useReminder(caseId, issueId);
  const { state } = hook;
  usePhoneBack({ label: 'Payments', href: PAYMENTS_PATH });
  let content;
  if (state.status === 'loading') content = <Skeleton widths={[90, 60, 80, 50]} />;
  else if (state.status === 'error') {
    const { error } = state;
    if (error.kind === 'unauthenticated') content = <SignedOutState pathname={`/finance/payments/${caseId}/invoices/${issueId}/reminder`} />;
    else if (error.kind === 'forbidden') content = <NotFound message={TEXT.noAccess} />;
    else if (error.kind === 'not_found') content = <NotFound message={error.message} />;
    else content = <WorkErrorCard message={error.message} error={error} onRetry={hook.retry} />;
  } else content = <Body read={state.body} hook={hook} />;
  return (
    <div className="reminder">
      <Breadcrumb className="reminder__eyebrow" items={[{ label: 'Finance', href: '/my-work' }, { label: 'Payments', href: PAYMENTS_PATH }, { label: 'Reminder' }]} />
      <PageTitle size={36} phoneSize={26}>
        Payment reminder
      </PageTitle>
      {state.status === 'ready' && <Back />}
      {content}
    </div>
  );
}

/** The route's ids come from the address: an id that is not a uuid and a whole number is not found, with no request made. */
export function ReminderView({ caseId, issueId }: { caseId: string; issueId: string }) {
  if (!validIds(caseId, issueId)) {
    return (
      <div className="reminder">
        <NotFound message="This invoice could not be found." />
      </div>
    );
  }
  return <Loaded caseId={caseId} issueId={Number(issueId)} />;
}
