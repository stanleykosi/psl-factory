'use client';
/* eslint-disable no-restricted-syntax -- the boards draw the minutes' rows as compact one-line controls (labelled by aria-label): an action's words, owner and due day side by side, and the summary and the draft as growing text boxes, which the shared fields, which always show a label above, cannot draw */

// Line 8: the minutes page's own controls (the adapter's `Actions` slot). 10 Dec 2026 (L08 boards): the minutes are five stations, one on
// screen at a time: the meeting (where the notes came from, what Tola read, who was there), decisions and actions (Tola's suggestions, each
// changed by clicking into it, removed with ×; the PM confirms and nothing is recorded before that), the draft (read only), the PMO Lead's
// review and send. Owners are picked from the project's people or its client contacts, dates are plain date fields, the action reference is
// automatic. Which station is on screen is the work page's (useViewedStation); which control is drawn is only what the read lists, the
// server decides who may act. Nothing is said as done from the answer to a press: the stations change only when the re-read shows it.
import { useEffect, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';

import { call, liveApi } from '@/api/client';
import { AgentAvatar, Button, Callout, FileUpload, formatDate, formatDateTime, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { MinutesDocument } from './MinutesDocument';
import {
  actionChange,
  actionFigures,
  CLIENT_OWNER,
  CLIENT_OWNER_LABEL,
  CONTACT_PREFIX,
  dayWords,
  decisionChange,
  dueInstant,
  heldReason,
  HOW,
  IDS,
  instant,
  kept,
  KINDS,
  meetingMinute,
  minutesSections,
  NOTES_TOO_OLD,
  NOTE_LIMIT,
  openingRows,
  REPEATS,
  sectionName,
  STATIONS,
  stationOf,
  tolaLine,
  wordCount,
  type ActionRow,
  type Contact,
  type DecisionRow,
  type Readback,
  type Station,
} from './minutesModel';

import '@/features/stations/stations.css';
import './minutes.css';

type Person = { id: number; label: string };
type People = { participants: Person[]; owners: Person[]; contacts: Contact[] };
const PSL_TO_CONFIRM = 'PSL to confirm';
const today = () => new Date().toISOString().slice(0, 10);
const set = <T,>(rows: T[], i: number, change: Partial<T>) => rows.map((r, j) => (j === i ? { ...r, ...change } : r));
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const toggle = <T,>(list: T[], value: T, on: boolean) => (on ? [...list.filter((x) => x !== value), value] : list.filter((x) => x !== value));
const kindWords = (kind: string) => KINDS.find((k) => k.value === kind)?.label ?? kind;
const CLIENT_SUFFIX = ' (client)';

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

const Side = ({ side }: { side: 'psl' | 'client' }) => (
  <span className="mn-side" data-side={side}>
    {side === 'psl' ? 'PSL' : 'Client'}
  </span>
);

/** Who the minutes name as owning a client action: the server writes "Name (client)". */
const clientOwnerName = (owner: string | null) => (owner && owner.endsWith(CLIENT_SUFFIX) ? owner.slice(0, -CLIENT_SUFFIX.length) : null);

type Attendance = { present: number[]; setPresent: Dispatch<SetStateAction<number[]>>; clientPresent: string[]; setClientPresent: Dispatch<SetStateAction<string[]>> };

export function MinutesActions(props: LineActionsProps<Readback>) {
  // Who was there is the PM's own mark, kept here so the form can open again from Tola's suggestions (below) without losing it (finding 65).
  const earlier = props.readback.earlier;
  const [present, setPresent] = useState<number[]>(earlier?.participant_ids ?? []);
  const [clientPresent, setClientPresent] = useState<string[]>(earlier?.client_attendee_keys ?? []);
  // the form opens again from Tola's suggestions when a new reading arrives
  return <MinutesPage key={props.readback.extraction_id ?? 'typed'} {...props} attendance={{ present, setPresent, clientPresent, setClientPresent }} />;
}

/** Notes older than the line's limit: said plainly, with the upload on the step so the PM can add them again and carry on. */
function NotesAgain({ command, allowed, busy, pending, held, onSend }: { command: CommandDescriptor | undefined; allowed: boolean; busy: boolean; pending: boolean; held: string | null | undefined; onSend: (file: File) => Promise<unknown> }) {
  const [file, setFile] = useState<File | null>(null);
  const reason = !allowed ? 'You can’t add notes to this work.' : (held ?? null);
  return (
    <Callout kind="warning">
      <p>{NOTES_TOO_OLD}</p>
      {command && allowed && (
        <>
          <FileUpload
            label="Meeting notes"
            accept={['.txt', '.docx', '.pdf', '.xlsx']}
            maxBytes={5 * 1024 * 1024}
            state={file ? { status: 'uploaded', name: file.name, size: file.size } : { status: 'empty' }}
            disabledReason={busy ? 'A change is being sent.' : undefined}
            onFile={setFile}
            onRetry={() => undefined}
            onRemove={() => setFile(null)}
          />
          <Button kind="primary" disabled={file === null || busy} busy={pending} busyLabel="Working…" reason={file === null ? 'Choose the notes file first.' : reason} onClick={() => file && void onSend(file).then(() => setFile(null))}>
            Upload the notes again
          </Button>
        </>
      )}
    </Callout>
  );
}

function MinutesPage({ readback, ctx, commands, reload, onAccessLost, attendance }: LineActionsProps<Readback> & { attendance: Attendance }) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(readback);
  const earlier = readback.earlier;
  const tola = readback.tola;
  const opening = openingRows(readback);
  const [people, setPeople] = useState<People | null>(null);
  const [kind, setKind] = useState(earlier?.kind ?? 'status');
  const confirmedMinute = earlier ? meetingMinute(earlier.occurred_at) : '';
  const [when, setWhen] = useState(earlier ? confirmedMinute : (tola.held_at ?? ''));
  const [purpose, setPurpose] = useState(earlier?.purpose ?? tola.purpose ?? '');
  const [summary, setSummary] = useState(earlier?.summary ?? tola.summary ?? '');
  const { present, setPresent, clientPresent, setClientPresent } = attendance;
  const [decisions, setDecisions] = useState<DecisionRow[]>(opening.decisions);
  const [actions, setActions] = useState<ActionRow[]>(opening.actions);
  const [note, setNote] = useState('');
  const [to, setTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(today());
  const [answer, setAnswer] = useState('');
  const [answeredOn, setAnsweredOn] = useState(today());
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const confirm = cmd(IDS.confirm);
  const requestReview = cmd(IDS.requestReview);
  const review = cmd(IDS.review);
  const sent = cmd(IDS.sent);
  const answerCmd = cmd(IDS.answer);
  const failure = send.notice?.kind === 'error' ? send.notice : null;
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const reference = useReference([{ key: 'records', label: 'The minutes’ records', body: <>{minutesSections(readback, ctx).map((section) => <SectionView key={section.key} section={section} level={3} />)}</> }]);

  useEffect(() => {
    if (!readback.can_confirm) return;
    let live = true;
    call(liveApi.GET('/api/v1/projects/{case_id}/meetings/options', { params: { path: { case_id: ctx.caseId } } }))
      .then((data) => live && setPeople({ participants: data.participants, owners: data.owners, contacts: data.client_contacts ?? [] }))
      .catch(() => live && setPeople({ participants: [], owners: [], contacts: [] }));
    return () => {
      live = false;
    };
  }, [ctx.caseId, readback.can_confirm]);

  const keptDecisions = kept(decisions);
  const keptActions = kept(actions);
  const held = heldReason({ when, purpose, summary, decisions: keptDecisions, actions: keptActions });
  const figures = actionFigures(decisions, actions);

  const ownerName = (row: Pick<ActionRow, 'owner' | 'client'>) => (row.owner === CLIENT_OWNER ? row.client || CLIENT_OWNER_LABEL : (people?.owners.find((p) => String(p.id) === row.owner)?.label ?? 'Not named'));
  const changed = decisions.filter((d) => decisionChange(d) !== null).length + actions.filter((a) => actionChange(a, ownerName) !== null).length + [...decisions, ...actions].filter((r) => r.removed).length;

  const submit = () => {
    if (!confirm || held) return;
    void send.run(confirm, {
      minutes: {
        kind,
        // The control cannot represent seconds or an offset. Preserve both on an unrelated edit.
        occurred_at: earlier && when === confirmedMinute ? earlier.occurred_at : instant(when),
        purpose: purpose.trim(),
        summary: summary.trim(),
        participant_ids: present,
        ...(clientPresent.length > 0 ? { client_attendee_keys: clientPresent } : {}),
        decisions: keptDecisions.filter((d) => d.text.trim() !== '').map((d) => ({ text: d.text.trim(), evidence_id: readback.notes_evidence_id, change_evidence_id: null })),
        actions: keptActions
          .filter((a) => a.description.trim() !== '')
          .map((a) => ({
            description: a.description.trim(),
            owner_id: a.owner && a.owner !== CLIENT_OWNER ? Number(a.owner) : null,
            ...(a.owner === CLIENT_OWNER ? { client_owner: a.client.trim() } : {}),
            due_at: a.due ? dueInstant(a.due) : null,
            evidence_id: readback.notes_evidence_id,
          })),
      },
    });
  };
  const reset = () => {
    setDecisions(opening.decisions);
    setActions(opening.actions);
  };
  const decide = (verdict: 'approve' | 'return') => {
    if (!review) return;
    void send.run(review, { verdict, note: note.trim() }).then((o) => o === 'sent' && setNote(''));
  };

  const common = { readback, phone, reference: reference.links };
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
        {readback.notes.too_old && (station === 'actions' || station === 'draft') && (
          <NotesAgain
            command={cmd(IDS.notes)}
            allowed={readback.notes.can_replace}
            busy={send.busy}
            pending={send.pending === IDS.notes}
            held={cmd(IDS.notes)?.disabledReason ?? send.lockedReason(IDS.notes)}
            onSend={(file) => send.run(cmd(IDS.notes)!, { notes_file: file })}
          />
        )}
        {station === 'meeting' && (
          <MeetingStation
            {...common}
            people={people}
            editable={readback.can_confirm}
            present={present}
            clientPresent={clientPresent}
            onPresent={(id, on) => setPresent((now) => toggle(now, id, on))}
            onClientPresent={(key, on) => setClientPresent((now) => toggle(now, key, on))}
          />
        )}
        {station === 'actions' && (
          <ActionsStation
            {...common}
            people={people}
            kind={kind}
            onKind={setKind}
            when={when}
            onWhen={setWhen}
            purpose={purpose}
            onPurpose={setPurpose}
            summary={summary}
            onSummary={setSummary}
            present={present}
            clientPresent={clientPresent}
            decisions={decisions}
            onDecisions={setDecisions}
            actions={actions}
            onActions={setActions}
            ownerName={ownerName}
            figures={figures}
            changed={changed}
            reset={reset}
            confirm={readback.can_confirm ? { held: held ?? confirm?.disabledReason ?? send.lockedReason(IDS.confirm) ?? (confirm ? null : 'You can’t confirm these minutes.'), busy: send.pending === IDS.confirm, disabled: send.busy, onClick: submit } : null}
          />
        )}
        {station === 'draft' && (
          <DraftStation
            {...common}
            request={requestReview && readback.document?.can_request_review ? { held: requestReview.disabledReason ?? send.lockedReason(requestReview.id), busy: send.pending === requestReview.id, disabled: send.busy, onClick: () => void send.run(requestReview) } : null}
          />
        )}
        {station === 'review' && (
          <ReviewStation
            {...common}
            note={note}
            onNote={setNote}
            offered={review && readback.review.can_review ? readback.review.verdicts : []}
            held={review?.disabledReason ?? (review ? send.lockedReason(review.id) : null)}
            busy={send.busy}
            pending={review !== undefined && send.pending === review.id}
            onDecide={decide}
          />
        )}
        {station === 'send' && (
          <SendStation
            {...common}
            state={ctx.state}
            record={
              sent && readback.sending.can_record_sent
                ? { to, onTo: setTo, how, onHow: setHow, where, onWhere: setWhere, sentOn, onSentOn: setSentOn, held: to.trim() === '' ? 'Say who it was sent to' : sentOn === '' ? 'Say the date it was sent' : (sent.disabledReason ?? send.lockedReason(sent.id)), busy: send.pending === sent.id, disabled: send.busy, onClick: () => void send.run(sent, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn }) }
                : null
            }
            reply={
              answerCmd && readback.sending.can_record_answer
                ? { answer, onAnswer: setAnswer, answeredOn, onAnsweredOn: setAnsweredOn, held: answer.trim() === '' ? 'Write the answer' : (answerCmd.disabledReason ?? send.lockedReason(answerCmd.id)), busy: send.pending === answerCmd.id, disabled: send.busy, onClick: () => void send.run(answerCmd, { answer: answer.trim(), answered_on: answeredOn }).then((o) => o === 'sent' && setAnswer('')) }
                : null
            }
          />
        )}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { readback: Readback; phone: boolean; reference: ReactNode };
type Button3 = { held: string | null; busy: boolean; disabled: boolean; onClick: () => void };
const action = (label: string, b: Button3, kind?: PrimaryAction['kind']): PrimaryAction => ({ label, reason: b.held, busy: b.busy, busyLabel: 'Working…', disabled: b.disabled, onClick: b.onClick, kind });

// --- who was there -----------------------------------------------------------------------------------------------------------

/** The people the PM can mark: the project's PSL staff and its client contacts, each a chip only as wide as the name. Read only once the minutes are confirmed. */
function Attendees({ people, present, clientPresent, onPresent, onClientPresent }: { people: People | null; present: number[]; clientPresent: string[]; onPresent: (id: number, on: boolean) => void; onClientPresent: (key: string, on: boolean) => void }) {
  if (people === null) return <p className="st-foot">Reading the project’s people…</p>;
  if (people.participants.length === 0 && people.contacts.length === 0) return <p className="st-foot">The project has no people to choose from yet. Add the client’s contacts on the project to mark them present.</p>;
  return (
    <div className="mn-people" role="group" aria-label="Who was there">
      {people.participants.map((p) => (
        <button key={`p${p.id}`} type="button" role="checkbox" aria-checked={present.includes(p.id)} className="mn-person" onClick={() => onPresent(p.id, !present.includes(p.id))}>
          {p.label} <Side side="psl" />
        </button>
      ))}
      {people.contacts.map((c) => (
        <button key={c.key} type="button" role="checkbox" aria-checked={clientPresent.includes(c.key)} className="mn-person" aria-label={`${c.name}, client`} title={c.role || undefined} onClick={() => onClientPresent(c.key, !clientPresent.includes(c.key))}>
          {c.name} <Side side="client" />
        </button>
      ))}
    </div>
  );
}

function Recorded({ readback }: { readback: Readback }) {
  const meeting = readback.meeting;
  if (!meeting) return null;
  return (
    <>
      <ColHead title="Who was there" note={plural(meeting.attendees.length, 'person', 'people')} />
      <div className="mn-people" role="group" aria-label="Who was there">
        {meeting.attendees.length === 0 && <span className="st-note">Not recorded</span>}
        {meeting.attendees.map((a, i) => (
          <span key={i} className="mn-person" aria-checked="true" role="checkbox" aria-disabled="true">
            {a.name} <Side side={a.side} />
          </span>
        ))}
      </div>
    </>
  );
}

// --- station 1: the meeting --------------------------------------------------------------------------------------------------

function MeetingStation({ readback, phone, reference, people, editable, present, clientPresent, onPresent, onClientPresent }: Common & { people: People | null; editable: boolean; present: number[]; clientPresent: string[]; onPresent: (id: number, on: boolean) => void; onClientPresent: (key: string, on: boolean) => void }) {
  const tola = readback.tola;
  const notes = readback.notes;
  const found = { decisions: readback.suggestions.filter((s) => s.kind === 'decision').length, actions: readback.suggestions.filter((s) => s.kind === 'action').length };
  const source = notes.source === 'upload' ? `Uploaded file${notes.filename ? ` · ${notes.filename}` : ''}` : 'Typed notes';
  const steps = [
    { key: 'read', label: 'Reading the notes', sub: source, state: 'Done' },
    { key: 'find', label: 'Finding decisions and actions', sub: 'Quoting the words each one comes from', state: tola.state === 'ready' ? 'Done' : tola.state === 'reading' ? 'In progress' : 'Not read' },
    { key: 'match', label: 'Matching owners and due dates', sub: 'PSL staff and client attendees', state: tola.state === 'ready' ? 'Done' : 'Not yet' },
  ];
  const marked = editable ? present.length + clientPresent.length : (readback.meeting?.attendees.length ?? 0);
  const clients = editable ? clientPresent.length : (readback.meeting?.attendees.filter((a) => a.side === 'client').length ?? 0);
  const lines: ReceiptLine[] = [
    { key: 'source', label: 'Source', value: notes.source === 'upload' ? 'Uploaded file' : 'Typed notes' },
    { key: 'found', label: 'Suggested by Tola', value: tola.state === 'ready' ? `${found.decisions + found.actions}` : 'Not yet' },
    { key: 'marked', label: 'Marked present', value: marked },
    { key: 'psl', label: 'From PSL', value: marked - clients },
    { key: 'client', label: 'From the client', value: clients },
  ];
  return (
    <StationLayout
      id="station-meeting"
      label="The meeting"
      title={who(phone ? <span><strong>Where the minutes come from.</strong> {source}</span> : `Where the minutes come from · ${source}`)}
      badge={tola.state === 'reading' ? <Tag tone="agent">TOLA IS READING</Tag> : tola.state === 'ready' ? <Tag tone="done">TOLA READ IT</Tag> : <Tag tone="waiting">TOLA COULD NOT READ IT</Tag>}
      work={
        <>
          <ColHead title="Where the minutes come from" note={`Added ${formatDayTime(notes.added_at)}`} />
          <FieldRow label="Source" note={`Added by ${notes.added_by}`}>
            <RowText label="Source">{source}</RowText>
          </FieldRow>
          <ColHead title={tola.state === 'reading' ? 'Tola is reading it' : tola.state === 'ready' ? 'Tola has read it' : 'Tola could not read it'} note="Nothing is recorded until you confirm at the next station" />
          {tola.state !== 'ready' && tola.message && <p className="mn-note">{tola.message}</p>}
          <ul className="mn-steps" aria-label="What Tola is doing">
            {steps.map((s) => (
              <li key={s.key} className="st-line">
                <span className={s.state === 'Done' ? 'st-line__mark' : 'st-line__mark st-line__mark--held'}>{s.state === 'Done' ? '✓' : '·'}</span>
                <span className="st-line__body">
                  <strong>{s.label}</strong>
                  <span>{s.sub}</span>
                </span>
                <span className="st-line__when">{s.state}</span>
              </li>
            ))}
          </ul>
          {editable ? (
            <>
              <ColHead title="Who was there" note="Mark everyone who was at the meeting" />
              <Attendees people={people} present={present} clientPresent={clientPresent} onPresent={onPresent} onClientPresent={onClientPresent} />
              <p className="st-foot">The client’s people come from the project’s client contacts. Tola does not guess who was there. Who you mark is recorded when you confirm the decisions and actions.</p>
            </>
          ) : (
            <Recorded readback={readback} />
          )}
        </>
      }
      receipt={
        <Receipt
          title="The meeting · updates as you change"
          lines={lines}
          card={phone}
          note={tola.state === 'reading' ? 'Tola is reading. You will be asked to check the suggestions at the next station. You can also type the minutes there now.' : editable ? 'Tola has finished. Check the suggestions at the next station.' : 'The minutes of this meeting are recorded.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 2: decisions and actions ----------------------------------------------------------------------------------------

type ActionsProps = Common & {
  people: People | null;
  kind: string;
  onKind: (v: string) => void;
  when: string;
  onWhen: (v: string) => void;
  purpose: string;
  onPurpose: (v: string) => void;
  summary: string;
  onSummary: (v: string) => void;
  present: number[];
  clientPresent: string[];
  decisions: DecisionRow[];
  onDecisions: (rows: DecisionRow[]) => void;
  actions: ActionRow[];
  onActions: (rows: ActionRow[]) => void;
  ownerName: (row: Pick<ActionRow, 'owner' | 'client'>) => string;
  figures: ReturnType<typeof actionFigures>;
  changed: number;
  reset: () => void;
  confirm: Button3 | null;
};

function ActionsStation({ readback, phone, reference, people, kind, onKind, when, onWhen, purpose, onPurpose, summary, onSummary, present, clientPresent, decisions, onDecisions, actions, onActions, ownerName, figures, changed, reset, confirm }: ActionsProps) {
  const tola = readback.tola;
  const editable = confirm !== null;
  const contacts = people?.contacts ?? [];
  const existing = readback.actions.length;
  const attendees = present.length + clientPresent.length;
  const ownerChoice = (a: ActionRow) => (a.owner === CLIENT_OWNER ? (contacts.find((c) => c.name === a.client) ? `${CONTACT_PREFIX}${contacts.find((c) => c.name === a.client)?.key}` : CLIENT_OWNER) : a.owner);
  const pickOwner = (i: number, value: string) => {
    const contact = value.startsWith(CONTACT_PREFIX) ? contacts.find((c) => `${CONTACT_PREFIX}${c.key}` === value) : undefined;
    const change = contact ? { owner: CLIENT_OWNER, client: contact.name } : value === CLIENT_OWNER ? { owner: CLIENT_OWNER, client: '' } : { owner: value, client: '' };
    onActions(set(actions, i, change));
  };
  const lines: ReceiptLine[] = [
    { key: 'decisions', label: 'Decisions kept', value: figures.decisions },
    { key: 'actions', label: 'Actions kept', value: figures.actions },
    { key: 'psl', label: 'Owned by PSL', value: figures.psl },
    { key: 'client', label: <>Owned by the client</>, value: figures.client },
    { key: 'none', label: 'Needs an owner', value: figures.none },
  ];
  const total = figures.psl + figures.client + figures.none;
  const next = figures.next;
  const nobody = figures.none > 0;
  return (
    <StationLayout
      id="station-minutes"
      label="Decisions and actions"
      title={who(editable ? (phone ? <span><strong>Tola’s suggestions.</strong> Change anything</span> : 'Tola’s suggestions · change anything') : 'Decisions and actions · as confirmed')}
      badge={editable && changed > 0 ? <Tag tone="person">{changed} CHANGED</Tag> : undefined}
      work={
        editable ? (
          <>
            {readback.returned && (
              <p className="mn-note" role="status">
                {readback.returned.by} returned the minutes on {formatDate(readback.returned.at)}: “{readback.returned.note}”. Confirm them again; the earlier versions stay in the history.
              </p>
            )}
            <p className="mn-note">
              {tola.state === 'ready' && <AgentAvatar agent="tola" size={20} />} {tolaLine(tola)}
            </p>
            <ColHead title="The meeting" note={`${plural(attendees, 'person', 'people')} marked present · mark them at The meeting`} />
            <FieldRow label="Kind of meeting">
              <ChoiceGroup label="Kind of meeting" choices={KINDS} value={kind} onChange={onKind} />
            </FieldRow>
            <FieldRow label="When it was held">
              <RowInput label="When it was held" type="datetime-local" value={when} onChange={onWhen} />
            </FieldRow>
            <FieldRow label="What the meeting was about">
              <RowInput label="What the meeting was about" maxLength={240} value={purpose} onChange={onPurpose} />
            </FieldRow>
            <FieldRow label="Summary">
              <textarea className="mn-area" aria-label="Summary" maxLength={16000} value={summary} onChange={(e) => onSummary(e.target.value)} />
            </FieldRow>
            <ColHead title="Decisions" note={`What the meeting agreed · ${decisions.filter((d) => !d.removed && d.text.trim() !== '').length} kept`} />
            {decisions.map((d, i) => (
              <FieldRow
                key={i}
                bare
                label={`Decision ${i + 1}`}
                why={d.quote ? 'Tola found this decision in the notes.' : undefined}
                quote={d.quote}
                changed={d.removed ? null : decisionChange(d)}
                removed={d.removed}
                onPutBack={() => onDecisions(set(decisions, i, { removed: false }))}
                onRemove={() => onDecisions(set(decisions, i, { removed: true }))}
                removeLabel={`Remove decision ${i + 1}`}
              >
                <textarea className="mn-area" aria-label={`Decision ${i + 1}`} maxLength={2000} readOnly={d.removed} value={d.text} onChange={(e) => onDecisions(set(decisions, i, { text: e.target.value }))} />
              </FieldRow>
            ))}
            <div className="mn-add">
              <Button kind="text" icon="plus" onClick={() => onDecisions([...decisions, { text: '' }])}>
                Add a decision
              </Button>
            </div>
            <ColHead title="Actions" note={`${existing > 0 ? `${existing} already in the action list · ` : ''}${actions.filter((a) => !a.removed && a.description.trim() !== '').length} kept${figures.none > 0 ? ` · ${figures.none} needs an owner` : ''}`} />
            <p className="mn-note">Each one has an owner and a due day. Owners can be PSL staff or the client’s people. If the client sent you the actions, add them here yourself.</p>
            <div className="mn-colhead" aria-hidden="true">
              <span>Action</span>
              <span>Owner</span>
              <span>Due</span>
            </div>
            {actions.map((a, i) => {
              const choice = ownerChoice(a);
              const side = a.owner === '' ? null : a.owner === CLIENT_OWNER ? 'client' : 'psl';
              return (
                <FieldRow
                  key={i}
                  bare
                  label={`Action ${i + 1}`}
                  why={a.quote ? 'Tola took the owner and the due day from what was said.' : undefined}
                  quote={a.quote}
                  changed={a.removed ? null : actionChange(a, ownerName)}
                  note={a.removed ? 'Removed' : undefined}
                  removed={a.removed}
                  onPutBack={() => onActions(set(actions, i, { removed: false }))}
                  onRemove={() => onActions(set(actions, i, { removed: true }))}
                  removeLabel={`Remove action ${i + 1}`}
                >
                  <span className="mn-action">
                    <RowInput label={`Action ${i + 1}`} maxLength={1000} readOnly={a.removed} value={a.description} onChange={(v) => onActions(set(actions, i, { description: v }))} />
                    <span className="mn-owner">
                      <select className="mn-select" aria-label={`Owner of action ${i + 1}`} data-needs={a.owner === '' && !a.removed} disabled={a.removed} value={choice} onChange={(e) => pickOwner(i, e.target.value)}>
                        <option value="">Choose an owner</option>
                        {(people?.owners ?? []).map((p) => (
                          <option key={p.id} value={String(p.id)}>
                            {p.label}
                          </option>
                        ))}
                        {contacts.map((c) => (
                          <option key={c.key} value={`${CONTACT_PREFIX}${c.key}`}>
                            {c.name} (client)
                          </option>
                        ))}
                        <option value={CLIENT_OWNER}>{CLIENT_OWNER_LABEL}</option>
                      </select>
                      {side && <Side side={side} />}
                    </span>
                    <RowInput label={`Due date of action ${i + 1}`} type="date" readOnly={a.removed} value={a.due} onChange={(v) => onActions(set(actions, i, { due: v }))} />
                    {choice === CLIENT_OWNER && !a.removed && (
                      <span className="mn-owner__name">
                        <RowInput label="Client attendee’s name" maxLength={160} value={a.client} onChange={(v) => onActions(set(actions, i, { client: v }))} />
                      </span>
                    )}
                  </span>
                </FieldRow>
              );
            })}
            <div className="mn-add">
              <Button kind="text" icon="plus" onClick={() => onActions([...actions, { description: '', owner: '', client: '', due: '' }])}>
                Add an action
              </Button>
            </div>
          </>
        ) : (
          <ConfirmedActions readback={readback} />
        )
      }
      receipt={
        <Receipt
          title="Decisions and actions · updates as you change"
          lines={lines}
          card={phone}
          action={confirm ? action('Confirm decisions and actions', confirm) : undefined}
          note={
            editable ? (
              <>Records you and the time when you confirm. Client-owned actions appear in the minutes for the client to see. Nothing to upload.</>
            ) : (
              'The decisions and actions are confirmed. Change them in the project’s action list.'
            )
          }
          back={
            editable && tola.state === 'ready' ? (
              <Button kind="link" onClick={reset}>
                Back to all of Tola’s suggestions
              </Button>
            ) : undefined
          }
          reference={reference}
        >
          {editable && (
            <>
              <p className="sl-label">Actions by owner</p>
              {total > 0 ? (
                <div className="mn-bar" role="img" aria-label={`${figures.psl} for PSL, ${figures.client} for the client, ${figures.none} without an owner`}>
                  {figures.psl > 0 && <i data-kind="psl" style={{ flexGrow: figures.psl }} />}
                  {figures.client > 0 && <i data-kind="client" style={{ flexGrow: figures.client }} />}
                  {figures.none > 0 && <i data-kind="none" style={{ flexGrow: figures.none }} />}
                </div>
              ) : (
                <div className="mn-bar mn-bar--empty" />
              )}
              <p className="mn-key">Dark is PSL, blue is the client{nobody ? ', orange needs an owner' : ''}.</p>
              <p className="mn-next">
                <span>Next due</span>
                <strong>{next ? dayWords(next.due) : 'No dates'}</strong>
              </p>
              {next && <p className="mn-key">{next.description}</p>}
            </>
          )}
        </Receipt>
      }
    />
  );
}

/** Once confirmed this station is read only: the decisions as recorded and the actions as the project's action list holds them. */
function ConfirmedActions({ readback }: { readback: Readback }) {
  const decisions = readback.meeting?.decisions ?? [];
  return (
    <>
      <ColHead title="Decisions" note={plural(decisions.length, 'decision', 'decisions')} />
      {decisions.length === 0 && <p className="st-foot">No decisions were recorded.</p>}
      {decisions.map((d, i) => (
        <FieldRow key={i} bare label={`Decision ${i + 1}`}>
          <RowText label={`Decision ${i + 1}`}>
            <span className="mn-text">{d}</span>
          </RowText>
        </FieldRow>
      ))}
      <ColHead title="Actions" note={plural(readback.actions.length, 'action', 'actions')} />
      {readback.actions.length === 0 && <p className="st-foot">No actions were recorded.</p>}
      {readback.actions.map((a) => (
        <FieldRow key={a.id} bare label={`${a.reference} ${a.description}`}>
          <RowText label={a.reference}>
            {a.reference} · {a.description} · {a.owner ?? 'No owner'} · {a.due_at ? formatDate(a.due_at) : 'No date'} · {a.status}
          </RowText>
        </FieldRow>
      ))}
    </>
  );
}

// --- station 3: the draft ----------------------------------------------------------------------------------------------------

function DraftStation({ readback, phone, reference, request }: Common & { request: Button3 | null }) {
  const doc = readback.document;
  const tooOld = readback.notes.too_old && !doc;
  const meeting = readback.meeting;
  const client = readback.audience === 'client';
  // Owners and Deadlines only repeat the Actions list (10 Dec 2026)
  const sections = (doc?.preview ?? []).filter((s) => !REPEATS.has(s.heading.toLowerCase()));
  const words = sections.reduce((sum, s) => sum + wordCount(s.text), 0);
  const reviewer = readback.review.reviewers[0] ?? 'The PMO Lead';
  const lines: ReceiptLine[] = [
    { key: 'sections', label: 'Sections', value: sections.length },
    { key: 'words', label: 'Words', value: words },
    { key: 'goes', label: 'Goes to', value: client ? reviewer : 'Filed with the project' },
  ];
  return (
    <StationLayout
      id="station-draft"
      label="Draft minutes"
      title={who(doc ? (phone ? <span><strong>Tola’s draft.</strong> Read only</span> : 'Tola’s draft minutes · read only') : tooOld ? 'Tola can’t draft these notes' : 'Tola is drafting the minutes')}
      badge={doc || tooOld ? undefined : <Tag tone="agent">TOLA IS WORKING</Tag>}
      work={
        doc ? (
          <>
            {meeting && (
              <>
                <ColHead title="Header and attendance" note="From the confirmed meeting" />
                <FieldRow label="Meeting">
                  <RowText label="Meeting">
                    {kindWords(meeting.kind)} · {formatDayTime(meeting.held_at)} · {meeting.purpose}
                  </RowText>
                </FieldRow>
                <FieldRow label="Attendees">
                  <RowText label="Attendees">
                    {meeting.attendees.length === 0
                      ? 'Not recorded'
                      : meeting.attendees.map((a, i) => (
                          <span key={i}>
                            {a.name} <Side side={a.side} />{' '}
                          </span>
                        ))}
                  </RowText>
                </FieldRow>
              </>
            )}
            <ColHead title="Discussion and decisions" note={`${plural(sections.length, 'section', 'sections')} · read only`} />
            {sections.map((s) => (
              <FieldRow key={s.heading} label={sectionName(s.heading)} why="Tola wrote this section from the confirmed meeting, its decisions and its actions.">
                <RowText label={sectionName(s.heading)}>
                  <span className="mn-text">{s.text}</span>
                </RowText>
              </FieldRow>
            ))}
            <p className="st-foot">Changing the draft’s wording here is {PSL_TO_CONFIRM}. To change a decision or an action, go back to the decisions and actions.</p>
          </>
        ) : (
          <p className="st-foot">{tooOld ? NOTES_TOO_OLD : readback.next_step || 'Tola is drafting the minutes from the confirmed decisions and actions.'}</p>
        )
      }
      receipt={
        <Receipt
          title="Minutes · updates as you change"
          lines={lines}
          card={phone}
          action={request ? action('Send for review', request) : undefined}
          note={request ? <>Records you and the time when you send it. Nothing is sent to the client yet. Nothing to upload.</> : doc ? (client ? 'Waiting for the minutes to be sent for review.' : 'Internal minutes are filed with the project. Nothing is sent to the client.') : tooOld ? NOTES_TOO_OLD : 'Tola is drafting the minutes. Nothing is needed from you now.'}
          reference={reference}
        />
      }
    />
  );
}

// --- station 4: the review ---------------------------------------------------------------------------------------------------

const VERDICT_WORDS: Record<string, string> = { approve: 'Approved', return: 'Returned', reject: 'Refused' };

function ReviewStation({ readback, phone, reference, note, onNote, offered, held, busy, pending, onDecide }: Common & { note: string; onNote: (v: string) => void; offered: string[]; held: string | null; busy: boolean; pending: boolean; onDecide: (verdict: 'approve' | 'return') => void }) {
  const doc = readback.document;
  const client = readback.audience === 'client';
  const history = readback.review.history;
  const last = history.length > 0 ? history[history.length - 1] : null;
  const mine = offered.length > 0;
  const role = readback.review.reviewers[0] ?? 'PMO Lead';
  // Owners and Deadlines only repeat the Actions list (10 Dec 2026)
  const sections = (doc?.preview ?? []).filter((s) => !REPEATS.has(s.heading.toLowerCase()));
  const returnHeld = note.trim() === '' ? 'Write a reason to return it.' : null;
  const buttons: PrimaryAction[] = [
    ...(offered.includes('approve') ? [{ label: 'Approve', reason: held, busy: pending, busyLabel: 'Working…', disabled: busy, onClick: () => onDecide('approve') }] : []),
    ...(offered.includes('return') ? [{ label: 'Return', kind: 'secondary' as const, reason: held ?? returnHeld, disabled: busy, onClick: () => onDecide('return') }] : []),
  ];
  const sentRecord = readback.sending.sent;
  const chain = [
    { key: 'draft', state: doc ? 'done' : 'todo', who: 'Tola', words: doc ? 'Drafted the minutes' : 'Drafting the minutes' },
    { key: 'review', state: last?.verdict === 'approve' ? 'done' : mine ? 'you' : 'todo', who: role, words: last ? `${VERDICT_WORDS[last.verdict] ?? last.verdict} by ${last.by} · ${formatDayTime(last.at)}` : mine ? 'Your approval is needed' : 'Waiting for the review' },
    { key: 'send', state: sentRecord ? 'done' : 'todo', who: 'The project’s PM', words: sentRecord ? `Sent to ${sentRecord.to}` : 'Sends to the client after approval' },
  ];
  const download = doc && (
    <Button kind="secondary" className="mn-download" onClick={() => window.print()}>
      Download PDF
    </Button>
  );
  return (
    <StationLayout
      id="station-review"
      label="PMO Lead review"
      title={who(phone ? <span><strong>Read only.</strong> The minutes as they will read</span> : 'Read only · the minutes as they will read')}
      badge={last?.verdict === 'approve' ? <Tag tone="done">APPROVED</Tag> : mine ? <Tag tone="person">YOUR APPROVAL IS NEEDED</Tag> : undefined}
      work={
        !client ? (
          <p className="st-foot">Internal minutes need no review. They are filed with the project.</p>
        ) : doc ? (
          <>
            <ColHead title="Kept as Tola wrote it" note={`${plural(sections.length, 'section', 'sections')} · read only`} />
            {sections.map((s) => (
              <FieldRow key={s.heading} label={sectionName(s.heading)} why="Tola wrote this section from the confirmed meeting, its decisions and its actions.">
                <RowText label={sectionName(s.heading)}>
                  <span className="mn-text">{s.text}</span>
                </RowText>
              </FieldRow>
            ))}
            {history.length > 0 && (
              <>
                <ColHead title="Earlier decisions" note={plural(history.length, 'review', 'reviews')} />
                {[...history].reverse().map((h) => (
                  <div key={h.id} className="st-line">
                    <span className="st-line__body">
                      <strong>
                        {h.by} · {VERDICT_WORDS[h.verdict] ?? h.verdict}
                      </strong>
                      <span>“{h.note}”</span>
                    </span>
                    <span className="st-line__when">{formatDateTime(h.at)}</span>
                  </div>
                ))}
              </>
            )}
            <p className="st-foot">Nothing has been changed from Tola’s draft: editing the wording is {PSL_TO_CONFIRM}. Check the dates and the owner names.</p>
            <MinutesDocument readback={readback} document={doc} label="Minutes, as the client will read them" />
          </>
        ) : (
          <p className="st-foot">There are no draft minutes to review yet.</p>
        )
      }
      receipt={
        <Receipt
          title={mine ? 'PMO Lead review · your turn' : 'PMO Lead review'}
          lead={
            doc && client ? (
              <>
                <p className="sl-label">What the client will see</p>
                {download}
              </>
            ) : undefined
          }
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          note={
            mine ? (
              <>Records you and the time. Return sends it back to the PM with your reason.</>
            ) : last ? (
              `${VERDICT_WORDS[last.verdict] ?? last.verdict} by ${last.by}, ${formatDayTime(last.at)}.`
            ) : client ? (
              `Waiting for the ${role} to review the minutes.`
            ) : (
              'No review is needed for these minutes.'
            )
          }
          reference={reference}
        >
          {client && (
            <ol className="mn-chain" aria-label="Review">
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

// --- station 5: send ---------------------------------------------------------------------------------------------------------

type Record3 = Button3 & { to: string; onTo: (v: string) => void; how: string; onHow: (v: string) => void; where: string; onWhere: (v: string) => void; sentOn: string; onSentOn: (v: string) => void };
type Reply = Button3 & { answer: string; onAnswer: (v: string) => void; answeredOn: string; onAnsweredOn: (v: string) => void };

function SendStation({ readback, phone, reference, state, record, reply }: Common & { state: string | undefined; record: Record3 | null; reply: Reply | null }) {
  const client = readback.audience === 'client';
  const sending = readback.sending;
  const delivery = readback.delivery;
  const approved = readback.review.history.filter((h) => h.verdict === 'approve').pop() ?? null;
  const meeting = readback.meeting;
  // who the minutes concern: the people marked present, and anyone who owns a client action but was not at the meeting
  const attended = new Set(meeting?.attendees.map((a) => a.name) ?? []);
  const owners = [...new Set(readback.actions.map((a) => clientOwnerName(a.owner)).filter((n): n is string => n !== null))].filter((n) => !attended.has(n));
  const people = [
    ...(meeting?.attendees ?? []).map((a) => ({ name: a.name, role: a.role, side: a.side, why: a.side === 'client' ? 'Was at the meeting' : 'Was at the meeting' })),
    ...owners.map((name) => ({ name, role: null as string | null, side: 'client' as const, why: attended.size === 0 ? 'Owns an action; attendance not recorded' : 'Owns an action; not at the meeting' })),
  ];
  const sentRecord = sending.sent;
  const receipts = delivery ? delivery.recipients.filter((r) => r.receipt_id !== null).length : 0;
  const done = state === 'verified';
  // 10 Dec 2026: the factory's delivery goes to people with access in PSL; only the PM's record says the client was sent the minutes
  const status = sentRecord ? `Sent · ${formatDate(sentRecord.sent_on)}` : done ? 'Filed in the project records; not sent to the client' : delivery ? (receipts > 0 ? `Filed in the project records · ${receipts} of ${delivery.recipients.length}` : 'Not confirmed yet') : 'Not sent';
  const lines: ReceiptLine[] = [
    { key: 'client', label: 'Client people', value: people.filter((p) => p.side === 'client').length },
    { key: 'approved', label: 'Approved by', value: approved ? approved.by : client ? 'Not recorded' : 'No review needed' },
    { key: 'status', label: 'Status', value: status, strong: true },
  ];
  return (
    <StationLayout
      id="station-send"
      label="Send"
      title={who(!client ? 'Internal minutes are not sent' : sentRecord ? 'Sent · the minutes are in the project records' : done ? 'Filed in the project records · send them to the client' : 'Send the minutes · check who gets them')}
      badge={approved ? <Tag tone="done">APPROVED BY {(readback.review.reviewers[0] ?? 'PMO LEAD').toUpperCase()}</Tag> : undefined}
      work={
        !client ? (
          <p className="st-foot">Internal minutes are filed with the project. Nothing is sent to the client.</p>
        ) : (
          <>
            <ColHead title="Who the minutes concern" note={people.length > 0 ? plural(people.length, 'person', 'people') : 'Nobody recorded'} />
            {people.length === 0 && <p className="st-foot">No attendees or client action owners are recorded on these minutes.</p>}
            {people.map((p, i) => (
              <div key={i} className="st-line">
                <span className="st-line__body">
                  <strong>
                    {p.name}
                    {p.role ? ` · ${p.role}` : ''}
                  </strong>
                  <span>{p.why}</span>
                </span>
                <Side side={p.side} />
              </div>
            ))}
            {delivery && (
              <>
                <ColHead title="Filed in the project records" note={delivery.state} />
                <p className="st-foot">This is a copy for people with access at PSL. It is not a send to the client.</p>
                {delivery.recipients.map((r, i) => (
                  <div key={i} className="st-line">
                    <span className="st-line__body">
                      <strong>{r.name}</strong>
                      <span>{r.status.charAt(0).toUpperCase() + r.status.slice(1)}</span>
                    </span>
                    <span className={r.receipt_id === null ? 'st-note' : 'st-line__mark'}>{r.receipt_id === null ? 'No receipt yet' : '✓'}</span>
                    {r.recorded_at && <span className="st-line__when">{formatDateTime(r.recorded_at)}</span>}
                  </div>
                ))}
              </>
            )}
            <ColHead title="The message" note="Choosing who is sent or copied, and the wording, is not set up" />
            <FieldRow label="Sent or copied">
              <RowText label="Sent or copied">{PSL_TO_CONFIRM}</RowText>
            </FieldRow>
            <FieldRow label="Subject">
              <RowText label="Subject">{PSL_TO_CONFIRM}</RowText>
            </FieldRow>
            <FieldRow label="Covering note">
              <RowText label="Covering note">{PSL_TO_CONFIRM}</RowText>
            </FieldRow>
            {sentRecord && (
              <>
                <ColHead title="Sent" note={`Recorded by ${sentRecord.by}`} />
                <FieldRow label="Sent to" note={sentRecord.where ?? undefined}>
                  <RowText label="Sent to">
                    {sentRecord.to} · {sentRecord.how} · {formatDate(sentRecord.sent_on)}
                  </RowText>
                </FieldRow>
              </>
            )}
            {record && (
              <>
                <ColHead title="Record that the minutes were sent to the client" note={sending.mode === 'record' ? 'Sending from the factory is not set up for this project' : 'The factory only filed a copy; the client has not been sent it'} />
                <p className="mn-note">Send the reviewed minutes yourself, then record it here.</p>
                <FieldRow label="Who it was sent to">
                  <RowInput label="Who it was sent to" maxLength={160} value={record.to} onChange={record.onTo} />
                </FieldRow>
                <FieldRow label="How">
                  <ChoiceGroup label="How" choices={HOW} value={record.how} onChange={record.onHow} />
                </FieldRow>
                <FieldRow label="Where" note="Optional">
                  <RowInput label="Where (address, link or place)" maxLength={300} value={record.where} onChange={record.onWhere} />
                </FieldRow>
                <FieldRow label="Date sent">
                  <RowInput label="Date sent" type="date" value={record.sentOn} onChange={record.onSentOn} />
                </FieldRow>
              </>
            )}
            {!record && sending.mode === 'record' && !sentRecord && sending.record_reason && readback.review.history.length > 0 && <p className="st-foot">{sending.record_reason}</p>}
            {sending.answers.length > 0 && (
              <>
                <ColHead title="The client’s answer" note={plural(sending.answers.length, 'answer', 'answers')} />
                {sending.answers.map((a) => (
                  <div key={a.id} className="st-line">
                    <span className="st-line__body">
                      <strong>“{a.text}”</strong>
                      <span>Recorded by {a.by}</span>
                    </span>
                    <span className="st-line__when">{formatDate(a.answered_on)}</span>
                  </div>
                ))}
              </>
            )}
            {reply && (
              <>
                <ColHead title="The client’s answer (optional)" note="What the client said" />
                <FieldRow label="What the client said">
                  <textarea className="mn-area" aria-label="What the client said" maxLength={2000} value={reply.answer} onChange={(e) => reply.onAnswer(e.target.value)} />
                </FieldRow>
                <FieldRow label="Date of the answer">
                  <RowInput label="Date of the answer" type="date" value={reply.answeredOn} onChange={reply.onAnsweredOn} />
                </FieldRow>
              </>
            )}
          </>
        )
      }
      receipt={
        <Receipt
          title="Send · updates as you change"
          lines={lines}
          card={phone}
          action={record ? action('Record that it was sent', record) : undefined}
          more={reply ? [action('Record the answer', reply, 'secondary')] : undefined}
          note={
            record ? (
              <>Records you, the time and who it went to. Nothing to upload; the record is kept with the minutes.</>
            ) : done ? (
              'The minutes are kept in the project records.'
            ) : client ? (
              sentRecord ? 'The send is recorded. The factory is checking the record.' : 'The minutes can go to the client once the PMO Lead has approved them.'
            ) : (
              'Nothing is sent for internal minutes.'
            )
          }
          reference={reference}
        />
      }
    />
  );
}
