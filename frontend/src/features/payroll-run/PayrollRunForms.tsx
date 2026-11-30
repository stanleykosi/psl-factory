'use client';

// F-110B: the payroll run's decision and follow-up forms. Each is drawn only when its descriptor exists (the read offers it); the server
// still decides every rule and its refusal is shown as given. A form keeps what was typed when a press is refused. One press sends one
// request. Success is told from the re-read, never from the answer to the press.
import { useState } from 'react';

import { Button, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { ReplacePicker } from './ReplacePicker';
import { correctionInputs, NOTE_LIMIT, REASON_LIMIT, reasonHeld, restartInputs, setHeld, successorInputs, type InputSet } from './payrollRunWrites';
import type { Ops, Run } from './payrollRunModel';

/** What the forms need from the actions component: draw one press button, and send one command. */
export type Pressing = {
  press: (c: CommandDescriptor, label: string, held: string | null, onPress: () => void, kind?: 'primary' | 'secondary') => React.ReactNode;
  run: (c: CommandDescriptor, inputs?: Record<string, unknown>) => Promise<string>;
};

const NO_SET: InputSet = { requestId: null, inputIds: [], hrSnapshotId: null };
const RUN_WORDS = { combine: 'the combined set', match: 'the match', aggregate: 'the totals' } as const;

/** One card per subject to decide: the inputs before any run, then the latest run. Approve and Return need an evidence id that no read
 *  supplies, so the buttons are drawn off with the descriptor's reason and nothing is sent. */
export function ReviewCards({ ops, review, canRevoke }: { ops: Ops; review: CommandDescriptor; canRevoke: boolean }) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const latest = (['aggregate', 'match', 'combine'] as const).map((k) => ops.working.find((w) => w.kind === k)).find((w): w is Run => w !== undefined);
  const cards = latest === undefined ? ops.selected.input_ids.map((id, i) => ({ key: `input-${id}`, title: `Review input ${i + 1}` })) : latest.kind === 'aggregate' && !canRevoke ? [] : [{ key: `run-${latest.id}`, title: `Review ${RUN_WORDS[latest.kind]}` }];
  const reason = review.disabledReason ?? null;
  return (
    <>
      {cards.map((card) => (
        <section key={card.key} className="wr-block" aria-label={card.title}>
          <h3 className="wr-head">{card.title}</h3>
          <TextArea label="Note (needed to return)" limit={NOTE_LIMIT} value={notes[card.key] ?? ''} onChange={(ev) => setNotes({ ...notes, [card.key]: ev.target.value })} />
          <div className="wr-buttons">
            {latest?.kind !== 'aggregate' && (
              <>
                <Button kind="primary" disabled reason={reason ?? undefined}>Approve</Button>
                <Button kind="secondary" disabled>Return</Button>
              </>
            )}
            {canRevoke && <Button kind="secondary" disabled reason={latest?.kind === 'aggregate' ? (reason ?? undefined) : undefined}>Revoke approval</Button>}
            {latest?.kind === 'match' && latest.status === 'held' && latest.counts !== null && <Button kind="secondary" disabled>Approve draft match</Button>}
          </div>
        </section>
      ))}
    </>
  );
}

/** Publish: one press opens the confirmation, the second sends. */
export function PublishForm({ command, p }: { command: CommandDescriptor; p: Pressing }) {
  const [asking, setAsking] = useState(false);
  return (
    <section className="wr-block" aria-label="Publish the totals">
      <h3 className="wr-head">Publish the totals</h3>
      {asking && <p className="wr-line">Publish these totals to the people named in the run.</p>}
      <div className="wr-buttons">
        {!asking ? (
          p.press(command, 'Publish totals', null, () => setAsking(true))
        ) : (
          <>
            {p.press(command, 'Publish now', null, () => void p.run(command).then((o) => o === 'sent' && setAsking(false)))}
            <Button kind="secondary" onClick={() => setAsking(false)}>Not yet</Button>
          </>
        )}
      </div>
    </section>
  );
}

/** Withdraw: a reason and a proof; no read supplies a proof, so the button is off with the descriptor's reason. */
export function WithdrawForm({ command }: { command: CommandDescriptor }) {
  const [reason, setReason] = useState('');
  return (
    <section className="wr-block" aria-label="Withdraw the totals">
      <h3 className="wr-head">Withdraw approval</h3>
      <p className="wr-line">Withdrawing removes these totals from the people who received them.</p>
      <TextArea label="Why they are withdrawn" limit={REASON_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Button kind="secondary" disabled reason={command.disabledReason ?? null}>Withdraw totals</Button>
      </div>
    </section>
  );
}

/** Replace with a successor: opened by a button; the pickers read only then. */
export function SuccessorForm({ command, caseId, p }: { command: CommandDescriptor; caseId: string; p: Pressing }) {
  const [open, setOpen] = useState(false);
  const [set, setSet] = useState<InputSet>(NO_SET);
  const [reason, setReason] = useState('');
  const held = setHeld(set) ?? reasonHeld(reason);
  return (
    <section className="wr-block" aria-label="Replace these totals">
      {!open ? (
        <div className="wr-buttons">
          <Button kind="secondary" onClick={() => setOpen(true)}>Replace these totals</Button>
        </div>
      ) : (
        <>
          <h3 className="wr-head">Replace these totals</h3>
          <ReplacePicker caseId={caseId} onChange={setSet} />
          <TextArea label="Why they are replaced" limit={REASON_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
          <div className="wr-buttons">
            {p.press(command, 'Replace with a new run', held, () => {
              if (held === null) void p.run(command, successorInputs(set, reason)).then((o) => o === 'sent' && setOpen(false));
            })}
            <Button kind="secondary" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </>
      )}
    </section>
  );
}

/** Ask HR to correct: the run's own set is the starting point and may be changed; the reason is the ask. */
export function CorrectionForm({ command, ops, caseId, p }: { command: CommandDescriptor; ops: Ops; caseId: string; p: Pressing }) {
  const [open, setOpen] = useState(false);
  const [set, setSet] = useState<InputSet>(NO_SET);
  const [reason, setReason] = useState('');
  const held = setHeld(set) ?? reasonHeld(reason);
  return (
    <section className="wr-block" aria-label="Ask HR to correct">
      {!open ? (
        <div className="wr-buttons">
          <Button kind="secondary" onClick={() => setOpen(true)}>Ask HR to correct</Button>
        </div>
      ) : (
        <>
          <h3 className="wr-head">Ask HR to correct</h3>
          <ReplacePicker caseId={caseId} initialRequest={ops.request_id} initialSnapshot={ops.selected.hr_snapshot_id} onChange={setSet} />
          <TextArea label="What HR should correct" limit={REASON_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
          <div className="wr-buttons">
            {p.press(command, 'Send to HR', held, () => {
              if (held === null) void p.run(command, correctionInputs(set, reason)).then((o) => o === 'sent' && setOpen(false));
            })}
            <Button kind="secondary" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </>
      )}
    </section>
  );
}

/** Start a corrected run: the read's own values go; the person writes only the reason. */
export function RestartForm({ command, p }: { command: CommandDescriptor; p: Pressing }) {
  const [reason, setReason] = useState('');
  const held = reasonHeld(reason);
  return (
    <section className="wr-block" aria-label="Start a corrected run">
      <h3 className="wr-head">Start a corrected run</h3>
      <TextArea label="Why a new run is needed" limit={REASON_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        {p.press(command, 'Start a corrected run', held, () => {
          if (held === null) void p.run(command, restartInputs(reason)).then((o) => o === 'sent' && setReason(''));
        })}
      </div>
    </section>
  );
}
