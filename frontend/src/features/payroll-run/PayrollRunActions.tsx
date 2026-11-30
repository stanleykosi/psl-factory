'use client';

// F-110: the payroll run's own controls (the adapter's `Actions` slot): the next station's button and "Confirm I received it". Which
// station is next comes from the read; the server decides every rule and a refusal is shown as given. Sending, the press lock, the
// uncertain lock and error words are useWorkCommand's. Success is said only from the re-read (a toast from the sender's own line, and
// the sections the re-read draws). Nothing here reads or shows a row of the run.
import { useState } from 'react';

import { Button, Callout, Link, RadioGroup, useToastWhen } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { CorrectionForm, PublishForm, RestartForm, ReviewCards, SuccessorForm, WithdrawForm, type Pressing } from './PayrollRunForms';
import { ALL_IDS, CODE_WORDS, hrUnconfirmed, IDS, nextStation, NO_PROOF, settled, UNSETTLED_TEXT, type Readback } from './payrollRunModel';

const LOCKED = 'Check the page before trying again.';
const NEED_HR = CODE_WORDS.hr_receipt_missing;

export function PayrollRunActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [chosen, setChosen] = useState<string | undefined>(undefined);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const failure = send.notice?.kind === 'error' ? send.notice : null;
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  if (readback.kind !== 'run') return null;
  const { ops } = readback;
  const unsettled = !settled(ctx.state);
  const locked = ALL_IDS.some((id) => send.lockedReason(id) !== null);
  const why = (c: CommandDescriptor, held: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? (unsettled ? UNSETTLED_TEXT : null) ?? (locked ? LOCKED : null) ?? held;
  const press = (c: CommandDescriptor, held: string | null, onPress: () => void, label: string = c.label, kind: 'primary' | 'secondary' = 'primary') => {
    const reason = why(c, held);
    return (
      <Button key={c.id} kind={kind} disabled={send.busy || reason !== null} busy={send.pending === c.id} busyLabel="Working…" reason={reason} onClick={onPress}>
        {label}
      </Button>
    );
  };
  const forms: Pressing = { press: (c, label, held, onPress, kind) => press(c, held, onPress, label, kind), run: send.run };

  const next = ctx.state === 'verified' || ctx.state === 'cancelled' ? null : nextStation(ops.working);
  const run = next ? cmd(IDS[next]) : undefined;
  const receive = cmd(IDS.receive);
  const hr = ops.hr_receipt;
  const proofs = hr?.proofs ?? [];
  const canConfirm = receive && hr !== null && hr.can_acknowledge && hr.receipt_id === null;
  // one proof is used as it stands; several need a choice; none holds the button
  const proof = proofs.length === 1 ? proofs[0].id : proofs.find((p) => String(p.id) === chosen)?.id;
  const confirmHeld = proofs.length === 0 ? NO_PROOF : proof === undefined ? 'Choose the receipt proof first.' : null;

  const report = typeof readback.report === 'object' && readback.report !== null ? readback.report : null;
  const acknowledge = cmd(IDS.acknowledge);
  // F-108: where the person admitted to the private rows (and to the report) can open them; the page itself asks the API
  const base = `/projects/${encodeURIComponent(ctx.caseId)}/payroll`;
  const match = ops.working.find((w) => w.kind === 'match');

  return (
    <div className="wr-actions">
      {(match || ops.publication_id !== null) && (
        <div className="wr-buttons">
          {match && <Link href={`${base}/runs/${match.id}?work=${ctx.workId}`}>See the match rows</Link>}
          {ops.publication_id !== null && <Link href={`${base}/reports/${ops.publication_id}`}>Open the report</Link>}
        </div>
      )}
      {cmd(IDS.review) && ctx.state !== 'cancelled' && ctx.state !== 'verified' && <ReviewCards ops={ops} review={cmd(IDS.review)!} canRevoke={ops.publication_id !== null} p={forms} />}
      {run && <div className="wr-buttons">{press(run, next === 'match' && hrUnconfirmed(ops) ? NEED_HR : null, () => void send.run(run))}</div>}
      {canConfirm && (
        <section className="wr-block" aria-label="Confirm the HR snapshot">
          <h3 className="wr-head">HR staff snapshot {hr.snapshot_id}</h3>
          {proofs.length > 1 && (
            <RadioGroup legend="Which receipt proof" value={chosen} onChange={setChosen} disabled={send.busy} options={proofs.map((p) => ({ value: String(p.id), label: `${p.kind} · version ${p.version}` }))} />
          )}
          <div className="wr-buttons">
            {press(receive, confirmHeld, () => {
              if (proof !== undefined) void send.run(receive, { evidence_id: proof });
            })}
          </div>
        </section>
      )}
      {cmd(IDS.publish) && <PublishForm command={cmd(IDS.publish)!} p={forms} />}
      {cmd(IDS.withdraw) && <WithdrawForm command={cmd(IDS.withdraw)!} ops={ops} p={forms} />}
      {cmd(IDS.successor) && <SuccessorForm command={cmd(IDS.successor)!} caseId={ctx.caseId} p={forms} />}
      {cmd(IDS.correct) && <CorrectionForm command={cmd(IDS.correct)!} ops={ops} caseId={ctx.caseId} p={forms} />}
      {cmd(IDS.restart) && <RestartForm command={cmd(IDS.restart)!} p={forms} />}
      {acknowledge && report && (
        <section className="wr-block" aria-label="Confirm you received the totals">
          <div className="wr-buttons">{press(acknowledge, null, () => void send.run(acknowledge))}</div>
        </section>
      )}
      {failure && (
        <Callout kind="problem">
          {failure.text}
          {failure.detail && <> {failure.detail}</>}
        </Callout>
      )}
      {(readback.inputsFailed || readback.report === 'failed') && (
        <Callout kind="warning">
          We couldn’t load part of this page.{' '}
          <Button kind="secondary" size="sm" onClick={() => void reload()}>
            Try again
          </Button>
        </Callout>
      )}
    </div>
  );
}
