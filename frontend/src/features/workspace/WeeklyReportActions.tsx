'use client';

// F-89: the weekly report's own controls, drawn under its sections (the adapter's `Actions` slot): the report text and the
// agent's notes for the reviewer, the review block (Approve and send, Return with a note, Refuse) and the edit form after a
// return. Which verdicts and whether correcting is offered is the server's answer (commands are described by the adapter from
// `review_verdicts` and `can_correct`); the client has no rule about who may review. Sending, locking and error words are
// useWorkCommand's. The result is told from the re-read, never from the 200/201.
import { useEffect, useRef, useState } from 'react';

import type { LiveWeeklyReport } from '@/api/types';
import { Button, Callout, DateField, Select, TextArea, TextField, useToastWhen } from '@/components';

import { safeHref } from '@/features/work-item/live/model';
import { makeCommand, type CommandDescriptor, type LineActionsProps } from './adapter';
import { useWorkCommand } from './useWorkCommand';

const SECTION_NAMES: Record<string, string> = {
  executive_summary: 'Executive summary',
  scope: 'Scope',
  status: 'Status',
  timeline: 'Timeline',
  risks: 'Risks',
  dependencies: 'Dependencies',
  next_steps: 'Next steps',
};
const PARTS = [
  ['status', 'Status'],
  ['risks', 'Risks'],
  ['timeline', 'Timeline'],
  ['next_steps', 'Next steps'],
] as const;
const HOW = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];
const today = () => new Date().toISOString().slice(0, 10);
const IDS = ['weekly-report.correct', 'weekly-report.approve', 'weekly-report.return', 'weekly-report.reject'];
const PART_LIMIT = 10000;
const REASON_LIMIT = 2000;
const NOTE_LIMIT = 4000;
const HELD = 'The report text isn’t available here yet, so it can’t be approved from this page.';
const LOCKED = 'Check the page before trying again.';
const cited = (n: number) => `${n} ${n === 1 ? 'record' : 'records'} cited`;

const lines = (text: string) => <span className="wr-text">{text}</span>;

function ReportText({ report }: { report: LiveWeeklyReport }) {
  const { preview, review_notes: notes } = report;
  if (!preview) return null;
  const shown = new Set(preview.sections.map((s) => s.key));
  const noteList = (items: typeof notes) =>
    items.map((n, i) => (
      <p key={i} className="wr-note">
        <strong>Note from the review</strong> {lines(n.text)} <time dateTime={n.recorded_at}>{new Date(n.recorded_at).toLocaleString('en-GB')}</time>
      </p>
    ));
  const other = notes.filter((n) => !shown.has(n.section));
  return (
    <section className="wr-block" aria-label="The report">
      <h3 className="wr-head">
        The report: {preview.title}, version {preview.number}
      </h3>
      {preview.sections.map((s) => (
        <div key={s.key} className="wr-section">
          <h4 className="wr-sub">{SECTION_NAMES[s.key] ?? s.key}</h4>
          {lines(s.text)}
          {noteList(notes.filter((n) => n.section === s.key))}
        </div>
      ))}
      {other.length > 0 && (
        <div className="wr-section">
          <h4 className="wr-sub">Other notes</h4>
          {noteList(other).map((n, i) => (
            <div key={i}>{n}</div>
          ))}
        </div>
      )}
    </section>
  );
}

export function WeeklyReportActions({ readback: report, ctx, commands, reload, onAccessLost }: LineActionsProps<LiveWeeklyReport>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const [noteError, setNoteError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [parts, setParts] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [last, setLast] = useState<string | null>(null);
  const [to, setTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(today());
  const [answer, setAnswer] = useState('');
  const [answeredOn, setAnsweredOn] = useState(today());

  const byId = (id: string) => commands.find((c) => c.id === id);
  const correct = byId('weekly-report.correct');
  const sentCmd = byId('weekly-report.sent');
  const answerCmd = byId('weekly-report.client_answer');
  const reviews = IDS.slice(1).map(byId).filter((c): c is CommandDescriptor => !!c);
  const approveHeld = report.review_verdicts.includes('approve') && report.document_version_id !== null && !byId('weekly-report.approve');
  const locked = IDS.some((id) => send.lockedReason(id) !== null);
  const [template, setTemplate] = useState('');
  const [objective, setObjective] = useState('');
  const [dependencies, setDependencies] = useState('');
  const [draftNotes,setDraftNotes] = useState<Record<string,string>>({});
  const templates = report.template_options ?? [];
  const templateId = template ? parseInt(template, 10) : templates.length === 1 ? templates[0].id : 0;
  const prepare = makeCommand({ id:'weekly-report.prepare', label:'Prepare weekly report', url:'/api/v1/work/'+ctx.workId+'/weekly-report/prepare',
    tokens:{expected_revision:report.expected_revision, case_revision:report.case_revision},action:null,successStatuses:[200] });
  const writing = report.writing;
  const pendingWriting = writing?.state === 'queued' || writing?.state === 'writing';
  const awaitingDelivery = !!report.deck_url && (ctx.state === 'waiting' || ctx.state === 'ready' || ctx.state === 'processing')
    && (!report.recipients.length || report.recipients.some(recipient => recipient.receipt_id === null));
  const awaitingReview = pendingWriting || awaitingDelivery || (writing?.state === 'ready' && !report.document_version_id) || report.source_checks?.token === null;
  const pollingRef = useRef(false);
  useEffect(() => {
    if (!awaitingReview) return;
    let active = true;
    const tick = () => {
      if (!active || pollingRef.current || (typeof document !== 'undefined' && document.visibilityState === 'hidden')) return;
      pollingRef.current = true;
      void Promise.resolve(reload()).finally(() => {
        pollingRef.current = false;
      });
    };
    const timer = window.setInterval(tick, 8000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') tick();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [awaitingReview, reload]);
  const editable = report.editable_parts;
  const canEdit = !!correct && !correct.disabledReason && !!editable;
  const editBlocked = report.can_correct && correct?.disabledReason && (!editable || ctx.revision === null) ? correct.disabledReason : null;

  const text = (key: (typeof PARTS)[number][0]) => parts[key] ?? editable?.[key].text ?? '';
  const partErrors = PARTS.map(([key, label]) => {
    const v = text(key);
    return v.trim() === '' ? `${label} can’t be blank.` : v.length > PART_LIMIT ? `${label} is over ${PART_LIMIT} characters.` : null;
  });
  const reasonError = reason.trim() === '' ? 'Say why you are changing it.' : reason.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null;
  const formError = partErrors.find(Boolean) ?? reasonError;

  const press = async (command: CommandDescriptor, inputs: Record<string, unknown>) => {
    setLast(command.id);
    await send.run(command, inputs);
  };
  const review = (command: CommandDescriptor) => {
    if (note.trim() === '') {
      setNoteError('Write a note first.');
      return;
    }
    setNoteError(null);
    void press(command, { note });
  };
  const sendCorrection = () => {
    if (!correct || !editable || formError) return;
    void press(correct, {
      draft_id: report.draft?.id ?? null,
      selection: {...report.selection, content_id:null},
      parts: Object.fromEntries(PARTS.map(([key]) => [key, { text: text(key), evidence_ids: editable[key].evidence_ids }])),
      reason,
    });
  };

  // the words the re-read confirms, said once the press has been re-read
  const notice = send.notice;
  const done = notice?.kind === 'success' ? notice.text.replace(/^Done\./, last === 'weekly-report.correct' ? 'Your update was sent for review.' : 'Recorded.') : null;
  // D-151: what a press did is a toast; only a problem stays on the page as a Callout.
  useToastWhen(done);
  const button = (c: CommandDescriptor, kind: 'primary' | 'secondary' | 'reject', onClick: () => void, invalid = false) => {
    const lockedReason = send.lockedReason(c.id) ?? (locked ? LOCKED : null);
    const reasonText = c.disabledReason ?? lockedReason;
    return (
      <Button key={c.id} kind={kind} disabled={send.busy || invalid || reasonText !== null} busy={send.pending === c.id && !lockedReason} busyLabel="Working…" reason={reasonText} onClick={onClick}>
        {c.label}
      </Button>
    );
  };

  return (
    <div className="wr-actions">
      {writing && <p role="status">{writing.state === 'queued' ? 'Tola is waiting to write the report.' :
        writing.state === 'writing' ? 'Tola is writing from the project records.' :
        writing.state === 'ready' ? (report.document_version_id ? 'Tola has written this version.' : 'Tola has written the draft. Preparing the copy for PMO review.') : writing.message}</p>}
      {templates.length > 0 && !pendingWriting && <details aria-label="Prepare weekly report"><summary>{report.document_version_id ? 'Ask Tola to write it again, or add client-facing detail' : 'Add client-facing detail and ask Tola to write it'}</summary>
        {templates.length > 1 && <Select label="Client report template" placeholder="Choose a template" value={templateId ? String(templateId) : undefined}
          options={templates.map(t=>({ value: String(t.id), label: t.name }))} onChange={setTemplate} />}
        <TextArea label="Client-facing objectives from the agreed plan (optional)" value={objective} onChange={e=>setObjective(e.target.value)} />
        <TextArea label="Dependencies from the agreed plan (optional)" value={dependencies} onChange={e=>setDependencies(e.target.value)} />
        {PARTS.map(([key,label])=><TextArea key={key} label={`${label} (optional)`} value={draftNotes[key]??''} onChange={e=>setDraftNotes({...draftNotes,[key]:e.target.value})} />)}
        <p>Include the action owner and target date when known. Blank sections use the project records.</p>
        <Button kind="secondary" disabled={!templateId || pendingWriting || send.busy || !!send.lockedReason(prepare.id)} onClick={()=>void press(prepare,{template_id:templateId,objective,dependencies,notes:draftNotes})}>Ask Tola to write it</Button>
      </details>}
      <ReportText report={report} />
      {report.final_checks?.map((check, index) => <section key={index} className="wr-block" aria-label="Final automated check">
        <h3>Final automated check · {check.state === 'complete' ? 'Complete' : check.state === 'failed' ? 'Needs attention' : 'In progress'}</h3>
        <p>{check.message}</p>
        {check.checked_at && <p>Checked <time dateTime={check.checked_at}>{new Date(check.checked_at).toLocaleString('en-GB')}</time></p>}
        {check.generation && <details><summary>OpenRouter receipt</summary>{check.generation}</details>}
      </section>)}
      {report.citations?.length ? <details><summary>Sources used for this report</summary><ul>{report.citations.map(c=><li key={c}>{c}</li>)}</ul></details> : null}
      {safeHref(report.deck_url) && <a className="psl-link" href={safeHref(report.deck_url)!}>Download approved PowerPoint</a>}
      {report.activity_sources?.map((feed) => (
        <details key={feed.id} className="wr-block">
          <summary>{feed.label} · {feed.state} · {feed.count ?? 'Unknown'} items</summary>
          <p>Latest project information for staff review. Last successful check {feed.last_success ? new Date(feed.last_success).toLocaleString('en-GB') : 'pending'}.</p>
          <ul>{feed.items.map((item) => <li key={item.reference}>{item.reference} · {item.description} · {item.status}</li>)}</ul>
        </details>
      ))}
      {reviews.length > 0 && (
        <section className="wr-block" aria-label="Your review">
          <h3 className="wr-head">Your review</h3>
          <p className="wr-line">Approving sends this exact version to the client.</p>
          {report.source_checks && <div>
            <h4>Check the draft against the project records</h4>
            <ul>{report.source_checks.details.map(detail => <li key={detail}>{detail.split('\n').map((line, index) =>
              <p className="wr-line" key={index}>{line}</p>)}</li>)}</ul>
            {report.source_checks.token && <p>Include your decision on these checks in your review note.</p>}
          </div>}
          <TextArea label="Note" hint="Give a short reason for your decision" limit={NOTE_LIMIT} value={note} error={noteError ?? undefined} onChange={(e) => setNote(e.target.value)} />
          <div className="wr-buttons">{reviews.map((c) => button(c, c.id === 'weekly-report.approve' ? 'primary' : c.id === 'weekly-report.reject' ? 'reject' : 'secondary', () => review(c)))}</div>
        </section>
      )}
      {approveHeld && <p className="wr-line">{HELD}</p>}
      {canEdit && !editing && (
        <section className="wr-block" aria-label="Edit your update">
          <Button kind="secondary" onClick={() => setEditing(true)} disabled={send.busy}>
            Edit your update
          </Button>
        </section>
      )}
      {editBlocked && <p className="wr-line">{editBlocked}</p>}
      {canEdit && editing && editable && (
        <section className="wr-block" aria-label="Edit your update">
          <h3 className="wr-head">Edit your update</h3>
          <p className="wr-line">Edit your part, then Tola reassembles it and it goes back for review.</p>
          {PARTS.map(([key, label], i) => (
            <div key={key}>
              <TextArea label={label} limit={PART_LIMIT} value={text(key)} error={partErrors[i] ?? undefined} onChange={(e) => setParts({ ...parts, [key]: e.target.value })} />
              <p className="wr-line">{cited(editable[key].evidence_ids.length)}</p>
            </div>
          ))}
          <TextField label="Reason for the change" value={reason} error={reasonError ?? undefined} maxLength={REASON_LIMIT + 1} onChange={(e) => setReason(e.target.value)} />
          <div className="wr-buttons">
            {button(correct, 'primary', sendCorrection, !!formError)}
            <Button
              kind="secondary"
              disabled={send.busy}
              onClick={() => {
                setEditing(false);
                setParts({});
                setReason('');
              }}
            >
              Cancel
            </Button>
          </div>
        </section>
      )}
      {sentCmd && report.sending?.can_record_sent && (
        <section className="wr-block" aria-label="Record that the report was sent" id="station-send">
          <h3 className="wr-head">Record that the report was sent to the client</h3>
          <p className="wr-line">Sending from the factory is not set up for this project. Send the approved report yourself, then record it here.</p>
          <TextField label="Who it was sent to" value={to} maxLength={160} onChange={(e) => setTo(e.target.value)} />
          <Select label="How" options={HOW} value={how} onChange={setHow} placeholder="Choose" />
          <TextField label="Where (address, link or place)" optional value={where} maxLength={300} onChange={(e) => setWhere(e.target.value)} />
          <DateField label="Date sent" value={sentOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date sent can’t be in the future' : undefined)} onChange={setSentOn} />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || to.trim() === '' || sentOn === ''} reason={to.trim() === '' ? 'Say who it was sent to' : send.lockedReason(sentCmd.id)} busy={send.pending === sentCmd.id} busyLabel="Working…" onClick={() => void press(sentCmd, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn })}>
              Record that it was sent
            </Button>
          </div>
        </section>
      )}
      {!report.sending?.can_record_sent && report.sending?.mode === 'record' && !report.sending.sent && report.sending.record_reason && report.document_version_id !== null && <p className="wr-line">{report.sending.record_reason}</p>}
      {answerCmd && report.sending?.can_record_answer && (
        <section className="wr-block" aria-label="Record the client’s answer">
          <h3 className="wr-head">The client’s answer (optional)</h3>
          <TextArea label="What the client said" limit={2000} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <DateField label="Date of the answer" value={answeredOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date can’t be in the future' : undefined)} onChange={setAnsweredOn} />
          <div className="wr-buttons">
            <Button kind="secondary" disabled={send.busy || answer.trim() === ''} reason={answer.trim() === '' ? 'Write the answer' : null} busy={send.pending === answerCmd.id} busyLabel="Working…" onClick={() => void press(answerCmd, { answer: answer.trim(), answered_on: answeredOn }).then(() => setAnswer(''))}>
              Record the answer
            </Button>
          </div>
        </section>
      )}
      {notice?.kind === 'error' && (
        <Callout kind="problem">
          {notice.text}
          {notice.detail && <> {notice.detail}</>}
        </Callout>
      )}
    </div>
  );
}
