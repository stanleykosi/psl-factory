'use client';

// F-113B: the release page's own controls (the adapter's `Actions` slot): decide the planning exit, prepare release readiness, and record the
// release with its checked PDF. Which of them is drawn is the reads' answer (`verdicts`, `actions`); the page has no rule about who may decide.
// Sending, locking and error words are useWorkCommand's. The result is told from the re-read (the sections), never from the 200.
// 10 Dec 2026 (L13 boards): the page is one station at a time. Progress (Tola's readiness check of the release evidence), Readiness decision (the
// PMO Lead's Planning exit decision, drawn as "Ready to release" or "Return") and Record the release (prepare readiness, then the release itself).
// Which station is on screen is the work page's (useViewedStation); a past station reads the record and changes nothing. The Ready or Missing of a
// check is read from the records on file: setting one by hand needs a rule PSL has not given, so it reads "PSL to confirm".
import Link from 'next/link';
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Callout, Checkbox, DateField, formatDayTime, Select, Tag, TextArea, useIsPhone, type SelectOption } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText, WhyBlock } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { EvidenceId, UploadedFile } from '@/features/workspace/evidence';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { approvedLine, boardState, decideInputs, decisionHeld, decisionLine, NO_EVIDENCE, observeInputs, OUT_OF_SCOPE, releaseSections, type Readback } from './releaseModel';
import { checkGroups, isoOf, owedBy, stationOf, type CheckGroup, type Station } from './stationModel';

import '@/features/stations/stations.css';
import './release.css';

const NOTE_LIMIT = 4000;
const REFERENCE_LIMIT = 240;
const ENVIRONMENT_LIMIT = 160;
const LOCKED = 'Check the page before trying again.';
const IDS = ['release.decide', 'release.prepare_readiness', 'release.observe'];
const TO_CONFIRM = 'PSL to confirm';
const READY_MISSING = [
  { value: 'ready', label: 'Ready' },
  { value: 'missing', label: 'Missing' },
];

const proofLabel = (p: { kind: string; version: number }) => `${p.kind.replaceAll('_', ' ')} · version ${p.version}`;
const countWords = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function ReleaseActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const { register: r, exit: e } = readback;
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const state = boardState(readback, ctx);
  const station: Station = viewed === 'progress' || viewed === 'decision' || viewed === 'release' ? viewed : stationOf(readback);
  const byId = (id: string) => commands.find((c) => c.id === id);
  const locked = IDS.some((id) => send.lockedReason(id) !== null);
  const groups = checkGroups(r);
  const total = groups.reduce((n, g) => n + g.checks.length, 0);
  const ready = groups.reduce((n, g) => n + g.checks.filter((c) => c.ready).length, 0);
  const open = total - ready;

  const [pressed, setPressed] = useState('');
  const [note, setNote] = useState('');
  const [evidence, setEvidence] = useState<string | undefined>();
  const [issue, setIssue] = useState<string | undefined>();

  const [releasedAt, setReleasedAt] = useState('');
  const [reference, setReference] = useState('');
  const [environment, setEnvironment] = useState('');
  const [releaseNote, setReleaseNote] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [checked, setChecked] = useState(false);
  const [readinessId, setReadinessId] = useState<string | undefined>();

  const records = useReference([
    {
      key: 'records',
      label: 'The release records',
      body: (
        <>
          {releaseSections(readback, ctx).map((section) => (
            <SectionView key={section.key} section={section} level={3} />
          ))}
        </>
      ),
    },
  ]);

  /** One of the receipt's buttons: off, with its reason in words, until the read and the page allow it. */
  const action = (c: CommandDescriptor, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction => ({
    label,
    kind,
    reason: c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? LOCKED : null) ?? held,
    busy: send.pending === c.id && pressed === label && !send.lockedReason(c.id),
    busyLabel: 'Working…',
    disabled: send.busy,
    onClick: () => {
      setPressed(label);
      onClick();
    },
  });

  // ---- decide the planning exit ----
  const decide = byId('release.decide');
  const offers = (v: 'approve' | 'return') => e.verdicts.includes(v);
  const showDecide = !!decide && (offers('approve') || offers('return')) && (state === 'default' || state === 'decision' || state === 'returned');
  const proofs: SelectOption[] = e.proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }));
  const issues: SelectOption[] = e.blockers.map((b) => ({ value: String(b.id), label: b.reference }));
  const chosenEvidence = evidence === undefined ? null : (Number(evidence) as EvidenceId);
  const choice = (verdict: 'approve' | 'return') => ({ verdict, note, evidenceId: chosenEvidence, issueId: issue === undefined ? null : Number(issue) });
  const decideNow = (verdict: 'approve' | 'return') => {
    if (decide) void send.run(decide, decideInputs(e, choice(verdict)));
  };
  const approve = decide && showDecide && offers('approve') ? action(decide, 'Ready to release', 'primary', decisionHeld(e, choice('approve')), () => decideNow('approve')) : undefined;
  const giveBack = decide && showDecide && offers('return') ? action(decide, 'Return', 'secondary', decisionHeld(e, choice('return')), () => decideNow('return')) : undefined;

  // ---- prepare readiness, then record the release ----
  const prepare = byId('release.prepare_readiness');
  const showPrepare = !!prepare && r.actions.includes('prepare_readiness') && r.readiness_ids.length === 0 && r.release === null;
  const observe = byId('release.observe');
  const showObserve = !!observe && r.actions.includes('observe_release') && r.release === null;
  const at = isoOf(releasedAt);
  const needsPick = r.readiness_ids.length > 1;
  const observeHeld =
    at === null ? 'Add when the release happened.'
    : reference.trim() === '' ? 'Add the release name.'
    : releaseNote.trim() === '' ? 'Add a note.'
    : needsPick && readinessId === undefined ? 'Choose which readiness record this release is for.'
    : !file ? 'Upload the release record (a PDF).'
    : !checked ? 'Tick to confirm you checked the file.'
    : null;
  const observeNow = () => {
    if (!observe || at === null || !file) return;
    void send.run(observe, observeInputs(r, { releasedAt: at, reference, environment, note: releaseNote, readinessId: readinessId === undefined ? null : Number(readinessId), uploadId: file.upload_id }));
  };

  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const problem = notice ? [notice.text, notice.detail].filter(Boolean).join(' ') : null;
  const made = e.latest_decision;
  const approved = made?.verdict === 'approve';

  return (
    <ReceiptProblem.Provider value={problem}>
      <div className="wr-actions">
        {station === 'progress' && <ProgressStation groups={groups} ready={ready} total={total} open={open} inScope={r.current_scope} phone={phone} decided={made ? decisionLine(made) : null} reference={records.links} />}
        {station === 'decision' && (
          <DecisionStation
            groups={groups}
            ready={ready}
            total={total}
            open={open}
            phone={phone}
            ownerNeeded={state === 'owner_needed'}
            form={
              showDecide ? (
                <section className="wr-block" aria-label="Decide the release readiness">
                  <TextArea label="Reason, needed only if you return it" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
                  <Select
                    label={e.can_approve_directly ? 'Evidence (optional)' : 'Evidence for this decision'}
                    hint={e.can_approve_directly && offers('return') ? 'Needed to return' : undefined}
                    placeholder="Choose evidence"
                    options={proofs}
                    value={evidence}
                    onChange={setEvidence}
                  />
                  {e.proofs.length === 0 && <p className="wr-line">{NO_EVIDENCE}</p>}
                  {offers('return') && issues.length > 0 && <Select label="Related issue" optional placeholder="Choose an issue" options={issues} value={issue} onChange={setIssue} />}
                  {e.can_approve_directly && <p className="wr-line">You can approve this yourself.</p>}
                </section>
              ) : null
            }
            decided={made}
            waiting={e.verdicts.length > 0 && e.packet === null ? 'Waiting for the packet' : null}
            returned={state === 'returned'}
            blockers={e.blockers}
            action={approve}
            more={giveBack ? [giveBack] : undefined}
            showDecide={showDecide}
            reference={records.links}
          />
        )}
        {station === 'release' && (
          <ReleaseStation
            r={r}
            approved={made && approved ? approvedLine(made) : null}
            phone={phone}
            prepare={showPrepare && prepare ? action(prepare, 'Prepare release readiness', 'primary', null, () => void send.run(prepare)) : undefined}
            record={showObserve && observe ? action(observe, 'Record the release', 'primary', observeHeld, observeNow) : undefined}
            form={
              showObserve ? (
                <ReleaseForm
                  caseId={ctx.caseId}
                  busy={send.busy}
                  needsPick={needsPick}
                  readiness={r.readiness_ids}
                  values={{ releasedAt, reference, environment, releaseNote, readinessId, file, checked }}
                  set={{ releasedAt: setReleasedAt, reference: setReference, environment: setEnvironment, releaseNote: setReleaseNote, readinessId: setReadinessId, file: setFile, checked: setChecked }}
                />
              ) : null
            }
            reference={records.links}
          />
        )}
        {state === 'owner_needed' && station === 'decision' && (
          <p className="wr-line">
            <Link className="psl-link cmp-target" href="/setup/roles">
              Open Setup roles
            </Link>{' '}
            to appoint a PMO Lead.
          </p>
        )}
        {records.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

// --- station 1: progress -------------------------------------------------------------------------------------------------------

const Title = ({ phone, long, short }: { phone: boolean; long: string; short: string }) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {phone ? short : long}
  </span>
);

/** One check: the check, what Tola found, Ready or Missing (read only), who owns it and Why?. Nothing here removes a check. */
function CheckRow({ check }: { check: CheckGroup['checks'][number] }) {
  return (
    <FieldRow label={check.title} why={check.why}>
      <RowText label={`${check.title}, what Tola found`}>{check.found}</RowText>
      <ChoiceGroup label={`${check.title}, status`} choices={READY_MISSING} value={check.ready ? 'ready' : 'missing'} onChange={() => undefined} readOnly />
      <span className="st-owner">{check.owner}</span>
    </FieldRow>
  );
}

function ProgressStation({ groups, ready, total, open, inScope, phone, decided, reference }: { groups: CheckGroup[]; ready: number; total: number; open: number; inScope: boolean; phone: boolean; decided: string | null; reference: ReactNode }) {
  const owed = owedBy(groups);
  const lines: ReceiptLine[] = [
    { key: 'ready', label: 'Checks ready', value: total > 0 ? `${ready} of ${total}` : 'Unknown' },
    { key: 'missing', label: 'Still missing', value: total > 0 ? open : 'Unknown' },
    { key: 'decision', label: 'Readiness decision', value: decided ?? 'Not yet' },
  ];
  return (
    <StationLayout
      id="station-progress"
      label="Progress"
      title={<Title phone={phone} long="Tola’s readiness check · read from the records on file" short="Tola’s readiness check" />}
      badge={total > 0 && open === 0 ? <Tag tone="done">ALL READY</Tag> : undefined}
      work={
        <>
          {!inScope && <Callout kind="warning">{OUT_OF_SCOPE}</Callout>}
          {groups.map((g) => (
            <div key={g.name}>
              <ColHead title={g.name} note={`${g.checks.filter((c) => c.ready).length} of ${g.checks.length} ready`} />
              {g.checks.map((c) => (
                <CheckRow key={c.key} check={c} />
              ))}
            </div>
          ))}
          {inScope && total === 0 && <p className="st-foot">No readiness checks are recorded for this project yet.</p>}
          <p className="st-foot">Ready or Missing comes from the records on file. Setting a check by hand: {TO_CONFIRM}.</p>
        </>
      }
      receipt={
        <Receipt
          title="Readiness · so far"
          lines={lines}
          card={phone}
          note="Tola does this check by herself. The PMO Lead decides once the planning evidence is ready. Sending it on by hand: PSL to confirm."
          reference={reference}
        >
          {owed.length > 0 && (
            <div className="st-owed">
              <p className="sl-label">Who still owes evidence</p>
              <ul>
                {owed.map((o) => (
                  <li key={o.owner}>
                    <strong>{o.owner}</strong> · {o.titles.join(', ')}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Receipt>
      }
    />
  );
}

// --- station 2: readiness decision ---------------------------------------------------------------------------------------------

function DecisionStation({
  groups, ready, total, open, phone, ownerNeeded, form, decided, waiting, returned, blockers, action, more, showDecide, reference,
}: {
  groups: CheckGroup[]; ready: number; total: number; open: number; phone: boolean; ownerNeeded: boolean; form: ReactNode; decided: Readback['exit']['latest_decision'];
  waiting: string | null; returned: boolean; blockers: Readback['exit']['blockers']; action?: PrimaryAction; more?: PrimaryAction[]; showDecide: boolean; reference: ReactNode;
}) {
  const missing = groups.flatMap((g) => g.checks).filter((c) => !c.ready);
  const rest = total - missing.length;
  const waits = ownerNeeded ? 'This release is on hold until a PMO Lead is assigned.' : 'Waiting for the PMO Lead to decide.';
  const lines: ReceiptLine[] = [
    { key: 'ready', label: 'Checks ready', value: total > 0 ? `${ready} of ${total}` : 'Unknown' },
    { key: 'missing', label: 'Still open', value: total > 0 ? open : 'Unknown' },
    { key: 'decision', label: 'Decision', value: decided ? (decided.verdict === 'approve' ? 'Ready to release' : 'Returned') : 'Not yet' },
  ];
  return (
    <StationLayout
      id="station-decision"
      label="Readiness decision"
      title={<span className="sl-work__who">{phone ? 'What the PM sent' : 'What the PM sent · read only'}</span>}
      badge={decided?.verdict === 'approve' ? <Tag tone="done">READY TO RELEASE</Tag> : undefined}
      work={
        <>
          <ColHead title="Checks still open" note={total > 0 ? `${ready} of ${total} ready` : undefined} />
          {missing.map((c) => (
            <FieldRow key={c.key} label={c.title} why={c.why}>
              <RowText label={`${c.title}, what Tola found`}>{c.found}</RowText>
              <ChoiceGroup label={`${c.title}, status`} choices={READY_MISSING} value="missing" onChange={() => undefined} readOnly />
              <span className="st-owner">{c.owner}</span>
            </FieldRow>
          ))}
          {total > 0 && missing.length === 0 && <p className="st-line">Every check is ready.</p>}
          {rest > 0 && (
            <div className="st-line">
              <span className="st-line__body">
                <strong>{countWords(rest, 'other check', 'other checks')} · ready</strong>
                <span>Each has its evidence on the Progress station.</span>
              </span>
              {reference}
            </div>
          )}
          {missing.length > 0 && (
            <div className="st-whyrow">
              <WhyBlock>
                {countWords(missing.length, 'check is', 'checks are')} still open: {missing.map((c) => c.title).join('; ')}. The owners are {[...new Set(missing.map((c) => c.owner))].join(', ')}. PSL has not set a rule for releasing with items missing, so the choice is yours.
              </WhyBlock>
            </div>
          )}
          <ColHead title="Decision · PMO Lead" note={showDecide ? 'Your turn' : undefined} />
          {missing.length > 0 && <p className="st-line st-line--held">{countWords(missing.length, 'check is', 'checks are')} open. PSL to confirm whether a release may go with checks missing.</p>}
          <div className="st-line">
            <span className="st-line__body">
              <strong>PMO Lead</strong>
              <span>{decided ? decisionLine(decided) : showDecide ? 'Your decision is needed' : waits}</span>
            </span>
          </div>
          {returned && blockers.length > 0 && (
            <p className="st-line st-line--held">What is blocking the release: {blockers.map((b) => b.reference).join(', ')}.</p>
          )}
          {waiting && <p className="st-foot">{waiting}</p>}
          {form}
          <p className="st-foot">{showDecide ? 'Return sends the list back with your reason.' : 'Only the PMO Lead decides the release readiness. This page changes nothing for you.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Decision · updates as you decide"
          lines={lines}
          card={phone}
          action={action}
          more={more}
          note={showDecide ? 'Records you and the time.' : undefined}
          reference={reference}
        />
      }
    />
  );
}

// --- station 3: record the release ---------------------------------------------------------------------------------------------

type FormValues = { releasedAt: string; reference: string; environment: string; releaseNote: string; readinessId: string | undefined; file: UploadedFile | null; checked: boolean };
type FormSetters = { releasedAt: (v: string) => void; reference: (v: string) => void; environment: (v: string) => void; releaseNote: (v: string) => void; readinessId: (v: string | undefined) => void; file: (v: UploadedFile | null) => void; checked: (v: boolean) => void };

function ReleaseForm({ caseId, busy, needsPick, readiness, values: v, set }: { caseId: string; busy: boolean; needsPick: boolean; readiness: number[]; values: FormValues; set: FormSetters }) {
  return (
    <>
      <ColHead title="The release record" note="Change anything" />
      <FieldRow label="Release name" why="The name or reference this release goes by, for example the booking of the production change.">
        <RowInput label="Release name" maxLength={REFERENCE_LIMIT} value={v.reference} onChange={set.reference} />
      </FieldRow>
      <FieldRow label="Released on" why="When the release actually happened. A release is recorded after it happens, never before.">
        <DateField time hideLabel label="Release date and time" value={v.releasedAt} onChange={set.releasedAt} />
      </FieldRow>
      <FieldRow label="Environment" why="Where the release went, for example Production. You may leave it empty.">
        <RowInput label="Environment" maxLength={ENVIRONMENT_LIMIT} value={v.environment} onChange={set.environment} />
      </FieldRow>
      <FieldRow label="Note" why="What was released, in a line or two. It stays with the record.">
        <RowInput label="Note" maxLength={NOTE_LIMIT} value={v.releaseNote} onChange={set.releaseNote} />
      </FieldRow>
      {needsPick && (
        <FieldRow label="Readiness record" bare>
          <Select
            label="Readiness record"
            placeholder="Choose a readiness record"
            options={readiness.map((id) => ({ value: String(id), label: `Readiness record ${id}` }))}
            value={v.readinessId}
            onChange={set.readinessId}
          />
        </FieldRow>
      )}
      <ColHead title="Proof" note="The release record, as a PDF" />
      <section className="wr-block">
        <EvidencePicker caseId={caseId} value={v.file} onChange={set.file} accept={['.pdf']} label="Release record file" disabledReason={busy ? 'Wait for the press to finish.' : undefined} />
        <Checkbox label="I have checked this file is the release record" checked={v.checked} onChange={(ev) => set.checked(ev.target.checked)} />
      </section>
    </>
  );
}

function ReleaseStation({ r, approved, phone, prepare, record, form, reference }: { r: Readback['register']; approved: string | null; phone: boolean; prepare?: PrimaryAction; record?: PrimaryAction; form: ReactNode; reference: ReactNode }) {
  const released = r.release;
  const prepared = r.readiness_ids.length > 0;
  const lines: ReceiptLine[] = [
    { key: 'decision', label: 'Readiness decision', value: approved ? 'Ready' : 'Not yet', sub: approved ?? undefined },
    { key: 'readiness', label: 'Readiness record', value: prepared ? countWords(r.readiness_ids.length, 'record', 'records') : 'Not yet' },
    { key: 'release', label: 'Release', value: released ? released.reference : 'Not recorded' },
    { key: 'golive', label: 'Go-live acceptance', value: 'Starts next' },
  ];
  return (
    <StationLayout
      id="station-release"
      label="Record the release"
      title={<span className="sl-work__who">{released ? 'Release recorded' : phone ? 'Record the release' : 'Record the release · after it has happened'}</span>}
      badge={released ? <Tag tone="done">RECORDED</Tag> : undefined}
      work={
        <>
          {released ? (
            <>
              <ColHead title="The release record" note={formatDayTime(released.released_at)} />
              <FieldRow label="Release name">
                <RowText label="Release name">{released.reference}</RowText>
              </FieldRow>
              <FieldRow label="Released on">
                <RowText label="Released on">{formatDayTime(released.released_at)}</RowText>
              </FieldRow>
              {released.environment && (
                <FieldRow label="Environment">
                  <RowText label="Environment">{released.environment}</RowText>
                </FieldRow>
              )}
            </>
          ) : prepare ? (
            <>
              <ColHead title="Release readiness" note="Not prepared yet" />
              <p className="st-line">The PMO Lead’s decision is in. Prepare the release readiness record, then record the release.</p>
            </>
          ) : !prepared ? (
            <p className="st-line">Waiting for the release readiness record to be prepared.</p>
          ) : null}
          {form}
          <ColHead title="What was released" note={TO_CONFIRM} />
          <FieldRow label="Parts released" bare note={TO_CONFIRM}>
            <RowText label="Parts released">Which parts went out is not recorded here yet.</RowText>
          </FieldRow>
          <ColHead title="Who is told" note={TO_CONFIRM} />
          <FieldRow label="People told" bare note={TO_CONFIRM}>
            <RowText label="People told">Who is told of a release is not set up yet.</RowText>
          </FieldRow>
          <p className="st-foot">{released ? 'The release is recorded. Go-live acceptance starts next.' : 'The release is recorded after it has happened. Nothing is sent from here.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Release · updates as you change"
          lines={lines}
          card={phone}
          action={prepare ?? record}
          note={released ? 'Recorded. Recording the release starts the go-live acceptance work.' : record || prepare ? 'Records you and the time. Recording the release starts the go-live acceptance work.' : 'Waiting for the release recorder.'}
          reference={reference}
        />
      }
    />
  );
}
