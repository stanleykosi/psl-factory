'use client';
/* eslint-disable no-restricted-syntax -- the boards draw the report's sections as growing text boxes in a row (labelled by aria-label), which the shared fields, which always show a label above, cannot draw */

// F-89, then 10 Dec 2026 (L10 boards): the weekly client report is four stations, one on screen at a time. The week (what Tola collected, read
// only), the update (Tola's words, edited by clicking into them, and asking Tola to write it), the PMO Lead's review (what changed from Tola's
// update, the report as the client will see it, and the decision) and the send (who gets it, and the PM's record of the send). Which station is
// on screen is the work page's (useViewedStation); which verdicts are offered and whether the update can be corrected are the readback's
// answers, the page has no rule about who may act. Sending, locking and error words are useWorkCommand's. Nothing is said as done from the
// answer to a press: the stations and the state change only when the re-read shows it.
import { useEffect, useRef, useState, type ReactNode } from 'react';

import type { LiveWeeklyReport } from '@/api/types';
import { AgentAvatar, Button, Callout, formatDate, formatDateTime, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { periodWords } from '@/features/leadership-report/model';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { safeHref } from '@/features/work-item/live/model';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { makeCommand, type CommandDescriptor, type LineActionsProps } from './adapter';
import { WORK_COMMAND_TEXT, useWorkCommand } from './useWorkCommand';

import '@/features/stations/stations.css';
import './weekly-stations.css';

type Station = 'week' | 'update' | 'review' | 'publish';
type Readback = LiveWeeklyReport;
const STATIONS: Station[] = ['week', 'update', 'review', 'publish'];
const PARTS = ['status', 'risks', 'timeline', 'next_steps'] as const;
const NAMES: Record<string, string> = { executive_summary: 'Summary', scope: 'Scope', status: 'Status', timeline: 'Timeline', risks: 'Risks', dependencies: 'Dependencies', next_steps: 'Next steps' };
const name = (key: string) => NAMES[key] ?? key;
const GROUPS = [
  ['meetings', 'Meeting'],
  ['actions', 'Action'],
  ['milestones', 'Milestone'],
  ['issues', 'Issue'],
  ['changes', 'Change'],
] as const;
const HOW = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];
const PSL_TO_CONFIRM = 'PSL to confirm';
const NOT_RECORDED = 'Not recorded';
const PART_LIMIT = 10000;
const REASON_LIMIT = 2000;
const NOTE_LIMIT = 4000;
const IDS = ['weekly-report.correct', 'weekly-report.approve', 'weekly-report.return', 'weekly-report.reject'];
const LOCKED = 'Check the page before trying again.';
const NO_DRAFT = 'Tola’s update isn’t ready yet.';
const today = () => new Date().toISOString().slice(0, 10);
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const cited = (n: number) => `${n} ${n === 1 ? 'record' : 'records'} cited`;
const was = (text: string) => `“${text.length > 48 ? `${text.slice(0, 47)}…` : text.trim() === '' ? NOT_RECORDED : text}”`;
const words = (text: string) => (text.trim() === '' ? 0 : text.trim().split(/\s+/).length);
const day = (at: string | null) => (at ? new Date(at).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Africa/Lagos' }).replace(',', '') : NOT_RECORDED);

/** The station on screen when the work page does not say (its tracking read is not in). */
function stationOf(report: Readback): Station {
  if (report.review_verdicts.length > 0) return 'review';
  if (report.document_version_id === null || report.return_review_id !== null) return 'update';
  return report.sending?.sent || report.recipients.length > 0 || report.deck_url ? 'publish' : 'review';
}

/** One section of the report as the page draws it: the update's editable text where the reader may change it, else the document's. */
type Row = { key: string; name: string; text: string; evidence: number | null; editable: boolean };

function reportRows(report: Readback): Row[] {
  const editable = report.editable_parts;
  const shown = report.preview?.sections ?? [];
  const keys = shown.length > 0 ? shown.map((s) => s.key) : editable ? [...PARTS] : [];
  return keys.map((key) => {
    const own = editable?.[key as (typeof PARTS)[number]];
    return { key, name: name(key), text: own?.text ?? shown.find((s) => s.key === key)?.text ?? '', evidence: own ? own.evidence_ids.length : null, editable: own !== undefined };
  });
}

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

export function WeeklyReportActions({ readback: report, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(report);
  const [note, setNote] = useState('');
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [last, setLast] = useState<string | null>(null);
  const [template, setTemplate] = useState('');
  const [objective, setObjective] = useState('');
  const [dependencies, setDependencies] = useState('');
  const [to, setTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(today());
  const [answer, setAnswer] = useState('');
  const [answeredOn, setAnsweredOn] = useState(today());

  const byId = (id: string) => commands.find((c) => c.id === id);
  const correct = byId(IDS[0]);
  const sentCmd = byId('weekly-report.sent');
  const answerCmd = byId('weekly-report.client_answer');
  const offered = IDS.slice(1).map(byId).filter((c): c is CommandDescriptor => !!c);
  const approveHeld = report.review_verdicts.includes('approve') && report.document_version_id !== null && !byId(IDS[1]);
  const locked = IDS.some((id) => send.lockedReason(id) !== null);
  const templates = report.template_options ?? [];
  const templateId = template ? parseInt(template, 10) : templates.length === 1 ? templates[0].id : 0;
  const prepare = makeCommand({
    id: 'weekly-report.prepare',
    label: 'Prepare weekly report',
    url: `/api/v1/work/${ctx.workId}/weekly-report/prepare`,
    tokens: { expected_revision: report.expected_revision, case_revision: report.case_revision },
    action: null,
    successStatuses: [200],
  });
  const writing = report.writing;
  const pendingWriting = writing?.state === 'queued' || writing?.state === 'writing';
  const awaitingDelivery = !!report.deck_url && (ctx.state === 'waiting' || ctx.state === 'ready' || ctx.state === 'processing') && (!report.recipients.length || report.recipients.some((r) => r.receipt_id === null));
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

  const reference = useReference([
    {
      key: 'sources',
      label: 'Sources used',
      body: (
        <>
          {report.citations?.length ? <ul>{report.citations.map((c) => <li key={c}>{c}</li>)}</ul> : <p className="st-foot">No sources are listed for this report yet.</p>}
          {report.activity_sources?.map((feed) => (
            <p key={feed.id} className="st-foot">
              {feed.label} · {feed.state} · {feed.count ?? 'Unknown'} items. Last successful check {feed.last_success ? formatDayTime(feed.last_success) : 'pending'}.
            </p>
          ))}
        </>
      ),
    },
  ]);

  const rows = reportRows(report);
  const parts = report.editable_parts;
  const canEdit = !!correct && !!parts && report.can_correct;
  const heldReason = (c: CommandDescriptor | undefined, none: string) => (c ? (c.disabledReason ?? (ctx.revision === null ? none : send.lockedReason(c.id) ? LOCKED : null)) : none);
  const correctHeld = heldReason(correct, 'This report can’t be corrected now.');
  const text = (r: Row) => texts[r.key] ?? r.text;
  const changedRows = rows.filter((r) => r.editable && text(r) !== r.text);
  const tooLong = rows.find((r) => r.editable && text(r).length > PART_LIMIT);
  const blank = rows.find((r) => r.editable && text(r).trim() === '');
  const reasonError = reason.trim() === '' ? 'Say why you are changing it.' : reason.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null;
  const saveHeld = correctHeld ?? (changedRows.length === 0 ? 'Change a section first.' : blank ? `${blank.name} can’t be blank.` : tooLong ? `${tooLong.name} is over ${PART_LIMIT} characters.` : reasonError);

  const press = async (command: CommandDescriptor, inputs: Record<string, unknown>) => {
    setLast(command.id);
    return send.run(command, inputs);
  };
  // the update goes back with the parts as typed, each still citing the records it cited
  const correction = (typed: Record<string, string>, why: string) => ({
    draft_id: report.draft?.id ?? null,
    selection: { ...report.selection, content_id: null },
    parts: Object.fromEntries(PARTS.map((key) => [key, { text: typed[key] ?? parts![key].text, evidence_ids: parts![key].evidence_ids }])),
    reason: why,
  });
  const save = async () => {
    if (!correct || !parts || saveHeld !== null) return;
    if ((await press(correct, correction(Object.fromEntries(rows.filter((r) => r.editable).map((r) => [r.key, text(r)])), reason))) === 'sent') {
      setTexts({});
      setReason('');
    }
  };
  // the existing correction, with the words as they are: the server takes a fresh snapshot of the week's records
  const reviewSources = () => {
    if (correct && parts && correctHeld === null) void press(correct, correction({}, 'Reviewed the sources that changed.'));
  };
  const decide = async (command: CommandDescriptor) => {
    const approving = command.id === IDS[1];
    if (!approving && note.trim() === '') return;
    if ((await press(command, { note: note.trim() === '' ? 'Approved.' : note })) === 'sent') setNote('');
  };
  const sendRecord = async () => {
    if (!sentCmd) return;
    await press(sentCmd, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn });
  };
  const askTola = () => void press(prepare, { template_id: templateId, objective, dependencies });

  const notice = send.notice;
  const done = notice?.kind === 'success' ? notice.text.replace(/^Done\./, last === IDS[0] ? 'Your update was sent for review.' : 'Recorded.') : null;
  useToastWhen(done);
  const problem = notice?.kind === 'error' ? notice : null;
  const deciding = last !== null && IDS.slice(1).includes(last);
  const stale = problem?.text === WORK_COMMAND_TEXT.changed && deciding;
  const problemText = problem ? (problem.detail ? `${problem.text} ${problem.detail}` : problem.text) : null;
  const disabled = send.busy || locked;

  const sourcesBox = report.sources_changed && (
    <div className="wk-sources" role="group" aria-label="The records changed">
      <p>
        <strong>Sources changed since Tola drafted.</strong>{' '}
        {correct && parts ? 'Refresh the report: Tola redrafts it from the records as they are now, and it goes back to the PMO Lead for a new review.' : 'The project’s PM refreshes the report, then it goes back to the PMO Lead.'}
      </p>
      {report.next_action.startsWith('Changed since') && <p>{report.next_action.replace(/ Refresh the report; it goes back to the PMO Lead\.$/, '')}</p>}
      {correct && parts && (
        <Button kind="primary" disabled={send.busy || correctHeld !== null} reason={correctHeld} busy={send.pending === correct.id && last === IDS[0]} busyLabel="Working…" onClick={reviewSources}>
          Refresh the report
        </Button>
      )}
    </div>
  );
  const common = { report, phone, reference: reference.links, sources: sourcesBox || null };
  const printed = report.preview && <PrintedReport report={report} />;

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {problemText && (
          <Callout kind="problem">
            <span role="alert">{problemText}</span>
          </Callout>
        )}
        {station === 'week' && <WeekStation {...common} />}
        {station === 'update' && (
          <UpdateStation
            {...common}
            rows={rows}
            text={text}
            onText={(key, value) => setTexts({ ...texts, [key]: value })}
            changed={changedRows.length}
            canEdit={canEdit}
            blocked={report.can_correct && correct?.disabledReason ? correct.disabledReason : null}
            reason={reason}
            onReason={setReason}
            save={canEdit ? { label: correct.label, held: saveHeld, busy: send.pending === correct.id && last === IDS[0], disabled: disabled, onClick: () => void save() } : null}
            ask={templates.length > 0 && !pendingWriting ? { templates: templates.map((t) => ({ value: String(t.id), label: t.name })), template: templateId ? String(templateId) : null, onTemplate: setTemplate, objective, onObjective: setObjective, dependencies, onDependencies: setDependencies, held: !templateId ? 'Choose a template first.' : send.lockedReason(prepare.id) ? LOCKED : null, onClick: askTola, disabled: send.busy } : null}
          />
        )}
        {station === 'review' && (
          <ReviewStation
            {...common}
            rows={rows}
            printed={printed}
            offered={offered}
            note={note}
            onNote={setNote}
            held={approveHeld}
            busy={send.busy || locked}
            pending={(id) => send.pending === id && deciding}
            onDecide={(c) => void decide(c)}
            stale={stale}
          />
        )}
        {station === 'publish' && (
          <SendStation
            {...common}
            printed={printed}
            record={sentCmd && report.sending?.can_record_sent ? { to, onTo: setTo, how, onHow: setHow, where, onWhere: setWhere, sentOn, onSentOn: setSentOn, held: to.trim() === '' ? 'Say who it was sent to.' : sentOn === '' ? 'Say when it was sent.' : (send.lockedReason(sentCmd.id) ?? sentCmd.disabledReason ?? null), busy: send.pending === sentCmd.id, disabled: send.busy, onClick: () => void sendRecord() } : null}
            answerForm={answerCmd && report.sending?.can_record_answer ? { answer, onAnswer: setAnswer, answeredOn, onAnsweredOn: setAnsweredOn, held: answer.trim() === '' ? 'Write the answer.' : (answerCmd.disabledReason ?? send.lockedReason(answerCmd.id) ?? null), busy: send.pending === answerCmd.id, disabled: send.busy, onClick: () => void press(answerCmd, { answer: answer.trim(), answered_on: answeredOn }).then(() => setAnswer('')) } : null}
          />
        )}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { report: Readback; phone: boolean; reference: ReactNode; sources: ReactNode };

const periodOf = (report: Readback) => periodWords(report.selection);

/** A count of records or words, never an amount. */
function countAll(counts: number[]) {
  let sum = 0;
  for (const n of counts) sum += n;
  return sum;
}

// --- station 1: the week -----------------------------------------------------------------------------------------------------

function WeekStation({ report, phone, reference, sources }: Common) {
  const week = report.week ?? null;
  const gathered = report.document_version_id !== null || week !== null;
  const total = week ? countAll(GROUPS.map(([key]) => week[key].count)) : null;
  const lines: ReceiptLine[] = [
    { key: 'kept', label: 'Records kept', value: total ?? NOT_RECORDED },
    ...GROUPS.map(([key, label]): ReceiptLine => ({ key, label: `${label}s`, value: week ? week[key].count : NOT_RECORDED })),
  ];
  return (
    <StationLayout
      id="station-week"
      label="The week"
      title={who(phone ? <span><strong>Tola gathered it.</strong> {periodOf(report)}</span> : `${periodOf(report)} · Tola gathered it`)}
      badge={gathered ? <Tag tone="done">GATHERED</Tag> : <Tag tone="agent">TOLA IS WORKING</Tag>}
      work={
        <>
          {sources}
          <ColHead title="Records collected for the week" note={report.collected_at ? `Collected from current records on ${formatDayTime(report.collected_at)}` : periodOf(report)} />
          {week ? (
            GROUPS.flatMap(([key, label]) =>
              week[key].items.map((item) => (
                <FieldRow key={`${key}-${item.id}`} label={label} why={item.evidence_id !== null ? 'This record is dated inside the week, so Tola read it, and the report cites it.' : 'This record is dated inside the week, so Tola read it. The report does not cite it by itself.'}>
                  <RowText label={label}>
                    {item.label}
                    {item.at && <span className="wk-when"> · {day(item.at)}</span>}
                  </RowText>
                </FieldRow>
              )),
            )
          ) : (
            <p className="st-foot">{report.next_action || 'Tola is collecting the week’s records.'}</p>
          )}
          {week && GROUPS.some(([key]) => week[key].count > week[key].items.length) && <p className="st-foot">Only the first 25 of each kind are listed here. The counts on the right are all of them.</p>}
          <p className="st-foot">Choosing which records Tola uses, or putting one back, is {PSL_TO_CONFIRM}. Unknown is never shown as zero.</p>
        </>
      }
      receipt={<Receipt title="The week · updates as you change" lines={lines} card={phone} note={gathered ? 'Tola collected these records by herself. Nothing to confirm here.' : 'Tola is collecting the week’s records.'} reference={reference} />}
    />
  );
}

// --- station 2: the update ---------------------------------------------------------------------------------------------------

type Save = { label: string; held: string | null; busy: boolean; disabled: boolean; onClick: () => void };
type Ask = { templates: { value: string; label: string }[]; template: string | null; onTemplate: (v: string) => void; objective: string; onObjective: (v: string) => void; dependencies: string; onDependencies: (v: string) => void; held: string | null; onClick: () => void; disabled: boolean };

function UpdateStation({ report, phone, reference, sources, rows, text, onText, changed, canEdit, blocked, reason, onReason, save, ask }: Common & { rows: Row[]; text: (r: Row) => string; onText: (key: string, value: string) => void; changed: number; canEdit: boolean; blocked: string | null; reason: string; onReason: (v: string) => void; save: Save | null; ask: Ask | null }) {
  const written = rows.length > 0;
  const writing = report.writing;
  const lines: ReceiptLine[] = [
    { key: 'sections', label: 'Sections', value: rows.length },
    { key: 'words', label: 'Words', value: countAll(rows.map((r) => words(text(r)))) },
    { key: 'changed', label: 'Changed by you', value: changed },
    { key: 'overall', label: 'Overall colour', value: PSL_TO_CONFIRM },
    { key: 'goes', label: 'Goes to', value: 'The PMO Lead' },
  ];
  const action: PrimaryAction | undefined = save ? { label: save.label, reason: save.held, busy: save.busy, busyLabel: 'Working…', disabled: save.disabled, onClick: save.onClick } : undefined;
  const status = writing ? (writing.state === 'queued' ? 'Tola is waiting to write the update.' : writing.state === 'writing' ? 'Tola is writing from the project records.' : writing.state === 'failed' ? writing.message : null) : null;
  return (
    <StationLayout
      id="station-update"
      label="The update"
      title={who(written ? (phone ? <span><strong>Tola’s update.</strong> {canEdit ? 'Change anything' : 'Read only'}</span> : `Tola’s weekly update · ${canEdit ? 'change anything' : 'read only'}`) : 'Tola is writing the update')}
      badge={changed > 0 ? <Tag tone="person">{changed} CHANGED</Tag> : undefined}
      work={
        <>
          {sources}
          {status && <p className="st-foot" role="status">{status}</p>}
          {written ? (
            <>
              <ColHead title="The update" note={canEdit ? 'Edit the words.' : plural(rows.length, 'section', 'sections')} />
              {rows.map((r) => {
                const typed = text(r);
                const edited = r.editable && typed !== r.text;
                const notes = report.review_notes.filter((n) => n.section === r.key).map((n) => n.text);
                return (
                  <FieldRow
                    key={r.key}
                    label={r.name}
                    why={`${r.evidence !== null ? `${cited(r.evidence)}. ` : ''}Tola wrote this from the week’s records.`}
                    quote={notes.length > 0 ? notes.join(' ') : null}
                    changed={edited ? { was: was(r.text) } : null}
                  >
                    <textarea className="wk-area" aria-label={r.name} readOnly={!canEdit || !r.editable} maxLength={PART_LIMIT + 1} value={typed} onChange={(e) => onText(r.key, e.target.value)} />
                  </FieldRow>
                );
              })}
              {canEdit && (
                <>
                  <ColHead title="Why you are changing it" note="Needed to send it for review" />
                  <FieldRow label="Reason for the change">
                    <RowInput label="Reason for the change" maxLength={REASON_LIMIT + 1} value={reason} onChange={onReason} />
                  </FieldRow>
                </>
              )}
              <p className="st-foot">{canEdit ? 'Sending it for review gives your wording back to Tola, who assembles the report again from it. Nothing goes to the client from here. The colour for each area and the overall colour are PSL to confirm.' : 'The words are read from the report as Tola wrote it. Only the project’s PM can change them.'}</p>
            </>
          ) : (
            !ask && <p className="st-foot">{report.next_action || NO_DRAFT}</p>
          )}
          {blocked && <p className="st-foot">{blocked}</p>}
          {ask && (
            <>
              <ColHead title="Ask Tola to write it" note="From the week’s records" />
              {ask.templates.length > 1 && (
                <FieldRow label="Client report template">
                  <ChoiceGroup label="Client report template" choices={ask.templates} value={ask.template} onChange={ask.onTemplate} />
                </FieldRow>
              )}
              <FieldRow label="Objectives (optional)">
                <textarea className="wk-area" aria-label="Client-facing objectives from the agreed plan (optional)" value={ask.objective} onChange={(e) => ask.onObjective(e.target.value)} />
              </FieldRow>
              <FieldRow label="Dependencies (optional)">
                <textarea className="wk-area" aria-label="Dependencies from the agreed plan (optional)" value={ask.dependencies} onChange={(e) => ask.onDependencies(e.target.value)} />
              </FieldRow>
              <div className="st-choicerow">
                <Button kind="secondary" disabled={ask.disabled || ask.held !== null} reason={ask.held} onClick={ask.onClick}>
                  Ask Tola to write it
                </Button>
              </div>
            </>
          )}
        </>
      }
      receipt={<Receipt title="Update · updates as you change" lines={lines} card={phone} action={action} note={canEdit ? 'Records you and the time when you send it for review. Nothing to upload.' : written ? 'Waiting for the report to be reviewed.' : 'Tola is writing the update. Nothing is needed from you now.'} reference={reference} />}
    />
  );
}

// --- station 3: the review ---------------------------------------------------------------------------------------------------

const BUTTONS: Record<string, string> = { 'weekly-report.approve': 'Approve', 'weekly-report.return': 'Return', 'weekly-report.reject': 'Refuse' };
const HELD = 'The report text isn’t available here yet, so it can’t be approved from this page.';

function ReviewStation({ report, phone, reference, sources, rows, printed, offered, note, onNote, held, busy, pending, onDecide, stale }: Common & { rows: Row[]; printed: ReactNode; offered: CommandDescriptor[]; note: string; onNote: (v: string) => void; held: boolean; busy: boolean; pending: (id: string) => boolean; onDecide: (c: CommandDescriptor) => void; stale: boolean }) {
  const changes = report.changes ?? null;
  const mine = offered.length > 0;
  const checks = report.source_checks;
  const noteHeld = note.trim() === '' ? 'Write a reason to return or refuse it.' : null;
  const buttons: PrimaryAction[] = offered.map((c) => ({
    label: BUTTONS[c.id] ?? c.label,
    kind: c.id === 'weekly-report.approve' ? 'primary' : c.id === 'weekly-report.reject' ? 'reject' : 'secondary',
    reason: c.disabledReason ?? (c.id === 'weekly-report.approve' ? null : noteHeld),
    busy: pending(c.id),
    busyLabel: 'Working…',
    disabled: busy,
    onClick: () => onDecide(c),
  }));
  const [first, ...more] = buttons;
  const sent = report.sending?.sent ?? null;
  const decided = report.recipients.length > 0 || sent !== null || !!report.deck_url;
  const chain = [
    { key: 'pm', state: report.preview ? 'done' : 'todo', who: 'PM', words: report.preview ? `Sent for review${report.preview ? ` · version ${report.preview.number}` : ''}` : 'Writing the update' },
    { key: 'lead', state: decided ? 'done' : mine ? 'you' : 'todo', who: 'PMO Lead', words: decided ? 'Approved' : mine ? 'Your approval is needed' : 'Waiting for the review' },
    { key: 'send', state: sent ? 'done' : 'todo', who: 'PM', words: sent ? 'Sent to the client' : 'Sends it to the client after approval' },
  ];
  const download = report.preview && (
    <Button kind="secondary" className="wk-download" onClick={() => window.print()}>
      Download PDF
    </Button>
  );
  return (
    <StationLayout
      id="station-review"
      label="PMO Lead review"
      title={who(phone ? <span><strong>Read only.</strong> What changed from Tola’s update</span> : 'What changed · read only')}
      badge={decided ? <Tag tone="done">APPROVED</Tag> : mine ? <Tag tone="person">YOUR TURN</Tag> : undefined}
      work={
        <>
          {sources}
          {report.preview ? (
            <>
              {changes ? (
                <>
                  <ColHead title="What changed from Tola’s update" note={`${plural(changes.items.length, 'change', 'changes')} · ${changes.by}, ${formatDayTime(changes.at)}`} />
                  {changes.items.map((c) => (
                    <FieldRow key={c.section} label={name(c.section)} why={changes.reason || undefined}>
                      <span className="wk-pair" role="group" aria-label={`${name(c.section)} changed`}>
                        <small>Tola wrote</small>
                        <p>{c.was.trim() === '' ? NOT_RECORDED : c.was}</p>
                        <small>{changes.by} changed to</small>
                        <p>{c.now.trim() === '' ? NOT_RECORDED : c.now}</p>
                      </span>
                    </FieldRow>
                  ))}
                </>
              ) : (
                <ColHead title="Kept as Tola wrote it" note="Nothing was changed" />
              )}
              <ColHead title="The report as the client will see it" note={plural(rows.length, 'section', 'sections')} />
              {rows.map((r) => {
                const notes = report.review_notes.filter((n) => n.section === r.key).map((n) => n.text);
                return (
                  <FieldRow key={r.key} label={r.name} why="Tola wrote this from the week’s records." quote={notes.length > 0 ? notes.join(' ') : null}>
                    <RowText label={r.name}>
                      <span className="wk-text">{r.text.trim() === '' ? NOT_RECORDED : r.text}</span>
                    </RowText>
                  </FieldRow>
                );
              })}
              {checks && (
                <>
                  <ColHead title="Check the draft against the project records" note={checks.token === null ? 'Still running' : undefined} />
                  {checks.details.map((detail) => (
                    <div key={detail} className="st-line">
                      <span className="st-line__body">
                        {detail.split('\n').map((line, i) => (
                          <span key={i}>{line}</span>
                        ))}
                      </span>
                    </div>
                  ))}
                </>
              )}
              {report.final_checks?.map((check, i) => (
                <p key={i} className="st-foot">
                  Final automated check · {check.state === 'complete' ? 'Complete' : check.state === 'failed' ? 'Needs attention' : 'In progress'}. {check.message}
                </p>
              ))}
              {report.review_notes.some((n) => !rows.some((r) => r.key === n.section)) && <p className="st-foot">{report.review_notes.filter((n) => !rows.some((r) => r.key === n.section)).map((n) => n.text).join(' ')}</p>}
              {stale && !mine && note.trim() !== '' && <TextArea label="Your unsent note" readOnly value={note} onChange={() => undefined} />}
              {printed}
            </>
          ) : (
            <p className="st-foot">{report.document_version_id === null ? NO_DRAFT : 'The report’s text isn’t available to you here.'}</p>
          )}
          {held && <p className="st-foot">{HELD}</p>}
        </>
      }
      receipt={
        <Receipt
          title={mine ? 'PMO Lead review · your turn' : 'PMO Lead review'}
          lead={
            report.preview ? (
              <>
                <p className="sl-label">What the client will see</p>
                {download}
              </>
            ) : undefined
          }
          card={phone}
          action={first}
          more={more}
          note={mine ? 'Records you and the time. Return sends it back to the PM with your reason, and Tola rewrites.' : decided ? 'Approved. The PM sends it to the client.' : 'Waiting for the PMO Lead to review the report.'}
          reference={reference}
        >
          <ol className="wk-chain" aria-label="Review">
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

// --- station 4: send to the client -------------------------------------------------------------------------------------------

type Record_ = { to: string; onTo: (v: string) => void; how: string; onHow: (v: string) => void; where: string; onWhere: (v: string) => void; sentOn: string; onSentOn: (v: string) => void; held: string | null; busy: boolean; disabled: boolean; onClick: () => void };
type AnswerForm = { answer: string; onAnswer: (v: string) => void; answeredOn: string; onAnsweredOn: (v: string) => void; held: string | null; busy: boolean; disabled: boolean; onClick: () => void };

function SendStation({ report, phone, reference, sources, printed, record, answerForm }: Common & { printed: ReactNode; record: Record_ | null; answerForm: AnswerForm | null }) {
  const sending = report.sending;
  const sent = sending?.sent ?? null;
  const receipts = report.recipients.filter((r) => r.receipt_id !== null).length;
  const status = sent ? `Sent · ${formatDate(sent.sent_on)}` : receipts > 0 ? `Sent · ${receipts} of ${report.recipients.length} receipts` : 'Not sent';
  const approved = !!report.deck_url;
  const lines: ReceiptLine[] = [
    { key: 'recipients', label: 'Recipients', value: report.recipients.length },
    { key: 'receipts', label: 'Receipts recorded', value: receipts },
    { key: 'sentto', label: 'Sent to', value: sent ? sent.to : NOT_RECORDED },
    { key: 'status', label: 'Status', value: status },
  ];
  const action: PrimaryAction | undefined = record ? { label: 'Record that it was sent', reason: record.held, busy: record.busy, busyLabel: 'Working…', disabled: record.disabled, onClick: record.onClick } : undefined;
  const deck = safeHref(report.deck_url);
  return (
    <StationLayout
      id="station-send"
      label="Send to the client"
      title={who(sent ? 'Sent to the client' : 'Send the weekly update')}
      badge={sent ? <Tag tone="done">SENT</Tag> : approved ? <Tag tone="done">APPROVED</Tag> : undefined}
      work={
        <>
          {sources}
          <ColHead title="Who gets it" note={report.recipients.length > 0 ? plural(report.recipients.length, 'person', 'people') : 'The contacts on the project'} />
          {report.recipients.length > 0 ? (
            report.recipients.map((r, i) => (
              <div key={i} className="st-line">
                <span className="st-line__body">
                  <strong>{r.name}</strong>
                  <span>{r.status.charAt(0).toUpperCase() + r.status.slice(1)}</span>
                </span>
                <span className={r.receipt_id === null ? 'st-note' : 'st-line__mark'}>{r.receipt_id === null ? 'No receipt yet' : '✓'}</span>
                {r.recorded_at && <span className="st-line__when">{formatDateTime(r.recorded_at)}</span>}
              </div>
            ))
          ) : (
            <p className="st-foot">{approved ? 'The report is approved. Who it goes to is set by the project’s contacts.' : 'The recipients appear here once the report is approved.'}</p>
          )}
          {record && (
            <>
              <ColHead title="Record that you sent it" note="After you send the approved report yourself" />
              <FieldRow label="Who it was sent to">
                <RowInput label="Who it was sent to" maxLength={160} value={record.to} onChange={record.onTo} />
              </FieldRow>
              <FieldRow label="How">
                <ChoiceGroup label="How" choices={HOW} value={record.how} onChange={record.onHow} />
              </FieldRow>
              <FieldRow label="Where">
                <RowInput label="Where (address, link or place), optional" maxLength={300} value={record.where} onChange={record.onWhere} />
              </FieldRow>
              <FieldRow label="Date sent">
                <RowInput label="Date sent" type="date" value={record.sentOn} onChange={record.onSentOn} />
              </FieldRow>
            </>
          )}
          {sent && (
            <FieldRow label="Sent">
              <RowText label="Sent">
                Sent to {sent.to} by {sent.how}
                {sent.where ? ` (${sent.where})` : ''} on {formatDate(sent.sent_on)}. Recorded by {sent.by}.
              </RowText>
            </FieldRow>
          )}
          {sending?.answers.map((a) => (
            <FieldRow key={a.id} label="The client’s answer">
              <RowText label="The client’s answer">
                “{a.text}” · {formatDate(a.answered_on)} · recorded by {a.by}
              </RowText>
            </FieldRow>
          ))}
          {answerForm && (
            <>
              <ColHead title="The client’s answer (optional)" note="Record what they said" />
              <FieldRow label="What the client said">
                <textarea className="wk-area" aria-label="What the client said" maxLength={2001} value={answerForm.answer} onChange={(e) => answerForm.onAnswer(e.target.value)} />
              </FieldRow>
              <FieldRow label="Date of the answer">
                <RowInput label="Date of the answer" type="date" value={answerForm.answeredOn} onChange={answerForm.onAnsweredOn} />
              </FieldRow>
              <div className="st-choicerow">
                <Button kind="secondary" disabled={answerForm.disabled || answerForm.held !== null} reason={answerForm.held} busy={answerForm.busy} busyLabel="Working…" onClick={answerForm.onClick}>
                  Record the answer
                </Button>
              </div>
            </>
          )}
          {deck && (
            <p className="st-foot">
              <a className="psl-link" href={deck}>
                Download approved PowerPoint
              </a>
            </p>
          )}
          <p className="st-foot">Choosing who gets a copy or skipping someone, the subject and the covering note, and sending by WhatsApp are {PSL_TO_CONFIRM}.</p>
          {printed}
        </>
      }
      receipt={<Receipt title="Send · updates as you change" lines={lines} card={phone} action={action} note={sent ? 'The record is kept with the report.' : record ? 'Records you, the time and who it went to. Nothing to upload.' : report.recipients.length > 0 ? 'The factory sends the approved report by itself. Nothing is needed from you now.' : (report.sending?.record_reason ?? 'The send is recorded here once the PMO Lead has approved the report.')} reference={reference} />}
    />
  );
}

// --- the report as a printed page --------------------------------------------------------------------------------------------

// The product has no PDF renderer for the weekly report, so the report's own sections are rendered as a page and "Download PDF" opens the
// browser's print window ("Save as PDF"). The page is hidden on screen and is the only thing a print shows.
function PrintedReport({ report }: { report: Readback }) {
  const preview = report.preview!;
  return (
    <article className="wk-doc" aria-label="Weekly client report, as the client will see it">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="wk-doc__logo" src="/psl-product-studio-logo.png" alt="Product Studio" />
      <h1 className="wk-doc__title">{preview.title}</h1>
      <p className="wk-doc__meta">
        {periodOf(report)} · Version {preview.number}
      </p>
      {preview.sections.map((s) => (
        <section key={s.key} className="wk-doc__section">
          <h2>{name(s.key)}</h2>
          <p>{s.text.trim() === '' ? NOT_RECORDED : s.text}</p>
        </section>
      ))}
    </article>
  );
}
