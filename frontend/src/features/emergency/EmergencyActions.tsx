'use client';

// F-69: the emergency page's own controls (the adapter's `Actions` slot): authorise, record the outcome, confirm it, record the
// retrospective decision, check the result, review the report and add follow-up changes. A control is drawn only for an action the
// read lists in `actions[]`; the page has no rule about who may act. Proof is chosen from the evidence the read lists (no upload on
// this line). One press sends one request; a refused press keeps what was typed; "saved" is said only when the re-read is newer.
// Sending, the press lock and error words are useWorkCommand's.
import { useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { Button, Callout, DateField, RadioGroup, Select, TextArea, TextField, useToastWhen } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand, WORK_COMMAND_TEXT, type WorkCommandOutcome } from '@/features/workspace/useWorkCommand';

import {
  ALL_IDS,
  canReviewReport,
  emptyFollowup,
  emptyRecord,
  followupErrors,
  followupInputs,
  FOLLOWUP_SHORT,
  IDS,
  noteError,
  NOTE_LIMIT,
  offers,
  preauthInputs,
  PROOF_KINDS,
  proofLabel,
  proofsOf,
  recordErrors,
  recordInputs,
  REPORT_BUTTON,
  reportNoteHeld,
  RETRO_BUTTON,
  RETRO_ROLES,
  retroInputs,
  TEXT,
  VERDICT_WORD,
  type Followups,
  type Readback,
  type ReportVerdict,
  type RetroVerdict,
} from './emergencyModel';

type Send = ReturnType<typeof useWorkCommand>;
type Go = (command: CommandDescriptor, inputs?: Record<string, unknown>) => Promise<WorkCommandOutcome>;
const CANT = 'You can’t do this.';

function Press({
  send,
  command,
  label,
  held,
  onPress,
  kind = 'primary',
}: {
  send: Send;
  command: CommandDescriptor;
  label: string;
  held: string | null;
  onPress: () => void;
  kind?: 'primary' | 'secondary';
}) {
  const reason = command.disabledReason ?? send.lockedReason(command.id) ?? (ALL_IDS.some((id) => send.lockedReason(id) !== null) ? TEXT.locked : null) ?? held;
  return (
    <Button kind={kind} disabled={send.busy || reason !== null} busy={send.pending === command.id} busyLabel="Working…" reason={reason} onClick={onPress}>
      {label}
    </Button>
  );
}

const proofOptions = (list: { id: number; kind: string; version: number }[]) => list.map((p) => ({ value: String(p.id), label: proofLabel(p) }));

function ProofSelect({
  proofs,
  value,
  onChange,
  error,
  label = 'Proof (optional)',
  optional = true,
}: {
  label?: string;
  proofs: { id: number; kind: string; version: number }[];
  value: string;
  onChange: (v: string) => void;
  error?: string;
  optional?: boolean;
}) {
  if (proofs.length === 0) return <p className="wr-line">{optional ? 'Your note will be recorded as evidence.' : TEXT.noProof}</p>;
  return <Select label={label} optional={optional} placeholder="Choose a proof record" options={proofOptions(proofs)} value={value || undefined} onChange={onChange} error={error} />;
}

function PreauthForm({ readback, send, go, command }: { readback: Readback; send: Send; go: Go; command: CommandDescriptor }) {
  const options = readback.emergency.options;
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const [tried, setTried] = useState(false);
  const proofs = proofsOf(readback.emergency, PROOF_KINDS.preauth);
  const option = options[selectedIdx] ?? options[0];
  if (!option) return null;
  const press = async (verdict: ReportVerdict) => {
    setTried(true);
    if (noteError(note) !== null) return;
    if ((await go(command, preauthInputs(option.role, option.authority_role, verdict, proof, note))) === 'sent') {
      setProof('');
      setNote('');
      setTried(false);
    }
  };
  return (
    <section className="wr-block" aria-label="Preauthorise the emergency fix">
      <h3 className="wr-head">Preauthorise the emergency fix</h3>
      {options.length > 1 && (
        <Select
          label="Deciding as"
          placeholder="Choose your role"
          options={options.map((o, idx) => ({ value: String(idx), label: o.role === o.authority_role ? o.role : `${o.role} (${o.authority_role})` }))}
          value={String(selectedIdx)}
          onChange={(v) => setSelectedIdx(Number(v))}
        />
      )}
      {options.length === 1 && (
        <p className="wr-line">Deciding as {option.role === option.authority_role ? option.role : `${option.role} (${option.authority_role})`}</p>
      )}
      <TextArea label="Note" limit={NOTE_LIMIT} value={note} error={tried ? (noteError(note) ?? undefined) : undefined} onChange={(ev) => setNote(ev.target.value)} />
      <ProofSelect proofs={proofs} value={proof} onChange={setProof} />
      <div className="wr-buttons">
        {option.verdicts.map((v) => (
          <Press
            key={v}
            send={send}
            command={command}
            label={v === 'approve' ? 'Preauthorise' : v === 'return' ? 'Return' : 'Refuse'}
            held={null}
            kind={v === 'approve' ? 'primary' : 'secondary'}
            onPress={() => void press(v as ReportVerdict)}
          />
        ))}
      </div>
    </section>
  );
}

function RecordForm({ readback, send, go, command }: { readback: Readback; send: Send; go: Go; command: CommandDescriptor }) {
  const [form, setForm] = useState(emptyRecord);
  const [tried, setTried] = useState<number | null>(null);
  const proofs = proofsOf(readback.emergency, PROOF_KINDS.capture);
  const errors = tried !== null ? recordErrors(form, tried) : {};
  const press = async () => {
    const now = Date.now();
    setTried(now);
    if (Object.keys(recordErrors(form, now)).length > 0) return;
    if ((await go(command, recordInputs(form))) === 'sent') {
      setForm(emptyRecord());
      setTried(null);
    }
  };
  return (
    <section className="wr-block" aria-label="Record what happened">
      <h3 className="wr-head">Record what happened</h3>
      <TextArea label="What was done" limit={NOTE_LIMIT} value={form.note} error={errors.note} onChange={(ev) => setForm({ ...form, note: ev.target.value })} />
      <DateField time label="Implemented at" value={form.when} error={errors.when} onChange={(when) => setForm({ ...form, when })} />
      <TextField
        label="Customers affected"
        optional
        inputMode="numeric"
        hint="Leave blank if you don’t know."
        value={form.customers}
        error={errors.customers}
        onChange={(ev) => setForm({ ...form, customers: ev.target.value })}
      />
      <TextField label="Side effects" optional hint="Leave blank if you don’t know." value={form.side} onChange={(ev) => setForm({ ...form, side: ev.target.value })} />
      <ProofSelect proofs={proofs} value={form.proof} error={errors.proof} onChange={(proof) => setForm({ ...form, proof })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Record outcome" held={null} onPress={() => void press()} />
      </div>
    </section>
  );
}

function ReviewForm({ readback, send, go, command }: { readback: Readback; send: Send; go: Go; command: CommandDescriptor }) {
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const [tried, setTried] = useState(false);
  const proofs = proofsOf(readback.emergency, PROOF_KINDS.review);
  const press = async () => {
    setTried(true);
    if (noteError(note) !== null) return;
    if ((await go(command, { ...(proof ? { evidence_id: Number(proof) } : {}), note: note.trim() })) === 'sent') {
      setProof('');
      setNote('');
      setTried(false);
    }
  };
  return (
    <section className="wr-block" aria-label="Review the outcome">
      <h3 className="wr-head">Review the outcome</h3>
      <TextArea label="Note" limit={NOTE_LIMIT} value={note} error={tried ? (noteError(note) ?? undefined) : undefined} onChange={(ev) => setNote(ev.target.value)} />
      <ProofSelect proofs={proofs} value={proof} onChange={setProof} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Confirm outcome" held={null} onPress={() => void press()} />
      </div>
    </section>
  );
}

function RetroForm({ readback, send, go, command }: { readback: Readback; send: Send; go: Go; command: CommandDescriptor }) {
  const [role, setRole] = useState('');
  const [proof, setProof] = useState('');
  const [note, setNote] = useState('');
  const [tried, setTried] = useState(false);
  const proofs = proofsOf(readback.emergency, PROOF_KINDS.decide);
  const press = async (verdict: RetroVerdict) => {
    setTried(true);
    if (role === '' || noteError(note) !== null) return;
    if ((await go(command, retroInputs(role, verdict, proof, note))) === 'sent') {
      setRole('');
      setProof('');
      setNote('');
      setTried(false);
    }
  };
  return (
    <section className="wr-block" aria-label="Retrospective decision">
      <h3 className="wr-head">Retrospective decision</h3>
      <RadioGroup
        legend="Deciding as"
        options={RETRO_ROLES.map((r) => ({ value: r, label: r }))}
        value={role || undefined}
        onChange={setRole}
        error={tried && role === '' ? 'Choose a role' : undefined}
      />
      <TextArea label="Note" limit={NOTE_LIMIT} value={note} error={tried ? (noteError(note) ?? undefined) : undefined} onChange={(ev) => setNote(ev.target.value)} />
      <ProofSelect proofs={proofs} value={proof} onChange={setProof} />
      <div className="wr-buttons">
        {(['approve', 'return'] as const).map((v) => (
          <Press key={v} send={send} command={command} label={RETRO_BUTTON[v]} held={null} kind={v === 'approve' ? 'primary' : 'secondary'} onPress={() => void press(v)} />
        ))}
      </div>
    </section>
  );
}

function ReportForm({ send, go, command }: { send: Send; go: Go; command: CommandDescriptor }) {
  const [note, setNote] = useState('');
  const press = async (verdict: ReportVerdict) => {
    if (reportNoteHeld(verdict, note) !== null) return;
    if ((await go(command, { verdict, note })) === 'sent') setNote('');
  };
  return (
    <section className="wr-block" aria-label="Review the report">
      <h3 className="wr-head">Review the report</h3>
      <TextArea label="Note (needed to return or refuse)" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      <div className="wr-buttons">
        {(['approve', 'return', 'reject'] as const).map((v) => (
          <Press key={v} send={send} command={command} label={REPORT_BUTTON[v]} held={reportNoteHeld(v, note)} kind={v === 'approve' ? 'primary' : 'secondary'} onPress={() => void press(v)} />
        ))}
      </div>
    </section>
  );
}

function FollowupForm({ data, send, go, command }: { data: Followups; send: Send; go: Go; command: CommandDescriptor }) {
  const [form, setForm] = useState(emptyFollowup);
  const [tried, setTried] = useState(false);
  const errors = tried ? followupErrors(form) : {};
  const proofs = data.evidence;
  const press = async () => {
    setTried(true);
    if (Object.keys(followupErrors(form)).length > 0) return;
    if ((await go(command, followupInputs(form))) === 'sent') {
      setForm(emptyFollowup());
      setTried(false);
    }
  };
  return (
    <section className="wr-block" aria-label="Add a follow-up change">
      <h3 className="wr-head">Add a follow-up change</h3>
      <TextField label="Reference" maxLength={FOLLOWUP_SHORT} value={form.reference} error={errors.reference} onChange={(ev) => setForm({ ...form, reference: ev.target.value })} />
      <RadioGroup
        legend="Category"
        options={[
          { value: 'Normal', label: 'Normal' },
          { value: 'Standard', label: 'Standard' },
        ]}
        value={form.category || undefined}
        onChange={(category) => setForm({ ...form, category })}
        error={errors.category}
      />
      <TextField label="Module" maxLength={FOLLOWUP_SHORT} value={form.module} error={errors.module} onChange={(ev) => setForm({ ...form, module: ev.target.value })} />
      <TextArea label="Description" limit={NOTE_LIMIT} value={form.description} error={errors.description} onChange={(ev) => setForm({ ...form, description: ev.target.value })} />
      <TextArea label="Follow-up note" limit={NOTE_LIMIT} value={form.note} error={errors.note} onChange={(ev) => setForm({ ...form, note: ev.target.value })} />
      <ProofSelect label="Follow-up proof" optional={false} proofs={proofs} value={form.proof} error={errors.proof} onChange={(proof) => setForm({ ...form, proof })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Add follow-up change" held={proofs.length === 0 ? TEXT.noProof : null} onPress={() => void press()} />
      </div>
    </section>
  );
}

function FollowupList({ readback, caseId }: { readback: Readback; caseId: string }) {
  const [more, setMore] = useState<{
    records: Followups['records'];
    next: number | null;
  } | null>(null);
  const [failed, setFailed] = useState(false);
  const f = readback.followups;
  if (f.kind === 'none') return null;
  if (f.kind === 'hidden') return <p className="wr-line">{TEXT.cantSeeFollowups}</p>;
  if (f.kind === 'failed') return <p className="wr-line">{TEXT.followupsFailed}</p>;
  const records = [...f.data.records, ...(more?.records ?? [])];
  const next = more ? more.next : f.data.next_page;
  const load = async () => {
    if (next === null) return;
    try {
      const page = await call(
        liveApi.GET('/api/v1/projects/{case_id}/emergency-outcomes/{outcome_id}/followups', {
          params: {
            path: { case_id: caseId, outcome_id: f.data.outcome_id },
            query: { page: next },
          },
        }),
      );
      setMore({
        records: [...(more?.records ?? []), ...page.records],
        next: page.next_page,
      });
      setFailed(false);
    } catch {
      setFailed(true);
    }
  };
  return (
    <section className="wr-block" aria-label="Follow-up changes">
      <h3 className="wr-head">Follow-up changes</h3>
      {records.length === 0 ? (
        <p className="wr-line">{TEXT.noFollowups}</p>
      ) : (
        <ul className="wr-list">
          {records.map((r) => (
            <li key={r.id}>
              Follow-up change {r.version_id} · {r.closure_id !== null ? 'Completed' : 'Open'}
              {r.note.trim() !== '' && <> · {r.note}</>}
            </li>
          ))}
        </ul>
      )}
      {failed && <p className="wr-line">{TEXT.followupsFailed}</p>}
      {next !== null && (
        <Button kind="secondary" onClick={() => void load()}>
          Show more
        </Button>
      )}
    </section>
  );
}

export function EmergencyActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const e = readback.emergency;
  // The result is told from the re-read: a re-read that is not newer than the item the press started from is not a saved change.
  const [unconfirmed, setUnconfirmed] = useState(false);
  const [sent, setSent] = useState(false);
  const [lastId, setLastId] = useState('');
  const startedAt = useRef<number | null>(null);
  const checked = async () => {
    const fresh = await reload();
    if (fresh) setUnconfirmed(startedAt.current !== null && fresh.revision === startedAt.current);
    return fresh;
  };
  const send = useWorkCommand({ item: ctx, reload: checked, onAccessLost });
  const [confirming, setConfirming] = useState(false);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const go: Go = async (command, inputs = {}) => {
    startedAt.current = ctx.revision;
    setUnconfirmed(false);
    setSent(false);
    setLastId(command.id);
    const out = await send.run(command, inputs);
    setSent(out === 'sent');
    return out;
  };

  const preauth = cmd(IDS.preauth);
  const authorize = cmd(IDS.authorize);
  const capture = cmd(IDS.capture);
  const review = cmd(IDS.review);
  const decide = cmd(IDS.decide);
  const reconcile = cmd(IDS.reconcile);
  const report = cmd(IDS.report);
  const followup = cmd(IDS.followup);
  const followups = readback.followups;
  const canFollow = followups.kind === 'ok' && followups.data.can_manage && (offers(e, 'retrospective_decision') || (e.stage === 'retrospective' && e.decisions.some((d) => d.verdict === 'return')));

  const failure = send.notice?.kind === 'error' ? send.notice : null;
  const failureText = !failure ? null : failure.text === WORK_COMMAND_TEXT.changed ? TEXT.stale : failure.text === CANT && lastId === IDS.report ? TEXT.cantReview : failure.text;
  const showUnconfirmed = sent && unconfirmed;
  useToastWhen(send.notice?.kind === 'success' && !unconfirmed ? send.notice.text : null);

  return (
    <div className="wr-actions">
      {preauth && offers(e, 'preauthorization_decision') && e.options.length > 0 && (
        <PreauthForm readback={readback} send={send} go={go} command={preauth} />
      )}
      {authorize && offers(e, 'authorize') && (
        <section className="wr-block" aria-label="Authorise the change">
          {confirming ? (
            <div className="wr-buttons">
              <p className="wr-line">Authorise this emergency change?</p>
              <Button kind="secondary" onClick={() => setConfirming(false)}>
                Cancel
              </Button>
              <Press
                send={send}
                command={authorize}
                label="Yes, authorise"
                held={null}
                onPress={() => {
                  setConfirming(false);
                  void go(authorize);
                }}
              />
            </div>
          ) : (
            <div className="wr-buttons">
              <Press send={send} command={authorize} label="Authorise the change" held={null} onPress={() => setConfirming(true)} />
            </div>
          )}
        </section>
      )}
      {capture && offers(e, 'capture_outcome') && <RecordForm readback={readback} send={send} go={go} command={capture} />}
      {review && offers(e, 'record_review') && <ReviewForm readback={readback} send={send} go={go} command={review} />}
      {decide && offers(e, 'retrospective_decision') && <RetroForm readback={readback} send={send} go={go} command={decide} />}
      {reconcile && offers(e, 'reconcile_retrospective') && (
        <div className="wr-buttons">
          <Press send={send} command={reconcile} label="Check the result" held={null} kind="secondary" onPress={() => void go(reconcile)} />
        </div>
      )}
      <FollowupList readback={readback} caseId={ctx.caseId} />
      {canFollow && followup && followups.kind === 'ok' && <FollowupForm data={followups.data} send={send} go={go} command={followup} />}
      {report && canReviewReport(e) && <ReportForm send={send} go={go} command={report} />}
      {failureText && <Callout kind="problem">{failureText}</Callout>}
      {showUnconfirmed && (
        <Callout kind="problem">
          {TEXT.unconfirmed}{' '}
          <Button kind="secondary" size="sm" onClick={() => void reload()}>
            Check again
          </Button>
        </Callout>
      )}
    </div>
  );
}
