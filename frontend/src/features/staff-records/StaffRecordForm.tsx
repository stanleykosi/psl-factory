'use client';

// F-142: "Record <role>'s decision" on a change: the person writes down what a role with no login decided, as it was reported to
// them. Who reported it, when, how it reached them, the proof and a note go with it, and the record reads "Recorded by <you> for
// <role>". One request per press (the page's sender); the result is told by a toast from the re-read, never from the 200. A step the
// person may not record has no button here: the block above says who can.
import { useState } from 'react';

import { Button, Select, TextArea, TextField, useToastWhen, type SelectOption } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { channelWord, EMPTY_DRAFT, NAME_LIMIT, NOTE_LIMIT, recordHeld, recordInputs, recordWords, verdictWord, type Draft, type StaffStep } from './staffRecords';

type Send = ReturnType<typeof useWorkCommand>;

export function StaffRecordForm({ step, command, send, proofs, blocked }: {
  step: StaffStep;
  command: CommandDescriptor | null;
  send: Send;
  /** The case's proof the change read lists (id and words); the record takes one of these. */
  proofs: { id: number; label: string }[];
  /** A lock or a read in progress elsewhere on the page, as its words, or null. */
  blocked: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [pressed, setPressed] = useState(false);
  const notice = send.notice;
  useToastWhen(pressed && notice?.kind === 'success' ? notice.text : null);
  if (!step.can_record || !command) return null;

  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const held = recordHeld(step, draft, proofs.map((p) => p.id));
  const reason = command.disabledReason ?? blocked ?? held;
  const proofOptions: SelectOption[] = proofs.map((p) => ({ value: String(p.id), label: p.label }));
  const press = () => {
    if (reason !== null) return;
    setPressed(true);
    void send.run(command, recordInputs(step, draft)).then((outcome) => {
      if (outcome === 'sent') {
        setDraft(EMPTY_DRAFT);
        setOpen(false);
      }
    });
  };

  if (!open) {
    return (
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          {recordWords(step)}
        </Button>
      </div>
    );
  }
  const who = step.for_role;
  return (
    <div className="wr-block" role="group" aria-label={recordWords(step)}>
      <Select label={`${who} decision`} placeholder="Choose the decision" options={step.verdicts.map((v) => ({ value: v, label: verdictWord(v) }))} value={draft.verdict} onChange={(verdict) => set({ verdict: verdict as Draft['verdict'] })} />
      <TextField label={`Who reported the ${who} decision`} maxLength={NAME_LIMIT} value={draft.reportedBy} onChange={(ev) => set({ reportedBy: ev.target.value })} />
      <TextField label="When they reported it" type="datetime-local" value={draft.reportedAt} onChange={(ev) => set({ reportedAt: ev.target.value })} />
      <Select label="How it reached you" placeholder="Choose how" options={step.channels.map((c) => ({ value: c, label: channelWord(c) }))} value={draft.channel} onChange={(channel) => set({ channel })} />
      {proofs.length === 0 ? <p className="wr-line">No proof file is recorded for this case yet.</p> : <Select label={`Proof of the ${who} decision`} placeholder="Choose the proof" options={proofOptions} value={draft.proof} onChange={(proof) => set({ proof })} />}
      <TextArea label="Note" limit={NOTE_LIMIT} value={draft.note} onChange={(ev) => set({ note: ev.target.value })} />
      <div className="wr-buttons">
        <Button disabled={send.busy || reason !== null} busy={send.pending === command.id} busyLabel="Working…" reason={reason} onClick={press}>
          Record decision
        </Button>
        <Button kind="secondary" disabled={send.busy} onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
