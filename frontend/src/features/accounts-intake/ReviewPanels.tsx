'use client';

// F-106: the review tasks of a management accounts item, in the accounting panel's `Actions` slot: "Take this review" where the read
// says can_claim, and the verdicts the read lists where it says can_decide, each with the evidence the person reviewed against and
// a note. A verdict the read does not list is never drawn. Nothing here says who may act; a task with neither flag is not drawn.
// One press sends one request through useWorkCommand; the note is kept when a press is refused and nothing is said as done here.
import { useState } from 'react';

import { Button, Select, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { decideHeld, decideInputs, NOTE_MAX, PUBLISH_IDS, PUBLISH_TEXT, VERDICT_LABEL, type Task, type Verdict } from './publishModel';
import type { AccountingRead } from './model';

type Send = ReturnType<typeof useWorkCommand>;
const ORDER: Verdict[] = ['approve', 'return', 'reject'];

function DecidePanel({ task, evidence, commands, send, onNote }: { task: Task; evidence: AccountingRead['review_evidence']; commands: CommandDescriptor[]; send: Send; onNote: (note: string) => void }) {
  const claim = commands.find((c) => c.id === PUBLISH_IDS.claim(task.id));
  const decide = commands.find((c) => c.id === PUBLISH_IDS.decide(task.id));
  const [note, setNote] = useState('');
  const [chosen, setChosen] = useState(evidence.length === 1 ? String(evidence[0].id) : '');
  const options = evidence.map((e) => ({ value: String(e.id), label: `Evidence ${e.id} · version ${e.version} · ${e.kind}` }));
  const offered = ORDER.filter((v) => task.verdicts.includes(v));
  const lock = (c: CommandDescriptor) => c.disabledReason ?? send.lockedReason(c.id);

  async function press(verdict: Verdict) {
    if (!decide || lock(decide) !== null || send.busy || decideHeld(verdict, note, chosen) !== null) return;
    onNote(note);
    if ((await send.run(decide, decideInputs(verdict, note, chosen))) === 'sent') {
      setNote('');
      onNote('');
    }
  }

  return (
    <section className="ai-block" aria-label={task.label}>
      <h3 className="ai-sub">{task.label}</h3>
      {claim && (
        <div className="ai-buttons">
          <Button kind="secondary" busy={send.pending === claim.id} busyLabel="Working…" disabled={send.busy || lock(claim) !== null} reason={lock(claim)} onClick={() => void send.run(claim)}>
            {claim.label}
          </Button>
        </div>
      )}
      {decide && (
        <div className="ai-form">
          {evidence.length === 0 ? (
            <p className="ai-note">{PUBLISH_TEXT.noEvidence}</p>
          ) : (
            <Select label="Reviewed against" placeholder="Choose the evidence" options={options} value={chosen || undefined} onChange={setChosen} />
          )}
          <TextArea label={offered.some((v) => v !== 'approve') ? 'Note (needed to return or reject)' : 'Note'} limit={NOTE_MAX} value={note} onChange={(ev) => setNote(ev.target.value)} />
          <div className="ai-buttons">
            {offered.map((v) => {
              const reason = lock(decide) ?? decideHeld(v, note, chosen);
              return (
                <Button key={v} kind={v === 'approve' ? 'primary' : 'secondary'} busy={send.pending === decide.id} busyLabel="Working…" disabled={send.busy || reason !== null} reason={reason} onClick={() => void press(v)}>
                  {VERDICT_LABEL[v]}
                </Button>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}

export function ReviewPanels({ work, commands, send, onNote }: { work: AccountingRead; commands: CommandDescriptor[]; send: Send; onNote: (note: string) => void }) {
  const tasks = work.tasks.filter((t) => t.can_claim || t.can_decide);
  if (tasks.length === 0) return null;
  return (
    <>
      {tasks.map((t) => (
        <DecidePanel key={`${t.id}-${t.revision}`} task={t} evidence={work.review_evidence} commands={commands} send={send} onNote={onNote} />
      ))}
    </>
  );
}
