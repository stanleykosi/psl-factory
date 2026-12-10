'use client';
/* eslint-disable no-restricted-syntax -- the boards draw the report's sections as growing text boxes in a row (labelled by aria-label), which the shared fields, which always show a label above, cannot draw */

// F-122: the leadership report's own controls. 10 Dec 2026 (L11 boards): the report is four stations, one on screen at a time. The period
// (what Tola gathered, read only), the draft (the sections, edited by clicking into them), the review (the report as it will read, with the
// decision) and publish (who receives it and the receipts). Which station is on screen is the work page's (useViewedStation); which
// verdicts are offered and whether the draft can be corrected are the readback's answers, the page has no rule about who may act. Sending,
// locking and error words are useWorkCommand's, with the report's own words for the three answers a person must read differently. Nothing
// is said as done from the answer to a press: the stations and the state change only when the re-read shows it.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, formatDateTime, formatDayTime, Tag, TextArea, useIsPhone } from '@/components';
import { ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { StaffRecordsSteps } from '@/features/staff-records/StaffRecordsSteps';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { WORK_COMMAND_TEXT, useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { ReportDocument } from './ReportDocument';
import {
  correctionSections,
  correctionSelection,
  coverageWords,
  DOMAINS,
  documentName,
  draftSections,
  IDS,
  leadershipSections,
  NOTE_LIMIT,
  NOT_RECORDED,
  periodWords,
  REASON_LIMIT,
  receivedByAll,
  scopeWords,
  SECTION_LIMIT,
  stationOf,
  TEXT,
  VERDICTS,
  wordCount,
  type Coverage,
  type LeadershipReadback,
  type Station,
  type Verdict,
} from './model';

import '@/features/stations/stations.css';
import './leadership.css';

const STATIONS: Station[] = ['period', 'draft', 'review', 'publish'];
const PSL_TO_CONFIRM = 'PSL to confirm';
const cited = (n: number) => `${n} ${n === 1 ? 'record' : 'records'} cited`;
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const was = (text: string) => (text.length > 48 ? `${text.slice(0, 47)}…` : text);

/** One section of the report as the page draws it: the draft's editable text where the reader may change it, else the document's. */
type Row = { key: string; name: string; text: string; coverage: Coverage | null; evidence: number | null; editable: boolean };

function reportRows(report: LeadershipReadback): Row[] {
  const document = report.document?.sections ?? [];
  const editable = new Map((draftSections(report) ?? []).map((s) => [s.key, s]));
  const keys = document.length > 0 ? document.map((s) => s.key) : [...editable.keys()];
  return keys.map((key) => {
    const read = document.find((s) => s.key === key);
    const own = editable.get(key);
    return { key, name: documentName(key), text: own?.text ?? read?.text ?? '', coverage: own?.coverage ?? read?.coverage ?? null, evidence: own ? own.evidence_ids.length : null, editable: own !== undefined };
  });
}

const whyRow = (r: Row) =>
  r.key === 'executive_summary' ? 'The headline states the period, the scope and how many records the report covers.' : `${r.evidence !== null ? `${cited(r.evidence)}. ` : ''}${r.coverage ? `Coverage: ${coverageWords(r.coverage).toLowerCase()}.` : 'Coverage is not recorded.'}`;

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

export function LeadershipActions({ readback: report, ctx, commands, reload, onAccessLost }: LineActionsProps<LeadershipReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(report);
  const [note, setNote] = useState('');
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [last, setLast] = useState<'review' | 'correct' | null>(null);
  const reference = useReference([{ key: 'records', label: 'The report’s records', body: <>{leadershipSections(report, ctx).map((section) => <SectionView key={section.key} section={section} level={3} />)}</> }]);

  const review = commands.find((c) => c.id === IDS.review);
  const correct = commands.find((c) => c.id === IDS.correct);
  const offered = VERDICTS.filter(([verdict]) => report.review_verdicts.includes(verdict));
  const rows = reportRows(report);
  const sections = draftSections(report);
  // a null revision on the item means the page has no version to send with: nothing is pressed (useWorkCommand skips it)
  const decideReason = review ? (review.disabledReason ?? (ctx.revision === null ? TEXT.noDecide : send.lockedReason(review.id) ? TEXT.checkedWhat : null)) : TEXT.noDecide;
  const correctReason = correct ? (correct.disabledReason ?? (ctx.revision === null ? TEXT.noCorrect : send.lockedReason(correct.id) ? TEXT.checkedWhat : null)) : TEXT.noCorrect;
  const text = (r: Row) => texts[r.key] ?? r.text;
  const changedRows = rows.filter((r) => r.editable && text(r) !== r.text);
  const tooLong = rows.find((r) => r.editable && text(r).length > SECTION_LIMIT);
  const reasonError = reason.trim() === '' ? 'Say why you are changing it.' : reason.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null;
  const saveHeld = correctReason ?? (changedRows.length === 0 ? 'Change a section first.' : tooLong ? `${tooLong.name} is over ${SECTION_LIMIT} characters.` : reasonError);

  const decide = async (verdict: Verdict) => {
    if (!review || decideReason !== null) return;
    setLast('review');
    // the note is kept when the press is refused and cleared only when the write was accepted
    if ((await send.run(review, { verdict, note })) === 'sent') setNote('');
  };
  const save = async () => {
    if (!correct || saveHeld !== null || !sections) return;
    setLast('correct');
    const typed = Object.fromEntries(rows.filter((r) => r.editable).map((r) => [r.key, text(r)]));
    if ((await send.run(correct, { reason, selection: correctionSelection(report), sections: correctionSections(report, typed) })) === 'sent') {
      setTexts({});
      setReason('');
    }
  };

  // the report's own words for the answers that need them; any other problem reads as useWorkCommand says it
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const words = (() => {
    if (!notice) return null;
    const deciding = last === 'review';
    if (notice.text === WORK_COMMAND_TEXT.changed) return { text: deciding ? TEXT.decideChanged : TEXT.editChanged };
    if (notice.text === WORK_COMMAND_TEXT.uncertain && deciding) return { text: TEXT.decideLocked };
    // a 403 never shows the server's reason
    if (notice.text === 'You can’t do this.') return { text: deciding ? TEXT.decideDenied : 'You can’t edit this report.' };
    // a refused field shows the first field message
    if (notice.detail) return { text: notice.detail };
    return { text: notice.text };
  })();
  const stale = notice?.text === WORK_COMMAND_TEXT.changed && last === 'review';

  const monthly = report.kind === 'monthly_executive';
  const title = monthly ? 'Monthly leadership report' : 'Tuesday leadership update';
  const printed = report.document && <ReportDocument title={title} report={report} document={report.document} label={`${title}, as it will read`} />;
  const common = { report, phone, reference: reference.links };

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {words && (
          <Callout kind="problem">
            <span role="alert">{words.text}</span>
          </Callout>
        )}
        {station === 'period' && <PeriodStation {...common} />}
        {station === 'draft' && (
          <DraftStation
            {...common}
            rows={rows}
            text={text}
            onText={(key, value) => setTexts({ ...texts, [key]: value })}
            changed={changedRows.length}
            reason={reason}
            onReason={setReason}
            save={sections && correct && report.can_correct ? { held: saveHeld, busy: send.pending === correct.id, disabled: send.busy, onClick: () => void save() } : null}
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
            decideReason={decideReason}
            busy={send.busy}
            pending={review !== undefined && send.pending === review.id && last === 'review'}
            onDecide={(verdict) => void decide(verdict)}
            stale={stale}
          />
        )}
        {station === 'publish' && <PublishStation {...common} printed={printed} state={ctx.state} />}
        {station === 'review' && <StaffRecordsSteps staff={report.staff} commands={commands} send={send} />}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { report: LeadershipReadback; phone: boolean; reference: ReactNode };

// --- station 1: the period ---------------------------------------------------------------------------------------------------

function PeriodStation({ report, phone, reference }: Common) {
  const register = report.coverage.project_register;
  const counts = new Map(report.coverage.counts.map((c) => [c.domain, c.count]));
  const gathered = report.document_version_id !== null || report.document !== null || report.recipients.length > 0;
  const projects = report.coverage.projects;
  const leftOut = register.filter((p) => p.unavailable_domains.length > 0);
  const lines: ReceiptLine[] = [
    { key: 'projects', label: 'Projects included', value: projects },
    { key: 'left', label: 'Left out of some sources', value: leftOut.length },
    { key: 'records', label: 'Records gathered', sub: 'In the sources the report covers', value: report.coverage.counts.reduce((sum, c) => sum + c.count, 0) },
    { key: 'status', label: 'Status of projects', value: PSL_TO_CONFIRM },
    { key: 'money', label: 'Money in', value: PSL_TO_CONFIRM },
  ];
  return (
    <StationLayout
      id="station-period"
      label="The period"
      title={who(phone ? <span><strong>Tola gathered it.</strong> {scopeWords(report.coverage.scope)}</span> : `${scopeWords(report.coverage.scope)} · Tola gathered it`)}
      badge={gathered ? <Tag tone="done">GATHERED</Tag> : <Tag tone="agent">TOLA IS WORKING</Tag>}
      work={
        <>
          <ColHead title="The period" note={`Gathered from current records on ${formatDayTime(report.coverage.captured_at)}`} />
          <FieldRow label="Period" note="Set when the report was started">
            <RowText label="Period">{periodWords(report.selection)}</RowText>
          </FieldRow>
          <ColHead title="Projects and top risk" note={register.length > 0 ? plural(register.length, 'project', 'projects') : plural(projects, 'project', 'projects')} />
          {register.length > 0 ? (
            register.map((p) => (
              <FieldRow
                key={p.id}
                label={p.name}
                why={p.unavailable_domains.length > 0 ? `Some of this project’s records are not open to the person who started the report, so they are left out: ${p.unavailable_domains.join(', ')}.` : 'Tola read this project’s records for the period from the sources the report covers.'}
                note={p.unavailable_domains.length > 0 ? 'Some sources left out' : undefined}
              >
                <RowText label={`${p.name} status`}>Status: {PSL_TO_CONFIRM}</RowText>
              </FieldRow>
            ))
          ) : (
            <FieldRow label="Projects covered">
              <RowText label="Projects covered">{plural(projects, 'project', 'projects')}</RowText>
            </FieldRow>
          )}
          <ColHead title="Records Tola gathered" note="By source" />
          {DOMAINS.map(([domain, label]) => (
            <FieldRow key={domain} label={label}>
              <RowText label={label}>{counts.has(domain) ? `${counts.get(domain)} in this report` : NOT_RECORDED}</RowText>
            </FieldRow>
          ))}
          <ColHead title="Money in" note="Finance" />
          <FieldRow label="Money in" why="This report covers PMO records only. Finance receipts are not read into it.">
            <RowText label="Money in">{PSL_TO_CONFIRM}</RowText>
          </FieldRow>
          <p className="st-foot">Each project’s status and top risk are not recorded by the factory yet, so they read PSL to confirm. Unknown is never shown as zero.</p>
        </>
      }
      receipt={
        <Receipt
          title="The period · updates as you change"
          lines={lines}
          card={phone}
          note={gathered ? 'Tola gathered these records by herself. Nothing to confirm here.' : report.next_action || 'Tola is gathering the period’s records.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 2: the draft ----------------------------------------------------------------------------------------------------

type Save = { held: string | null; busy: boolean; disabled: boolean; onClick: () => void };

function DraftStation({ report, phone, reference, rows, text, onText, changed, reason, onReason, save }: Common & { rows: Row[]; text: (r: Row) => string; onText: (key: string, value: string) => void; changed: number; reason: string; onReason: (v: string) => void; save: Save | null }) {
  const drafted = rows.length > 0;
  const editable = save !== null;
  const open = rows.filter((r) => r.coverage === 'unknown' || text(r).trim() === '').length;
  const role = report.document?.review_role ?? null;
  const lines: ReceiptLine[] = [
    { key: 'sections', label: 'Sections', value: rows.length },
    { key: 'words', label: 'Words', value: rows.reduce((sum, r) => sum + wordCount(text(r)), 0) },
    { key: 'changed', label: 'Changed by you', value: changed },
    { key: 'open', label: 'Unknown or not recorded', value: open },
    { key: 'goes', label: 'Goes to', value: report.kind === 'monthly_executive' ? (role ?? 'The leadership reviewer') : 'Its recipients' },
  ];
  const action: PrimaryAction | undefined = save
    ? { label: 'Save changes', reason: save.held, busy: save.busy, busyLabel: 'Working…', disabled: save.disabled, onClick: save.onClick }
    : undefined;
  return (
    <StationLayout
      id="station-draft"
      label="Draft"
      title={who(drafted ? (phone ? <span><strong>Tola’s draft.</strong> {editable ? 'Change anything' : 'Read only'}</span> : `Tola’s draft · ${editable ? 'change anything' : 'read only'}`) : 'Tola is drafting the report')}
      badge={changed > 0 ? <Tag tone="person">{changed} CHANGED</Tag> : undefined}
      work={
        drafted ? (
          <>
            <ColHead title="The report" note={editable ? 'Short, plain and sourced. Edit any section.' : plural(rows.length, 'section', 'sections')} />
            {rows.map((r) => {
              const typed = text(r);
              const edited = r.editable && typed !== r.text;
              return (
                <FieldRow key={r.key} label={r.name} why={whyRow(r)} changed={edited ? { was: `“${was(r.text.trim() === '' ? NOT_RECORDED : r.text)}”` } : null} note={r.coverage === 'unknown' || (r.editable && typed.trim() === '') ? NOT_RECORDED : undefined}>
                  <textarea className="ldr-area" aria-label={r.name} readOnly={!editable || !r.editable} maxLength={SECTION_LIMIT + 1} value={r.editable || r.text.trim() !== '' ? typed : NOT_RECORDED} onChange={(e) => onText(r.key, e.target.value)} />
                </FieldRow>
              );
            })}
            {editable && (
              <>
                <ColHead title="Why you are changing it" note="Needed to save" />
                <FieldRow label="Reason for the change">
                  <RowInput label="Reason for the change" maxLength={REASON_LIMIT + 1} value={reason} onChange={onReason} />
                </FieldRow>
              </>
            )}
            <p className="st-foot">{editable ? 'Saving sends your wording back to Tola, who writes the report again from it. Nothing is published from here.' : 'The sections are read from the report as drafted. They can be changed only by the person who may correct this report.'}</p>
          </>
        ) : (
          <p className="st-foot">{report.next_action || TEXT.noDraft}</p>
        )
      }
      receipt={
        <Receipt
          title="Report · updates as you change"
          lines={lines}
          card={phone}
          action={action}
          note={editable ? 'Records you and the time when you save. Nothing to upload.' : drafted ? 'Waiting for the report to be reviewed.' : 'Tola is drafting the report. Nothing is needed from you now.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 3: the review ---------------------------------------------------------------------------------------------------

const VERDICT_WORDS = { approve: 'Approved', return: 'Returned', reject: 'Refused' } as const;
const BUTTONS: Record<Verdict, string> = { approve: 'Approve', return: 'Return', reject: 'Refuse' };

function ReviewStation({ report, phone, reference, rows, printed, offered, note, onNote, decideReason, busy, pending, onDecide, stale }: Common & { rows: Row[]; printed: ReactNode; offered: readonly (readonly [Verdict, string])[]; note: string; onNote: (v: string) => void; decideReason: string | null; busy: boolean; pending: boolean; onDecide: (v: Verdict) => void; stale: boolean }) {
  const doc = report.document;
  const decision = doc?.decision ?? null;
  const role = doc?.review_role ?? null;
  const reviewed = report.kind === 'monthly_executive';
  const mine = offered.length > 0;
  const noteHeld = note.trim() === '' ? 'Write a reason to return or refuse it.' : null;
  const buttons: PrimaryAction[] = offered.map(([verdict]) => ({
    label: BUTTONS[verdict],
    kind: verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary',
    reason: decideReason ?? (verdict === 'approve' ? null : noteHeld),
    busy: pending,
    busyLabel: 'Working…',
    disabled: busy,
    onClick: () => onDecide(verdict),
  }));
  const publishedBy = report.recipients.length > 0;
  const chain = [
    { key: 'draft', state: doc ? 'done' : 'todo', who: 'Tola', words: doc ? `Drafted · ${formatDayTime(doc.drafted_at)}` : 'Drafting the report' },
    {
      key: 'review',
      state: decision ? 'done' : mine ? 'you' : 'todo',
      who: role ?? 'The leadership reviewer',
      words: decision ? `${VERDICT_WORDS[decision.verdict]} by ${decision.by} · ${formatDayTime(decision.at)}` : mine ? 'Your approval is needed' : 'Waiting for the review',
    },
    { key: 'publish', state: publishedBy ? 'done' : 'todo', who: 'The configured publisher', words: publishedBy ? 'Sent to its recipients' : 'Publishes after approval' },
  ];
  const download = doc && (
    <Button kind="secondary" className="ldr-download" onClick={() => window.print()}>
      Download PDF
    </Button>
  );
  return (
    <StationLayout
      id="station-review"
      label="Review"
      title={who(phone ? <span><strong>Read only.</strong> The report as it will read</span> : 'Read only · the report as it will read')}
      badge={decision ? <Tag tone={decision.verdict === 'approve' ? 'done' : 'waiting'}>{VERDICT_WORDS[decision.verdict].toUpperCase()}</Tag> : mine ? <Tag tone="person">YOUR TURN</Tag> : undefined}
      work={
        <>
          {!reviewed && <p className="st-foot">The Tuesday update needs no review. It goes straight to its recipients once it is drafted.</p>}
          {reviewed && doc && rows.length > 0 && (
            <>
              <ColHead title="The report as it will read" note={plural(rows.length, 'section', 'sections')} />
              {rows.map((r) => (
                <FieldRow key={r.key} label={r.name} why={whyRow(r)}>
                  <RowText label={r.name}>
                    <span className="ldr-text">{r.text.trim() === '' ? NOT_RECORDED : r.text}</span>
                  </RowText>
                </FieldRow>
              ))}
            </>
          )}
          {reviewed && !(doc && rows.length > 0) && <p className="st-foot">{report.document_version_id === null ? TEXT.noDraft : 'The report’s text isn’t available to you here.'}</p>}
          {stale && !mine && note.trim() !== '' && <TextArea label="Your unsent note" readOnly value={note} onChange={() => undefined} />}
          {rows.some((r) => r.coverage === 'unknown' || r.text.trim() === '') && reviewed && <p className="st-foot">Some sections still read “not recorded”. You can return the report to have them filled in.</p>}
          {printed}
        </>
      }
      receipt={
        <Receipt
          title={mine ? 'Review · your turn' : 'Review'}
          lead={
            doc ? (
              <>
                <p className="sl-label">The report as it will read</p>
                {download}
              </>
            ) : undefined
          }
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          note={
            mine ? (
              <>
                {TEXT.approving} Records you and the time. Return sends it back with your reason, and Tola rewrites.
              </>
            ) : decision ? (
              `${VERDICT_WORDS[decision.verdict]} by ${decision.by}, ${formatDayTime(decision.at)}.`
            ) : reviewed ? (
              `Waiting for ${role ?? 'the leadership reviewer'} to review the report.`
            ) : (
              'No review is needed for this report.'
            )
          }
          reference={reference}
        >
          {reviewed && (
            <ol className="ldr-chain" aria-label="Review">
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
          )}
          {mine && <TextArea label="Reason, needed only if you return it" limit={NOTE_LIMIT} value={note} onChange={(e) => onNote(e.target.value)} />}
        </Receipt>
      }
    />
  );
}

// --- station 4: publish ------------------------------------------------------------------------------------------------------

function PublishStation({ report, phone, reference, printed, state }: Common & { printed: ReactNode; state: string | undefined }) {
  const recipients = report.recipients;
  const receipts = recipients.filter((r) => r.receipt_id !== null).length;
  const received = receivedByAll(report, state);
  const decision = report.document?.decision ?? null;
  const status = received ? 'Received by every recipient' : receipts > 0 ? `Sent · ${receipts} of ${recipients.length} receipts` : recipients.length > 0 ? 'Not confirmed yet' : 'Not published';
  const lines: ReceiptLine[] = [
    { key: 'recipients', label: 'Recipients', value: recipients.length },
    { key: 'receipts', label: 'Receipts recorded', value: receipts },
    { key: 'approved', label: 'Approved by', value: report.kind === 'monthly_executive' ? (decision?.verdict === 'approve' ? decision.by : NOT_RECORDED) : 'No review needed' },
    { key: 'status', label: 'Status', value: status },
  ];
  return (
    <StationLayout
      id="station-publish"
      label="Publish"
      title={who(received ? 'Published · received by every recipient' : 'Publish the report')}
      badge={received ? <Tag tone="done">PUBLISHED</Tag> : decision?.verdict === 'approve' ? <Tag tone="done">APPROVED</Tag> : undefined}
      work={
        <>
          <ColHead title="Who receives it" note={recipients.length > 0 ? plural(recipients.length, 'person', 'people') : 'The leadership list'} />
          {recipients.length > 0 ? (
            recipients.map((r, i) => (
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
            <p className="st-foot">The recipients appear here once the report is approved and ready to send.</p>
          )}
          <p className="st-foot">PSL’s publishing settings choose who receives the report. Choosing or skipping a recipient here, or editing a covering note, is {PSL_TO_CONFIRM}.</p>
          {printed}
        </>
      }
      receipt={
        <Receipt
          title="Publish · updates as you change"
          lines={lines}
          card={phone}
          note={received ? 'The report is kept in the project records with who received it.' : 'The factory sends the approved report by itself. Nothing is needed from you now.'}
          reference={reference}
        />
      }
    />
  );
}
