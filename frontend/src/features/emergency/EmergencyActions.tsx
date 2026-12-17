'use client';

// F-69: the emergency page's own controls (the adapter's `Actions` slot): authorise, record the outcome, confirm it, record the
// retrospective decision, check the result, review the report and add follow-up changes. A control is drawn only for an action the
// read lists in `actions[]`; the page has no rule about who may act. Proof is chosen from the evidence the read lists (no upload on
// this line). One press sends one request; a refused press keeps what was typed; "saved" is said only when the re-read is newer.
// Sending, the press lock and error words are useWorkCommand's.
// 10 Dec 2026 (L12 boards): the page is one station at a time on the PM lines' station layout (What happened, Preauthorise, Outcome,
// Retrospective decision, Report). Which station is on screen is the work page's (useViewedStation); a past station reads the record and
// changes nothing. What the boards draw that the product holds nowhere (vehicle counts, a result, report edits) is not drawn.
import { useRef, useState, type ReactNode } from 'react';

import { call, liveApi } from '@/api/client';
import { ChangeDocumentReview } from '@/features/pmo-documents/DocumentReview';
import { AgentAvatar, Button, buttonClass, Callout, formatDayTime, Tag, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText, Stepper } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand, WORK_COMMAND_TEXT, type WorkCommandOutcome } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';

import { ReceiptField, RowArea, RowDateTime, RowSelect } from './emergencyRows';
import {
  ALL_IDS,
  canReviewReport,
  emergencySections,
  emptyFollowup,
  emptyRecord,
  followupErrors,
  followupInputs,
  FOLLOWUP_SHORT,
  headingWords,
  IDS,
  isRefused,
  isStation,
  newest,
  noteError,
  NOTE_LIMIT,
  offers,
  preauthInputs,
  PROOF_KINDS,
  proofLabel,
  proofsOf,
  reached,
  recordErrors,
  recordInputs,
  REPORT_BUTTON,
  reportNoteHeld,
  RETRO_ROLES,
  retroInputs,
  stageWord,
  stationOf,
  TEXT,
  VERDICT_WORD,
  WAITS_FOR,
  type Emergency,
  type Followups,
  type Readback,
  type ReportVerdict,
  type RetroVerdict,
  type StationKey,
} from './emergencyModel';

import '@/features/stations/stations.css';
import './emergency.css';

type Send = ReturnType<typeof useWorkCommand>;
type Go = (command: CommandDescriptor, inputs?: Record<string, unknown>) => Promise<WorkCommandOutcome>;
const CANT = 'You can’t do this.';
const roleWords = (d: { role: string; authority_role: string }) => (d.role === d.authority_role ? d.role : `${d.role} (${d.authority_role})`);
const flag = (v: boolean | null) => (v === null ? TEXT.notClassified : v ? 'Yes' : 'No');
const DASH = '–';
const nowMs = () => Date.now();

/** What every station draws from: the read, the press in flight and the one sender. */
type M = { readback: Readback; e: Emergency; caseId: string; send: Send; go: Go; cmd: (id: string) => CommandDescriptor | undefined; phone: boolean; reference: ReactNode; confirming: boolean; setConfirming: (on: boolean) => void };

/** One button of the receipt: held while another write is on its way, while the page must be checked, or for the reason given. */
function press(m: M, command: CommandDescriptor, label: string, held: string | null, onClick: () => void, kind: PrimaryAction['kind'] = 'primary'): PrimaryAction {
  const reason = command.disabledReason ?? m.send.lockedReason(command.id) ?? (ALL_IDS.some((id) => m.send.lockedReason(id) !== null) ? TEXT.locked : null) ?? held;
  return { label, reason, busy: m.send.pending === command.id, busyLabel: 'Working…', disabled: m.send.busy, kind, onClick };
}

/** The proof of one kind: chosen from the records the read lists, or, with none, the note itself becomes the evidence. */
function ProofRow({ proofs, value, onChange, optional = true }: { proofs: { id: number; kind: string; version: number }[]; value: string; onChange: (v: string) => void; optional?: boolean }) {
  return (
    <FieldRow label="Proof" why={optional ? 'A proof is optional. Without one, your note is kept as the evidence.' : undefined}>
      {proofs.length === 0 ? (
        <RowText label="Proof">{optional ? 'Your note will be recorded as evidence.' : TEXT.noProof}</RowText>
      ) : (
        <RowSelect label="Proof" placeholder="Choose a proof record" options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))} value={value} onChange={onChange} />
      )}
    </FieldRow>
  );
}

const Waiting = ({ station }: { station: StationKey }) => <p className="st-foot">{WAITS_FOR[station]}</p>;

type Step = { key: string; done: boolean; title: string; text: string };

/** The board's approval chain in the right panel: a tick for each step done, a number for each still to come. Names and times only from the read. */
function Chain({ steps }: { steps: Step[] }) {
  return (
    <ol className="em-chain" aria-label="Who has acted">
      {steps.map((s, i) => (
        <li key={s.key} className="st-line">
          <span className={s.done ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">
            {s.done ? '✓' : i + 1}
          </span>
          <span className="st-line__body">
            <strong>{s.title}</strong>
            <span>{s.text}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

const when = (row: { by: string; at: string } | null, none: string) => (row ? `${row.by}, ${formatDayTime(row.at)}` : none);

/** The steps up to the outcome: each preauthorisation decision, the authorisation and the recorded outcome. */
function chainSteps(e: Emergency, nextWords: string): Step[] {
  const by = newest(e.authorization_history);
  const out = newest(e.outcome_history);
  return [
    ...e.decisions.map((d) => ({ key: `d-${d.id}`, done: true, title: roleWords(d), text: VERDICT_WORD[d.verdict] ?? d.verdict })),
    { key: 'authorised', done: by !== null, title: 'Authorised', text: when(by, nextWords) },
    { key: 'outcome', done: out !== null, title: 'Outcome recorded', text: when(out, 'Recorded after the fix') },
  ];
}

const title = (text: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {text}
  </span>
);

// --- station 1: what happened -------------------------------------------------------------------------------------------------

function HappenedStation({ m }: { m: M }) {
  const { e } = m;
  return (
    <StationLayout
      id="station-happened"
      label="What happened"
      title={title('What happened · Tola investigated')}
      work={
        <>
          <ColHead title="What Tola found" note="Read from the record" />
          {e.incident && e.incident.trim() !== '' && (
            <FieldRow label="What was logged" why="This is the incident exactly as it was logged when the emergency was started. Tola’s investigation and every decision after it refer to it.">
              <RowText label="What was logged">
                <span className="em-words">{e.incident}</span>
              </RowText>
            </FieldRow>
          )}
          {e.module !== '' && (
            <FieldRow label="What needs to change" why="This is the module and the plan written when the fix was asked for.">
              <RowText label="What needs to change">
                <span className="em-words">{e.module}{e.plan.trim() !== '' && ` · ${e.plan}`}</span>
              </RowText>
            </FieldRow>
          )}
          {e.finding.trim() !== '' && (
            <FieldRow label="Where it stands">
              <RowText label="Where it stands">{e.finding}</RowText>
            </FieldRow>
          )}
          <ColHead title="How serious" note="Set when the emergency was logged" />
          <FieldRow label="Critical production" why="Recorded when the emergency was classified. It cannot be changed here.">
            <RowText label="Critical production">{flag(e.critical_production)}</RowText>
          </FieldRow>
          <FieldRow label="P1" why="Recorded when the emergency was classified. It cannot be changed here.">
            <RowText label="P1">{flag(e.p1)}</RowText>
          </FieldRow>
          <p className="st-foot">Facts come from the records. Nothing is recorded as fixed until the outcome is recorded and confirmed.</p>
        </>
      }
      receipt={
        <Receipt
          title="What happened · so far"
          lines={[
            { key: 'stage', label: 'Where it stands', value: stageWord(e.stage) },
            { key: 'critical', label: 'Critical production', value: flag(e.critical_production) },
            { key: 'p1', label: 'P1', value: flag(e.p1) },
            { key: 'decisions', label: 'Decisions recorded', value: e.decisions.length },
          ]}
          card={m.phone}
          note="The people who can preauthorise a fix see it once Tola has finished. Nothing to do here."
          reference={m.reference}
        />
      }
    />
  );
}

// --- station 2: preauthorise -------------------------------------------------------------------------------------------------

function PreauthStation({ m }: { m: M }) {
  const { e } = m;
  const preauth = m.cmd(IDS.preauth);
  const authorize = m.cmd(IDS.authorize);
  const options = e.options;
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const option = options[selectedIdx] ?? options[0];
  const proofs = proofsOf(e, PROOF_KINDS.preauth);
  const deciding = preauth && offers(e, 'preauthorization_decision') && option;
  const authorising = authorize && offers(e, 'authorize');
  const refused = isRefused(e);
  const by = newest(e.authorization_history);
  const held = noteError(note);
  const decide = async (verdict: ReportVerdict) => {
    if (!preauth || !option || noteError(note) !== null) return;
    if ((await m.go(preauth, preauthInputs(option.role, option.authority_role, verdict, proof, note))) === 'sent') {
      setProof('');
      setNote('');
    }
  };
  const label = (v: string) => (v === 'approve' ? 'Preauthorise' : v === 'return' ? 'Return' : 'Refuse');
  const buttons: PrimaryAction[] = [];
  if (deciding && preauth) for (const v of option.verdicts) buttons.push(press(m, preauth, label(v), held, () => void decide(v as ReportVerdict), v === 'approve' ? 'primary' : 'secondary'));
  if (authorising && authorize) {
    if (m.confirming) {
      buttons.push(press(m, authorize, 'Yes, authorise', null, () => { m.setConfirming(false); void m.go(authorize); }));
      buttons.push({ label: 'Cancel', reason: null, kind: 'secondary', onClick: () => m.setConfirming(false) });
    } else buttons.push(press(m, authorize, 'Authorise the change', null, () => m.setConfirming(true)));
  }
  const [first, ...rest] = buttons;
  return (
    <StationLayout
      id="station-preauth"
      label="Preauthorise"
      title={title('What you are preauthorising · read only')}
      badge={refused ? <Tag tone="neutral">REFUSED</Tag> : by ? <Tag tone="done">AUTHORISED</Tag> : undefined}
      work={
        <>
          <ColHead title="The fix being asked for" note="As it was written when the fix was asked for" />
          <FieldRow label="Service or module" why="The part of the product the emergency change touches, as logged.">
            <RowText label="Service or module">{e.module === '' ? TEXT.notRecorded : e.module}</RowText>
          </FieldRow>
          <FieldRow label="What to do" why="The plan written when the fix was asked for. A change to it is a new request.">
            <RowText label="What to do">
              <span className="em-words">{e.plan.trim() === '' ? TEXT.notRecorded : e.plan}</span>
            </RowText>
          </FieldRow>
          {e.decisions.length > 0 && (
            <>
              <ColHead title="Decisions so far" note={`${e.decisions.length} recorded`} />
              {e.decisions.map((d) => (
                <div key={d.id} className="st-line">
                  <span className="st-line__body">
                    <strong>{roleWords(d)}</strong>
                    <span>{VERDICT_WORD[d.verdict] ?? d.verdict}</span>
                  </span>
                </div>
              ))}
            </>
          )}
          {refused && <p className="st-foot">{(e.decisions.find((d) => d.verdict === 'reject') ? `${roleWords(e.decisions.find((d) => d.verdict === 'reject')!)} refused the preauthorisation.` : 'The preauthorisation was refused.')}</p>}
          <p className="st-foot">Preauthorising an emergency fix is a decision for the role with that authority. The limits on what an emergency may change: PSL to confirm.</p>
        </>
      }
      receipt={
        <Receipt
          title={deciding || authorising ? 'Preauthorise · your turn' : 'Preauthorise · who decided'}
          action={first}
          more={rest}
          card={m.phone}
          note={
            deciding ? (
              'Records you and the time. Return sends it back with your note.'
            ) : authorising ? (
              'Records you and the time. Nothing to upload.'
            ) : by ? (
              <>Authorised by {by.by}, {formatDayTime(by.at)}.</>
            ) : (
              'Waiting for the people who may preauthorise this change.'
            )
          }
          reference={m.reference}
        >
          <Chain steps={chainSteps(e, deciding || authorising ? 'Your approval is needed' : 'Waiting')} />
          {deciding && (
            <>
              {options.length > 1 ? (
                <ReceiptField label="Deciding as">
                  <ChoiceGroup label="Deciding as" choices={options.map((o, idx) => ({ value: String(idx), label: roleWords(o) }))} value={String(selectedIdx)} onChange={(v) => setSelectedIdx(Number(v))} />
                </ReceiptField>
              ) : (
                <p className="sl-receipt__note">Deciding as {roleWords(option)}</p>
              )}
              <ReceiptField label="Note">
                <RowArea label="Note" value={note} onChange={setNote} maxLength={NOTE_LIMIT} />
              </ReceiptField>
              {proofs.length > 0 && (
                <ReceiptField label="Proof">
                  <RowSelect label="Proof" placeholder="Choose a proof record" options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))} value={proof} onChange={setProof} />
                </ReceiptField>
              )}
            </>
          )}
          {authorising && m.confirming && <p className="sl-receipt__note">Authorise this emergency change?</p>}
        </Receipt>
      }
    />
  );
}

// --- station 3: outcome ------------------------------------------------------------------------------------------------------

function OutcomeStation({ m }: { m: M }) {
  const { e } = m;
  const capture = m.cmd(IDS.capture);
  const review = m.cmd(IDS.review);
  const recording = capture && offers(e, 'capture_outcome');
  const confirming = review && offers(e, 'record_review');
  const [form, setForm] = useState(emptyRecord);
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const captureProofs = proofsOf(e, PROOF_KINDS.capture);
  const reviewProofs = proofsOf(e, PROOF_KINDS.review);
  const errors = recordErrors(form, nowMs());
  const customers = form.customers.trim() !== '' && errors.customers ? errors.customers : undefined;
  const heldRecord = errors.note ?? errors.when ?? errors.customers ?? null;
  const heldReview = noteError(note);
  const out = newest(e.outcome_history);
  const impact = e.outcome_impact;
  const done = e.outcome_id !== null && !confirming && !recording;
  const record = async () => {
    if (!capture || Object.keys(recordErrors(form, nowMs())).length > 0) return;
    if ((await m.go(capture, recordInputs(form))) === 'sent') setForm(emptyRecord());
  };
  const confirm = async () => {
    if (!review || noteError(note) !== null) return;
    if ((await m.go(review, { ...(proof ? { evidence_id: Number(proof) } : {}), note: note.trim() })) === 'sent') {
      setProof('');
      setNote('');
    }
  };
  const action = recording && capture ? press(m, capture, 'Record the outcome', heldRecord, () => void record()) : confirming && review ? press(m, review, 'Confirm outcome', heldReview, () => void confirm()) : undefined;
  const impactWords = (n: number | null | undefined) => (n === null || n === undefined ? TEXT.unknown : String(n));
  const sideWords = (s: string | null | undefined) => (s === null || s === undefined ? TEXT.unknown : s.trim() === '' ? TEXT.notRecorded : s);
  const recorded = e.outcome_id !== null;
  return (
    <StationLayout
      id="station-outcome"
      label="Outcome"
      title={title('Outcome · what happened to the fix')}
      badge={done ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          {!recorded && !recording && <Waiting station="outcome" />}
          {recording && (
            <>
              <ColHead title="What happened to the fix" note="Record what was done" />
              <FieldRow label="What was done" why="What was actually done to production, in your words. It is kept with the emergency as the record of the fix." >
                <RowArea label="What was done" value={form.note} onChange={(v) => setForm({ ...form, note: v })} />
              </FieldRow>
              <FieldRow label="Fixed at" why="The day and time the fix went live. It cannot be in the future.">
                <RowDateTime label="Fixed at" value={form.when} onChange={(when) => setForm({ ...form, when })} />
              </FieldRow>
              <FieldRow label="Customers affected" why="Leave this blank if you don’t know. A blank is kept as unknown, never as zero." note={customers}>
                <Stepper label="Customers affected" value={form.customers} onChange={(customers) => setForm({ ...form, customers })} from={0} />
              </FieldRow>
              <FieldRow label="Side effects" why="Leave this blank if you don’t know. A blank is kept as unknown, never as none.">
                <RowArea label="Side effects" value={form.side} onChange={(side) => setForm({ ...form, side })} />
              </FieldRow>
              <ProofRow proofs={captureProofs} value={form.proof} onChange={(p) => setForm({ ...form, proof: p })} />
            </>
          )}
          {recorded && (
            <>
              <ColHead title="What was recorded" note={out ? `By ${out.by}, ${formatDayTime(out.at)}` : 'Recorded'} />
              <FieldRow label="What was done">
                <RowText label="What was done">
                  <span className="em-words">{e.outcome_note ?? TEXT.notRecorded}</span>
                </RowText>
              </FieldRow>
              <FieldRow label="Fixed at">
                <RowText label="Fixed at">{e.implemented_at ? formatDayTime(e.implemented_at) : TEXT.notRecorded}</RowText>
              </FieldRow>
              {impact && (
                <>
                  <FieldRow label="Customers affected">
                    <RowText label="Customers affected">{impactWords(impact.customers_affected)}</RowText>
                  </FieldRow>
                  <FieldRow label="Side effects">
                    <RowText label="Side effects">{sideWords(impact.side_effects)}</RowText>
                  </FieldRow>
                </>
              )}
            </>
          )}
          {confirming && (
            <>
              <ColHead title="Confirm the outcome" note="This isn’t the retrospective" />
              <FieldRow label="Note" why="Say what you checked. Confirming does not decide whether the emergency route was used properly; that comes next.">
                <RowArea label="Note" value={note} onChange={setNote} />
              </FieldRow>
              <ProofRow proofs={reviewProofs} value={proof} onChange={setProof} />
            </>
          )}
          <p className="st-foot">{done ? 'The outcome is recorded and confirmed.' : 'Nothing is recorded as fixed until the outcome is confirmed.'}</p>
        </>
      }
      receipt={
        <Receipt
          title={recording || confirming ? 'Outcome · updates as you change' : 'Outcome · what was recorded'}
          lines={[
            { key: 'when', label: 'Fixed at', value: recording ? (form.when ? formatDayTime(form.when) : DASH) : e.implemented_at ? formatDayTime(e.implemented_at) : DASH },
            { key: 'customers', label: 'Customers affected', value: recording ? (form.customers.trim() === '' ? TEXT.unknown : form.customers.trim()) : impactWords(impact?.customers_affected) },
            { key: 'by', label: 'Recorded by', value: out ? out.by : 'Not yet' },
            { key: 'next', label: 'Next', value: 'Retrospective' },
          ]}
          action={action}
          card={m.phone}
          note={
            recording ? (
              'Records you and the time when you confirm. Nothing to upload.'
            ) : confirming ? (
              'Records you and the time when you confirm.'
            ) : done ? (
              'The Product or Engineering Lead decides afterwards whether the emergency route was used properly.'
            ) : (
              'Waiting for the outcome to be recorded.'
            )
          }
          reference={m.reference}
        />
      }
    />
  );
}

// --- station 4: retrospective decision -----------------------------------------------------------------------------------------

function FollowupList({ readback, caseId }: { readback: Readback; caseId: string }) {
  const [more, setMore] = useState<{ records: Followups['records']; next: number | null } | null>(null);
  const [failed, setFailed] = useState(false);
  const f = readback.followups;
  if (f.kind === 'none') return null;
  if (f.kind === 'hidden') return <p className="st-foot">{TEXT.cantSeeFollowups}</p>;
  if (f.kind === 'failed') return <p className="st-foot">{TEXT.followupsFailed}</p>;
  const records = [...f.data.records, ...(more?.records ?? [])];
  const next = more ? more.next : f.data.next_page;
  const load = async () => {
    if (next === null) return;
    try {
      const page = await call(liveApi.GET('/api/v1/projects/{case_id}/emergency-outcomes/{outcome_id}/followups', { params: { path: { case_id: caseId, outcome_id: f.data.outcome_id }, query: { page: next } } }));
      setMore({ records: [...(more?.records ?? []), ...page.records], next: page.next_page });
      setFailed(false);
    } catch {
      setFailed(true);
    }
  };
  return (
    <>
      <ColHead title="Follow-up changes" note={records.length === 0 ? undefined : `${records.length} so far`} />
      {records.length === 0 ? (
        <p className="st-foot">{TEXT.noFollowups}</p>
      ) : (
        records.map((r) => (
          <div key={r.id} className="st-line">
            <span className="st-line__body">
              <strong>Follow-up change {r.version_id}</strong>
              {r.note.trim() !== '' && <span>{r.note}</span>}
            </span>
            <span className="st-note">{r.closure_id !== null ? 'Completed' : 'Open'}</span>
          </div>
        ))
      )}
      {failed && <p className="st-foot">{TEXT.followupsFailed}</p>}
      {next !== null && (
        <div className="st-add">
          <Button kind="secondary" onClick={() => void load()}>
            Show more
          </Button>
        </div>
      )}
    </>
  );
}

function FollowupForm({ data, m, command }: { data: Followups; m: M; command: CommandDescriptor }) {
  const [form, setForm] = useState(emptyFollowup);
  const errors = followupErrors(form);
  const proofs = data.evidence;
  const held = proofs.length === 0 ? TEXT.noProof : (Object.values(errors)[0] ?? null);
  const add = async () => {
    if (Object.keys(followupErrors(form)).length > 0) return;
    if ((await m.go(command, followupInputs(form))) === 'sent') setForm(emptyFollowup());
  };
  const a = press(m, command, 'Add follow-up change', held, () => void add(), 'secondary');
  return (
    <section aria-label="Add a follow-up change">
      <ColHead title="Add a follow-up change" note="An ordinary change, linked to this emergency" />
      <FieldRow label="Reference">
        <RowInput label="Reference" maxLength={FOLLOWUP_SHORT} value={form.reference} onChange={(reference) => setForm({ ...form, reference })} />
      </FieldRow>
      <FieldRow label="Category" bare>
        <ChoiceGroup label="Category" choices={[{ value: 'Normal', label: 'Normal' }, { value: 'Standard', label: 'Standard' }]} value={form.category || null} onChange={(category) => setForm({ ...form, category })} />
      </FieldRow>
      <FieldRow label="Module">
        <RowInput label="Module" maxLength={FOLLOWUP_SHORT} value={form.module} onChange={(v) => setForm({ ...form, module: v })} />
      </FieldRow>
      <FieldRow label="Description">
        <RowArea label="Description" value={form.description} onChange={(description) => setForm({ ...form, description })} />
      </FieldRow>
      <FieldRow label="Follow-up note">
        <RowArea label="Follow-up note" value={form.note} onChange={(note) => setForm({ ...form, note })} />
      </FieldRow>
      <FieldRow label="Follow-up proof">
        {proofs.length === 0 ? <RowText label="Follow-up proof">{TEXT.noProof}</RowText> : <RowSelect label="Follow-up proof" placeholder="Choose the proof" options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))} value={form.proof} onChange={(proof) => setForm({ ...form, proof })} />}
      </FieldRow>
      <div className="st-add">
        <Button kind="secondary" disabled={a.disabled || a.reason !== null} reason={a.reason} busy={a.busy} busyLabel="Working…" onClick={a.onClick}>
          Add follow-up change
        </Button>
      </div>
    </section>
  );
}

function RetroStation({ m }: { m: M }) {
  const { e } = m;
  const decide = m.cmd(IDS.decide);
  const reconcile = m.cmd(IDS.reconcile);
  const followup = m.cmd(IDS.followup);
  const deciding = decide && offers(e, 'retrospective_decision');
  const [role, setRole] = useState('');
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const proofs = proofsOf(e, PROOF_KINDS.decide);
  const followups = m.readback.followups;
  const canFollow = followups.kind === 'ok' && followups.data.can_manage && (offers(e, 'retrospective_decision') || (e.stage === 'retrospective' && e.decisions.some((d) => d.verdict === 'return')));
  const held = role === '' ? 'Choose the role you are deciding as.' : noteError(note);
  const submit = async (verdict: RetroVerdict) => {
    if (!decide || role === '' || noteError(note) !== null) return;
    if ((await m.go(decide, retroInputs(role, verdict, proof, note))) === 'sent') {
      setRole('');
      setProof('');
      setNote('');
    }
  };
  const buttons: PrimaryAction[] = [];
  if (deciding && decide) {
    buttons.push(press(m, decide, 'Accept the emergency', held, () => void submit('approve')));
    buttons.push(press(m, decide, 'Return', held, () => void submit('return'), 'secondary'));
  }
  if (reconcile && offers(e, 'reconcile_retrospective')) buttons.push(press(m, reconcile, 'Check the result', null, () => void m.go(reconcile), 'secondary'));
  const [first, ...rest] = buttons;
  const out = newest(e.outcome_history);
  const by = newest(e.authorization_history);
  const impact = e.outcome_impact;
  const settled = e.stage === 'report' || e.stage === 'complete';
  return (
    <StationLayout
      id="station-retro"
      label="Retrospective decision"
      title={title('Afterwards · read only')}
      badge={settled ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          {!reached(e, 'retro') && <Waiting station="retro" />}
          {reached(e, 'retro') && (
            <>
              <ColHead title="What was allowed against what was done" note="Both as recorded" />
              <FieldRow label="What was allowed" why="The plan that was preauthorised, as written when the fix was asked for.">
                <RowText label="What was allowed">
                  <span className="em-words">{e.plan.trim() === '' ? TEXT.notRecorded : e.plan}</span>
                </RowText>
              </FieldRow>
              <FieldRow label="What was done" why="What the person who recorded the outcome said was done.">
                <RowText label="What was done">
                  <span className="em-words">{e.outcome_note ?? TEXT.notRecorded}</span>
                </RowText>
              </FieldRow>
              <FieldRow label="Fixed at">
                <RowText label="Fixed at">{e.implemented_at ? formatDayTime(e.implemented_at) : TEXT.notRecorded}</RowText>
              </FieldRow>
              {impact && (
                <>
                  <FieldRow label="Customers affected">
                    <RowText label="Customers affected">{impact.customers_affected === null ? TEXT.unknown : String(impact.customers_affected)}</RowText>
                  </FieldRow>
                  <FieldRow label="Side effects">
                    <RowText label="Side effects">{impact.side_effects === null ? TEXT.unknown : impact.side_effects.trim() === '' ? TEXT.notRecorded : impact.side_effects}</RowText>
                  </FieldRow>
                </>
              )}
            </>
          )}
          <FollowupList readback={m.readback} caseId={m.caseId} />
          {canFollow && followup && followups.kind === 'ok' && <FollowupForm data={followups.data} m={m} command={followup} />}
          <p className="st-foot">{deciding ? 'If you accept it, the emergency moves on to its report. If not, return it with what you want checked.' : settled ? 'The retrospective is decided.' : 'The Product and Engineering Lead decide this once the outcome is confirmed.'}</p>
        </>
      }
      receipt={
        <Receipt
          title={deciding ? 'Retrospective decision · your turn' : 'Retrospective decision · so far'}
          action={first}
          more={rest}
          card={m.phone}
          note={deciding ? 'Records you and the time. Return sends it for follow-up work.' : settled ? 'Nothing more to decide here.' : 'Waiting for the retrospective decision.'}
          reference={m.reference}
        >
          <Chain
            steps={[
              { key: 'authorised', done: by !== null, title: 'Preauthorised', text: when(by, 'Not yet') },
              { key: 'outcome', done: out !== null, title: 'Outcome recorded', text: when(out, 'Not yet') },
              { key: 'decision', done: settled, title: 'Retrospective decision', text: settled ? 'Decided' : deciding ? 'Your decision is needed' : 'Waiting' },
            ]}
          />
          {deciding && (
            <>
              <ReceiptField label="Deciding as">
                <ChoiceGroup label="Deciding as" choices={RETRO_ROLES.map((r) => ({ value: r, label: r }))} value={role || null} onChange={setRole} />
              </ReceiptField>
              <ReceiptField label="Note">
                <RowArea label="Note" value={note} onChange={setNote} />
              </ReceiptField>
              {proofs.length > 0 && (
                <ReceiptField label="Proof">
                  <RowSelect label="Proof" placeholder="Choose a proof record" options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))} value={proof} onChange={setProof} />
                </ReceiptField>
              )}
            </>
          )}
        </Receipt>
      }
    />
  );
}

// --- station 5: report -----------------------------------------------------------------------------------------------------

function ReportStation({ m }: { m: M }) {
  const { e } = m;
  const report = m.cmd(IDS.report);
  const [note, setNote] = useState('');
  const reviewing = report && canReviewReport(e);
  const sections = e.report?.sections ?? [];
  const closed = e.stage === 'complete';
  const buttons: PrimaryAction[] = [];
  if (reviewing && report)
    for (const v of ['approve', 'return', 'reject'] as const)
      buttons.push(
        press(m, report, REPORT_BUTTON[v], reportNoteHeld(v, note), () => {
          if (reportNoteHeld(v, note) !== null) return;
          void m.go(report, { verdict: v, note }).then((out) => out === 'sent' && setNote(''));
        }, v === 'approve' ? 'primary' : 'secondary'),
      );
  const [first, ...rest] = buttons;
  const pdf = e.report && e.report.pdf_url.startsWith('/api/v1/') ? e.report.pdf_url : null;
  const receipts = e.receipt_ids.length;
  return (
    <StationLayout
      id="station-report"
      label="Report"
      title={title('The report · Tola’s draft')}
      badge={closed ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          {!reached(e, 'report') && <Waiting station="report" />}
          {reached(e, 'report') && (
            <>
              <ColHead title="The report" note={e.document_version_id === null ? undefined : `Draft ${e.document_version_id}`} />
              {sections.length > 0 ? (
                sections.map((s) => (
                  <FieldRow key={s.heading} label={headingWords(s.heading)}>
                    <RowText label={headingWords(s.heading)}>
                      <span className="em-words">{s.text.trim() === '' ? TEXT.notRecorded : s.text}</span>
                    </RowText>
                  </FieldRow>
                ))
              ) : (
                <p className="st-foot">{e.document_version_id === null ? TEXT.noVersion : 'You can’t read this report.'}</p>
              )}
            </>
          )}
          <FollowupList readback={m.readback} caseId={m.caseId} />
          <p className="st-foot">{closed ? 'The emergency is closed.' : 'The report goes to its recipients only after it has been reviewed and approved.'}</p>
        </>
      }
      receipt={
        <Receipt
          title={reviewing ? 'The report · your turn' : 'The report · so far'}
          lead={pdf ? <div className="em-pdf"><a className={buttonClass('secondary')} href={pdf} download>Download PDF</a></div> : undefined}
          lines={[
            { key: 'drafted', label: 'Drafted', value: e.document_version_id === null ? 'Not yet' : `Version ${e.document_version_id}` },
            { key: 'verdicts', label: 'Reviewed', value: e.review_verdicts.length === 0 ? 'Not yet' : e.review_verdicts.map((v) => VERDICT_WORD[v] ?? v).join(', ') },
            { key: 'receipts', label: 'Delivery receipts', value: receipts === 0 ? 'None yet' : receipts },
          ]}
          action={first}
          more={rest}
          card={m.phone}
          note={reviewing ? 'Records you and the time. Return and refuse need a note.' : closed ? 'The emergency is closed.' : 'Waiting for the report to be drafted and reviewed.'}
          reference={m.reference}
        >
          {reviewing && (
            <ReceiptField label="Note (needed to return or refuse)">
              <RowArea label="Note (needed to return or refuse)" value={note} onChange={setNote} maxLength={NOTE_LIMIT} />
            </ReceiptField>
          )}
        </Receipt>
      }
    />
  );
}

// --- the page ---------------------------------------------------------------------------------------------------------------

export function EmergencyActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const e = readback.emergency;
  // The result is told from the re-read: a re-read that is not newer than the item the press started from is not a saved change.
  const [unconfirmed, setUnconfirmed] = useState(false);
  const [sent, setSent] = useState(false);
  const [lastId, setLastId] = useState('');
  const [confirming, setConfirming] = useState(false);
  const startedAt = useRef<number | null>(null);
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const checked = async () => {
    const fresh = await reload();
    if (fresh) setUnconfirmed(startedAt.current !== null && fresh.revision === startedAt.current);
    return fresh;
  };
  const send = useWorkCommand({ item: ctx, reload: checked, onAccessLost });
  const reference = useReference([
    {
      key: 'records',
      label: 'The records so far',
      body: (
        <>
          {emergencySections(readback).map((section) => (
            <SectionView key={section.key} section={section} level={3} />
          ))}
        </>
      ),
    },
  ]);
  const go: Go = async (command, inputs = {}) => {
    startedAt.current = ctx.revision;
    setUnconfirmed(false);
    setSent(false);
    setLastId(command.id);
    const out = await send.run(command, inputs);
    setSent(out === 'sent');
    return out;
  };
  const station: StationKey = isStation(viewed) ? viewed : stationOf(e);
  const m: M = { readback, e, caseId: ctx.caseId, send, go, cmd: (id) => commands.find((c) => c.id === id), phone, reference: reference.links, confirming, setConfirming };

  const failure = send.notice?.kind === 'error' ? send.notice : null;
  const failureText = !failure ? null : failure.text === WORK_COMMAND_TEXT.changed ? TEXT.stale : failure.text === CANT && lastId === IDS.report ? TEXT.cantReview : failure.text;
  const showUnconfirmed = sent && unconfirmed;
  useToastWhen(send.notice?.kind === 'success' && !unconfirmed ? send.notice.text : null);

  return (
    <ReceiptProblem.Provider value={failureText}>
      <div className="wr-actions">
        {showUnconfirmed && (
          <Callout kind="problem">
            {TEXT.unconfirmed}{' '}
            <Button kind="secondary" size="sm" onClick={() => void reload()}>
              Check again
            </Button>
          </Callout>
        )}
        {station === 'happened' && <HappenedStation m={m} />}
        {station === 'preauth' && <PreauthStation m={m} />}
        {station === 'outcome' && <OutcomeStation m={m} />}
        {station === 'retro' && <RetroStation m={m} />}
        {station === 'report' && <ReportStation m={m} />}
        <ChangeDocumentReview kind="emergency" workId={ctx.workId} change={e} reload={reload} disabled={send.busy || showUnconfirmed} />
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}
