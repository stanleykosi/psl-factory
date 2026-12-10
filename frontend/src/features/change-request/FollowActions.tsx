'use client';

// F-112B: the controls for steps 2 to 5 of a change, drawn inside ChangeActions: review the notice and the go-live note, record the
// execution evidence, close with signatures, retry or cancel a delivery job, restart. Every control exists because the read lists it
// (a document's `verdicts`, a job's `can_retry`, `can_close`, `can_restart`); nothing here knows who may act. One press is one request.
// Sending, locking and error words come from ChangeActions' useWorkCommand. Success is never said here: the sections say what the
// re-read shows.
import { useState } from 'react';

import { Button, DateField, Dialog, Select, TextArea, TextField, type SelectOption } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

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
  /** 10 Dec 2026 (L07 boards): the station page draws one part at a time (the notice, the execution and go-live note, the closure). */
  only?: 'notice' | 'execution' | 'close';
};

const docTitle = (purpose: 'notice' | 'go_live') => (purpose === 'go_live' ? 'Go-live note' : 'Change notice');
const BLANK_CLOSE: CloseChoice = { mode: undefined, receipt: undefined, pm: blankSignature(), client: blankSignature(), note: '' };
const MODES: SelectOption[] = (Object.keys(MODE_WORDS) as CloseMode[]).map((m) => ({ value: m, label: MODE_WORDS[m] }));

function SignatureBlock({ who, draft, proofs, set }: { who: string; draft: SignatureDraft; proofs: SelectOption[]; set: (patch: Partial<SignatureDraft>) => void }) {
  return (
    <div className="wr-block" role="group" aria-label={`${who} signature`}>
      <Select label={`${who} signature proof`} placeholder="Choose the proof" options={proofs} value={draft.evidence} onChange={(evidence) => set({ evidence })} />
      {SIGNATURE_FIELDS.map(([key, label]) => (
        <TextField key={key} label={`${who} ${label.toLowerCase()}`} value={draft[key]} onChange={(e) => set({ [key]: e.target.value })} />
      ))}
      <DateField time label={`${who} signed at`} value={draft.signed_at} onChange={(signed_at) => set({ signed_at })} />
    </div>
  );
}

export function FollowActions({ change: c, commands, blocked, busy, pending, run, only }: Props) {
  const byId = (id: string) => commands.find((x) => x.id === id);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [exec, setExec] = useState<{ kind: string | undefined; evidence: string | undefined; note: string; scope: string }>({ kind: undefined, evidence: undefined, note: '', scope: '' });
  const [closing, setClosing] = useState(only === 'close');
  const [close, setClose] = useState<CloseChoice>(BLANK_CLOSE);
  const [restartReason, setRestartReason] = useState('');
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  /** What this page itself just sent on a close: the read carries no signing mode, so a reload does not show it. */
  const [closedWith, setClosedWith] = useState<{ mode: CloseMode; pm: string; client: string | null } | null>(null);
  const [recorded, setRecorded] = useState<string[]>([]);

  const proofs: SelectOption[] = c.evidence.map((p) => ({ value: String(p.id), label: proofLabel(p) }));
  const reasonFor = (cmd: CommandDescriptor | undefined, own: string | null) => (cmd ? (cmd.disabledReason ?? blocked(cmd.id) ?? own) : 'Not available.');
  const closeCmd = byId('change.close');

  // ---- document review ----
  const reviewing = c.documents.filter((d) => d.verdicts.length > 0 && (only === undefined || (only === 'notice' && d.purpose === 'notice') || (only === 'execution' && d.purpose === 'go_live')));
  const sendReview = (versionId: number, verdict: Verdict) => {
    const choice = { versionId, verdict, note: notes[versionId] ?? '' };
    if (reviewHeld(c, choice) !== null) return;
    void run('change.document_review', reviewInputs(choice)).then((ok) => ok && setNotes((n) => ({ ...n, [versionId]: '' })));
  };

  // ---- execution ----
  const execCmd = byId('change.execution');
  const execOwn = executionHeld(c, exec);

  // ---- delivery jobs ----
  const jobCmd = byId('change.operate_delivery');
  const sendJob = (job: ChangeJob, operation: JobOperation) => {
    const choice = { job, operation, reason: reasons[job.id] ?? '' };
    if (jobHeld(c, choice) !== null) return;
    void run('change.operate_delivery', jobInputs(choice)).then((ok) => ok && setReasons((r) => ({ ...r, [job.id]: '' })));
  };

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
      setClosing(false);
    });
  };
  const receipts: SelectOption[] = receiptChoices(c).map((id) => ({ value: String(id), label: `Receipt ${id}` }));

  // ---- restart ----
  const restartCmd = byId('change.restart');

  const noWords = (cmd: CommandDescriptor | undefined) => (cmd ? (cmd.disabledReason ?? null) : 'Not available.');

  return (
    <>
      {reviewing.map((d) => {
        const title = docTitle(d.purpose);
        const note = notes[d.id] ?? '';
        return (
          <section key={d.id} className="wr-block" aria-label={`Review the ${title.toLowerCase()}`}>
            <h3 className="wr-head">Review the {title.toLowerCase()}</h3>
            <TextArea label={`${title} review note`} limit={NOTE_LIMIT} value={note} onChange={(e) => setNotes((n) => ({ ...n, [d.id]: e.target.value }))} />
            <div className="wr-buttons">
              {d.verdicts.map((verdict) => {
                const cmd = byId('change.document_review');
                const reason = reasonFor(cmd, reviewHeld(c, { versionId: d.id, verdict, note }));
                return (
                  <Button
                    key={verdict}
                    kind={verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary'}
                    disabled={busy || reason !== null}
                    busy={pending === 'change.document_review'}
                    busyLabel="Working…"
                    reason={reason}
                    aria-label={`${VERDICT_WORDS[verdict]} the ${title.toLowerCase()}`}
                    onClick={() => (CONFIRMED.includes(verdict) ? setConfirm({ kind: 'review', versionId: d.id, verdict }) : sendReview(d.id, verdict))}
                  >
                    {VERDICT_WORDS[verdict]}
                  </Button>
                );
              })}
            </div>
          </section>
        );
      })}

      {(only === undefined || only === 'execution') && c.stage === 'execution' && execCmd && (
        <section className="wr-block" aria-label="Record execution evidence">
          <h3 className="wr-head">Record execution evidence</h3>
          {recorded.length > 0 && <p className="wr-line">Sent from this page: {recorded.join(', ')}. The step above updates when the page reads the change again.</p>}
          <Select label="Which step" placeholder="Choose the step" options={EXECUTION_KINDS.map(([value, label]) => ({ value, label }))} value={exec.kind} onChange={(kind) => setExec((e) => ({ ...e, kind }))} />
          <TextArea label="What was done" limit={NOTE_LIMIT} value={exec.note} onChange={(e) => setExec((x) => ({ ...x, note: e.target.value }))} />
          {proofs.length === 0 ? (
            <p className="wr-line">{FOLLOW_TEXT.noProof}</p>
          ) : (
            <Select label="Proof" placeholder="Choose the proof" options={proofs} value={exec.evidence} onChange={(evidence) => setExec((x) => ({ ...x, evidence }))} />
          )}
          <TextArea label="Scope items, one per line" optional limit={NOTE_LIMIT} value={exec.scope} onChange={(e) => setExec((x) => ({ ...x, scope: e.target.value }))} />
          <div className="wr-buttons">
            {(() => {
              const reason = reasonFor(execCmd, execOwn);
              return (
                <Button
                  disabled={busy || reason !== null}
                  busy={pending === execCmd.id}
                  busyLabel="Working…"
                  reason={reason}
                  onClick={() => {
                    const kind = exec.kind;
                    void run(execCmd.id, executionInputs(exec)).then((ok) => {
                      if (!ok) return;
                      setRecorded((r) => [...r, kindWords(kind ?? '')]);
                      setExec({ kind: undefined, evidence: undefined, note: '', scope: '' });
                    });
                  }}
                >
                  Record evidence
                </Button>
              );
            })()}
          </div>
        </section>
      )}

      {only !== 'close' && c.jobs.some((j) => j.can_retry || cancelOffered(j)) && jobCmd && (
        <section className="wr-block" aria-label="Delivery jobs">
          <h3 className="wr-head">Delivery jobs</h3>
          {c.jobs
            .filter((j) => j.can_retry || cancelOffered(j))
            .map((job) => {
              const reasonText = reasons[job.id] ?? '';
              return (
                <div key={job.id} className="wr-block" role="group" aria-label={`Job ${job.id}`}>
                  <h4 className="wr-sub">Job {job.id} · {job.status}</h4>
                  <TextArea label={`Job ${job.id} reason`} limit={NOTE_LIMIT} value={reasonText} onChange={(e) => setReasons((r) => ({ ...r, [job.id]: e.target.value }))} />
                  <div className="wr-buttons">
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
        </section>
      )}

      {(only === undefined || only === 'close') && c.can_close && c.closure_id === null && closeCmd && (
        <section className="wr-block" aria-label="Record signatures">
          <h3 className="wr-head">Record signatures</h3>
          {!closing ? (
            <div className="wr-buttons">
              <Button kind="secondary" disabled={noWords(closeCmd) !== null} reason={noWords(closeCmd)} onClick={() => setClosing(true)}>
                Record signatures
              </Button>
            </div>
          ) : (
            <>
              <Select label="How it is signed" placeholder="Choose" options={MODES} value={close.mode} onChange={(mode) => setClose((f) => ({ ...f, mode: mode as CloseMode }))} />
              {receipts.length === 0 ? (
                <p className="wr-line">No receipt is recorded for the notice or the go-live note yet.</p>
              ) : (
                <Select label="Receipt" placeholder="Choose the receipt" options={receipts} value={close.receipt} onChange={(receipt) => setClose((f) => ({ ...f, receipt }))} />
              )}
              {proofs.length === 0 && <p className="wr-line">{FOLLOW_TEXT.noProof}</p>}
              <p className="wr-line">{FOLLOW_TEXT.signatureHelp}</p>
              <h4 className="wr-sub">PM’s signature</h4>
              <SignatureBlock who="PM" draft={close.pm} proofs={proofs} set={setSig('pm')} />
              {close.mode === 'signed' && (
                <>
                  <h4 className="wr-sub">Client’s signature (recorded by you; the client does not log in)</h4>
                  <SignatureBlock who="Client" draft={close.client} proofs={proofs} set={setSig('client')} />
                </>
              )}
              <TextArea label="Closing note" limit={NOTE_LIMIT} value={close.note} onChange={(e) => setClose((f) => ({ ...f, note: e.target.value }))} />
              <div className="wr-buttons">
                {(() => {
                  const reason = reasonFor(closeCmd, closeHeld(c, close));
                  return (
                    <Button
                      disabled={busy || reason !== null}
                      busy={pending === closeCmd.id}
                      busyLabel="Working…"
                      reason={reason}
                      onClick={() => (close.mode === 'owner_applicability' ? setConfirm({ kind: 'close' }) : sendClose())}
                    >
                      Close the change
                    </Button>
                  );
                })()}
                <Button kind="secondary" disabled={busy} onClick={() => setClosing(false)}>
                  Not now
                </Button>
              </div>
            </>
          )}
        </section>
      )}

      {(only === undefined || only === 'close') && c.closure_id !== null && closedWith && (
        <p className="wr-line">
          Signed from this page: {MODE_WORDS[closedWith.mode]}. PM signature proof no. {closedWith.pm}
          {closedWith.client ? `, client signature proof no. ${closedWith.client}` : ''}.
        </p>
      )}

      {(only === undefined || only === 'close') && c.can_restart && restartCmd && (
        <section className="wr-block" aria-label="Restart the change">
          <h3 className="wr-head">Restart the change</h3>
          <TextArea label="Why restart" limit={RESTART_LIMIT} value={restartReason} onChange={(e) => setRestartReason(e.target.value)} />
          <div className="wr-buttons">
            {(() => {
              const reason = reasonFor(restartCmd, restartHeld(c, restartReason));
              return (
                <Button kind="secondary" disabled={busy || reason !== null} busy={pending === restartCmd.id} busyLabel="Working…" reason={reason} onClick={() => setConfirm({ kind: 'restart' })}>
                  Restart
                </Button>
              );
            })()}
          </div>
        </section>
      )}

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
}
