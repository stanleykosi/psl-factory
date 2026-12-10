'use client';

// F-112B: the controls for steps 5 to 7 of a change: review the notice and the go-live note, record the execution evidence, close with
// signatures, retry or cancel a delivery job, restart. Every control exists because the read lists it (a document's `verdicts`, a job's
// `can_retry`, `can_close`, `can_restart`); nothing here knows who may act. One press is one request. Sending, locking and error words come
// from ChangeActions' useWorkCommand. Success is never said here: the sections say what the re-read shows.
// 10 Dec 2026 (L07 boards 5 to 7): the station pages draw these as rows in the station panel, and the buttons sit in the sticky summary's
// confirm bar. `useFollow` keeps the drafts, the confirmations and the sending; the station places what it returns.
import { useState, type ReactNode } from 'react';

import { Button, DateField, Dialog, Select, TextArea, type SelectOption } from '@/components';
import { ColHead, FieldRow, RowInput } from '@/features/stations/rows';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { PrimaryAction } from '@/features/work-item/live/StationLayout';

import {
  blankSignature,
  cancelOffered,
  closeHeld,
  closeInputs,
  EXECUTION_KINDS,
  executionHeld,
  executionInputs,
  FOLLOW_TEXT,
  jobHeld,
  jobInputs,
  kindWords,
  MODE_WORDS,
  receiptChoices,
  RESTART_LIMIT,
  restartHeld,
  restartInputs,
  reviewHeld,
  reviewInputs,
  SIGNATURE_FIELDS,
  type ChangeJob,
  type CloseChoice,
  type CloseMode,
  type JobOperation,
  type SignatureDraft,
} from './changeBodies';
import { NOTE_LIMIT, proofLabel, type Change, type Verdict } from './changeModel';

const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve', return: 'Return', reject: 'Reject' };
/** Return and reject ask for one more confirmation before they are sent. */
const CONFIRMED: Verdict[] = ['return', 'reject'];

type Confirm =
  | { kind: 'review'; versionId: number; verdict: Verdict }
  | { kind: 'job'; job: ChangeJob; operation: JobOperation }
  | { kind: 'close' }
  | { kind: 'restart' };

type Props = {
  change: Change;
  commands: CommandDescriptor[];
  /** Why no write may be sent now (a lock, a read in progress, a write running), or null. */
  blocked: (id: string) => string | null;
  busy: boolean;
  pending: string | null;
  /** Sends once; resolves true when the write was accepted. */
  run: (id: string, inputs: Record<string, unknown>) => Promise<boolean>;
  /** The station page draws one part: the notice, the execution and go-live note, or the closure. */
  only: 'notice' | 'execution' | 'close';
};

/** What a station places: the rows of its panel, the buttons of its confirm bar and the confirmation dialogs. */
export type Follow = { work: ReactNode; action?: PrimaryAction; more: PrimaryAction[]; dialogs: ReactNode };

const docTitle = (purpose: 'notice' | 'go_live') => (purpose === 'go_live' ? 'Go-live note' : 'Change notice');
const BLANK_CLOSE: CloseChoice = { mode: undefined, receipt: undefined, pm: blankSignature(), client: blankSignature(), note: '' };
const MODES: SelectOption[] = (Object.keys(MODE_WORDS) as CloseMode[]).map((m) => ({ value: m, label: MODE_WORDS[m] }));

/** The signature's rows: the proof, five words copied from it and the time. The label column says what it is; the field's own name says whose. */
function SignatureRows({ who, draft, proofs, set }: { who: string; draft: SignatureDraft; proofs: SelectOption[]; set: (patch: Partial<SignatureDraft>) => void }) {
  return (
    <div role="group" aria-label={`${who} signature`}>
      <FieldRow label="Proof">
        <Select hideLabel label={`${who} signature proof`} placeholder="Choose the proof" options={proofs} value={draft.evidence} onChange={(evidence) => set({ evidence })} />
      </FieldRow>
      {SIGNATURE_FIELDS.map(([key, label]) => (
        <FieldRow key={key} label={label}>
          <RowInput label={`${who} ${label.toLowerCase()}`} maxLength={200} value={draft[key]} onChange={(v) => set({ [key]: v })} />
        </FieldRow>
      ))}
      <FieldRow label="Signed at">
        <DateField time hideLabel label={`${who} signed at`} value={draft.signed_at} onChange={(signed_at) => set({ signed_at })} />
      </FieldRow>
    </div>
  );
}

export function useFollow({ change: c, commands, blocked, busy, pending, run, only }: Props): Follow {
  const byId = (id: string) => commands.find((x) => x.id === id);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [exec, setExec] = useState<{ kind: string | undefined; evidence: string | undefined; note: string; scope: string }>({ kind: undefined, evidence: undefined, note: '', scope: '' });
  const [close, setClose] = useState<CloseChoice>(BLANK_CLOSE);
  const [restartReason, setRestartReason] = useState('');
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  /** What this page itself just sent on a close: the read carries no signing mode, so a reload does not show it. */
  const [closedWith, setClosedWith] = useState<{ mode: CloseMode; pm: string; client: string | null } | null>(null);
  const [recorded, setRecorded] = useState<string[]>([]);

  const proofs: SelectOption[] = c.evidence.map((p) => ({ value: String(p.id), label: proofLabel(p) }));
  const reasonFor = (cmd: CommandDescriptor | undefined, own: string | null) => (cmd ? (cmd.disabledReason ?? blocked(cmd.id) ?? own) : 'Not available.');
  const closeCmd = byId('change.close');
  const action = (a: Omit<PrimaryAction, 'busyLabel' | 'disabled'>): PrimaryAction => ({ ...a, busyLabel: 'Working…', disabled: busy });
  const actions: PrimaryAction[] = [];

  // ---- document review ----
  const reviewing = c.documents.filter((d) => d.verdicts.length > 0 && ((only === 'notice' && d.purpose === 'notice') || (only === 'execution' && d.purpose === 'go_live')));
  const sendReview = (versionId: number, verdict: Verdict) => {
    const choice = { versionId, verdict, note: notes[versionId] ?? '' };
    if (reviewHeld(c, choice) !== null) return;
    void run('change.document_review', reviewInputs(choice)).then((ok) => ok && setNotes((n) => ({ ...n, [versionId]: '' })));
  };
  const reviewRows = reviewing.map((d) => {
    const title = docTitle(d.purpose);
    const note = notes[d.id] ?? '';
    for (const verdict of d.verdicts) {
      const cmd = byId('change.document_review');
      actions.push(
        action({
          label: VERDICT_WORDS[verdict],
          ariaLabel: `${VERDICT_WORDS[verdict]} the ${title.toLowerCase()}`,
          kind: verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary',
          reason: reasonFor(cmd, reviewHeld(c, { versionId: d.id, verdict, note })),
          busy: pending === 'change.document_review',
          onClick: () => (CONFIRMED.includes(verdict) ? setConfirm({ kind: 'review', versionId: d.id, verdict }) : sendReview(d.id, verdict)),
        }),
      );
    }
    return (
      <div key={d.id} role="group" aria-label={`Review the ${title.toLowerCase()}`}>
        <ColHead title={`Review the ${title.toLowerCase()}`} note="Your note goes with your answer" />
        <FieldRow label="Your note" bare>
          <TextArea label={`${title} review note`} limit={NOTE_LIMIT} value={note} onChange={(e) => setNotes((n) => ({ ...n, [d.id]: e.target.value }))} />
        </FieldRow>
      </div>
    );
  });

  // ---- execution ----
  const execCmd = byId('change.execution');
  const execOwn = executionHeld(c, exec);
  const evidenceRows =
    only === 'execution' && c.stage === 'execution' && execCmd ? (
      <div role="group" aria-label="Record execution evidence">
        <ColHead title="Record execution evidence" note="One step at a time" />
        {recorded.length > 0 && <p className="st-foot">Sent from this page: {recorded.join(', ')}. The step above updates when the page reads the change again.</p>}
        <FieldRow label="Which step">
          <Select hideLabel label="Which step" placeholder="Choose the step" options={EXECUTION_KINDS.map(([value, label]) => ({ value, label }))} value={exec.kind} onChange={(kind) => setExec((e) => ({ ...e, kind }))} />
        </FieldRow>
        <FieldRow label="What was done" bare>
          <TextArea label="What was done" limit={NOTE_LIMIT} value={exec.note} onChange={(e) => setExec((x) => ({ ...x, note: e.target.value }))} />
        </FieldRow>
        {proofs.length === 0 ? (
          <FieldRow label="Proof">
            <span className="st-text">{FOLLOW_TEXT.noProof}</span>
          </FieldRow>
        ) : (
          <FieldRow label="Proof">
            <Select hideLabel label="Proof" placeholder="Choose the proof" options={proofs} value={exec.evidence} onChange={(evidence) => setExec((x) => ({ ...x, evidence }))} />
          </FieldRow>
        )}
        <FieldRow label="Scope items" bare>
          <TextArea label="Scope items, one per line" optional limit={NOTE_LIMIT} value={exec.scope} onChange={(e) => setExec((x) => ({ ...x, scope: e.target.value }))} />
        </FieldRow>
      </div>
    ) : null;
  if (evidenceRows && execCmd) {
    actions.push(
      action({
        label: 'Record evidence',
        reason: reasonFor(execCmd, execOwn),
        busy: pending === execCmd.id,
        onClick: () => {
          const kind = exec.kind;
          void run(execCmd.id, executionInputs(exec)).then((ok) => {
            if (!ok) return;
            setRecorded((r) => [...r, kindWords(kind ?? '')]);
            setExec({ kind: undefined, evidence: undefined, note: '', scope: '' });
          });
        },
      }),
    );
  }

  // ---- delivery jobs ----
  const jobCmd = byId('change.operate_delivery');
  const sendJob = (job: ChangeJob, operation: JobOperation) => {
    const choice = { job, operation, reason: reasons[job.id] ?? '' };
    if (jobHeld(c, choice) !== null) return;
    void run('change.operate_delivery', jobInputs(choice)).then((ok) => ok && setReasons((r) => ({ ...r, [job.id]: '' })));
  };
  const jobs = only !== 'close' && jobCmd ? c.jobs.filter((j) => j.can_retry || cancelOffered(j)) : [];
  const jobRows =
    jobs.length > 0 && jobCmd ? (
      <div role="group" aria-label="Delivery jobs">
        <ColHead title="Delivery jobs" note="Retry or cancel with a reason" />
        {jobs.map((job) => {
          const reasonText = reasons[job.id] ?? '';
          return (
            <div key={job.id} role="group" aria-label={`Job ${job.id}`}>
              <FieldRow label={`Job ${job.id} · ${job.status}`} bare>
                <TextArea label={`Job ${job.id} reason`} limit={NOTE_LIMIT} value={reasonText} onChange={(e) => setReasons((r) => ({ ...r, [job.id]: e.target.value }))} />
              </FieldRow>
              <div className="st-choicerow">
                {(['retry', 'cancel'] as const)
                  .filter((op) => (op === 'retry' ? job.can_retry : cancelOffered(job)))
                  .map((operation) => {
                    const reason = reasonFor(jobCmd, jobHeld(c, { job, operation, reason: reasonText }));
                    return (
                      <Button
                        key={operation}
                        kind={operation === 'cancel' ? 'secondary' : 'primary'}
                        disabled={busy || reason !== null}
                        busy={pending === jobCmd.id}
                        busyLabel="Working…"
                        reason={reason}
                        aria-label={`${operation === 'retry' ? 'Retry' : 'Cancel'} job ${job.id}`}
                        onClick={() => setConfirm({ kind: 'job', job, operation })}
                      >
                        {operation === 'retry' ? 'Retry' : 'Cancel'}
                      </Button>
                    );
                  })}
              </div>
            </div>
          );
        })}
      </div>
    ) : null;

  // ---- close ----
  const setSig = (who: 'pm' | 'client') => (patch: Partial<SignatureDraft>) => setClose((f) => ({ ...f, [who]: { ...f[who], ...patch } }));
  const sendClose = () => {
    if (closeHeld(c, close) !== null) return;
    const mode = close.mode;
    const sent = { mode: mode as CloseMode, pm: close.pm.evidence ?? '', client: mode === 'signed' ? (close.client.evidence ?? null) : null };
    void run('change.close', closeInputs(close)).then((ok) => {
      if (!ok) return;
      setClosedWith(sent);
      setClose(BLANK_CLOSE);
    });
  };
  const receipts: SelectOption[] = receiptChoices(c).map((id) => ({ value: String(id), label: `Receipt ${id}` }));
  const closing = only === 'close' && c.can_close && c.closure_id === null && closeCmd;
  const closeRows = closing ? (
    <div role="group" aria-label="Record signatures">
      <ColHead title="Who signs and how" note="Choose one" />
      <FieldRow label="Signing">
        <Select hideLabel label="How it is signed" placeholder="Choose" options={MODES} value={close.mode} onChange={(mode) => setClose((f) => ({ ...f, mode: mode as CloseMode }))} />
      </FieldRow>
      <FieldRow label="Receipt">
        {receipts.length === 0 ? <span className="st-text">No receipt is recorded for the notice or the go-live note yet.</span> : <Select hideLabel label="Receipt" placeholder="Choose the receipt" options={receipts} value={close.receipt} onChange={(receipt) => setClose((f) => ({ ...f, receipt }))} />}
      </FieldRow>
      {proofs.length === 0 && (
        <FieldRow label="Proof">
          <span className="st-text">{FOLLOW_TEXT.noProof}</span>
        </FieldRow>
      )}
      <ColHead title="PM’s signature" note="Internal · copy from the signed proof" />
      <SignatureRows who="PM" draft={close.pm} proofs={proofs} set={setSig('pm')} />
      {close.mode === 'signed' && (
        <>
          <ColHead title="Client’s signature (recorded by you; the client does not log in)" note="Outside proof" />
          <SignatureRows who="Client" draft={close.client} proofs={proofs} set={setSig('client')} />
        </>
      )}
      <FieldRow label="Closing note" bare>
        <TextArea label="Closing note" limit={NOTE_LIMIT} value={close.note} onChange={(e) => setClose((f) => ({ ...f, note: e.target.value }))} />
      </FieldRow>
      <p className="st-foot">{FOLLOW_TEXT.signatureHelp}</p>
    </div>
  ) : null;
  if (closing && closeCmd) {
    actions.push(
      action({
        label: 'Close the change',
        reason: reasonFor(closeCmd, closeHeld(c, close)),
        busy: pending === closeCmd.id,
        onClick: () => (close.mode === 'owner_applicability' ? setConfirm({ kind: 'close' }) : sendClose()),
      }),
    );
  }

  // ---- restart ----
  const restartCmd = byId('change.restart');
  const restarting = only === 'close' && c.can_restart && restartCmd;
  const restartRows = restarting ? (
    <div role="group" aria-label="Restart the change">
      <ColHead title="Restart the change" note="Starts the approvals again" />
      <FieldRow label="Why restart" bare>
        <TextArea label="Why restart" limit={RESTART_LIMIT} value={restartReason} onChange={(e) => setRestartReason(e.target.value)} />
      </FieldRow>
    </div>
  ) : null;
  if (restarting && restartCmd) {
    actions.push(action({ label: 'Restart', kind: 'secondary', reason: reasonFor(restartCmd, restartHeld(c, restartReason)), busy: pending === restartCmd.id, onClick: () => setConfirm({ kind: 'restart' }) }));
  }

  const work = (
    <>
      {reviewRows}
      {evidenceRows}
      {jobRows}
      {closeRows}
      {c.closure_id !== null && closedWith && (
        <p className="st-foot">
          Signed from this page: {MODE_WORDS[closedWith.mode]}. PM signature proof no. {closedWith.pm}
          {closedWith.client ? `, client signature proof no. ${closedWith.client}` : ''}.
        </p>
      )}
      {restartRows}
    </>
  );

  const dialogs = (
    <>
      {confirm?.kind === 'review' && (
        <Dialog
          title={`${VERDICT_WORDS[confirm.verdict]} the ${docTitle(c.documents.find((d) => d.id === confirm.versionId)?.purpose ?? 'notice').toLowerCase()}`}
          actionLabel={VERDICT_WORDS[confirm.verdict]}
          destructive={confirm.verdict === 'reject'}
          onCancel={() => setConfirm(null)}
          onAction={() => {
            const target = confirm;
            setConfirm(null);
            sendReview(target.versionId, target.verdict);
          }}
        >
          <p>Your note goes with it:</p>
          <p className="wr-text">{notes[confirm.versionId] ?? ''}</p>
        </Dialog>
      )}
      {confirm?.kind === 'job' && (
        <Dialog
          title={`${confirm.operation === 'retry' ? 'Retry' : 'Cancel'} job ${confirm.job.id}`}
          actionLabel={confirm.operation === 'retry' ? 'Retry' : 'Cancel the job'}
          destructive={confirm.operation === 'cancel'}
          cancelLabel="Keep it"
          onCancel={() => setConfirm(null)}
          onAction={() => {
            const target = confirm;
            setConfirm(null);
            sendJob(target.job, target.operation);
          }}
        >
          <p>Your reason goes with it:</p>
          <p className="wr-text">{reasons[confirm.job.id] ?? ''}</p>
        </Dialog>
      )}
      {confirm?.kind === 'close' && (
        <Dialog
          title="Close the change"
          actionLabel="Close the change"
          onCancel={() => setConfirm(null)}
          onAction={() => {
            setConfirm(null);
            sendClose();
          }}
        >
          <p>{FOLLOW_TEXT.ownerConfirm}</p>
        </Dialog>
      )}
      {confirm?.kind === 'restart' && (
        <Dialog
          title="Restart the change"
          actionLabel="Restart"
          destructive
          onCancel={() => setConfirm(null)}
          onAction={() => {
            setConfirm(null);
            void run('change.restart', restartInputs(restartReason)).then((ok) => ok && setRestartReason(''));
          }}
        >
          <p>{FOLLOW_TEXT.restartConfirm}</p>
          <p className="wr-text">{restartReason}</p>
        </Dialog>
      )}
    </>
  );

  return { work, action: actions[0], more: actions.slice(1), dialogs };
}
