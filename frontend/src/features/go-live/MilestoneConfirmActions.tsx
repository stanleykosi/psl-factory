'use client';

// F-114B: "Confirm and complete milestone". Drawn only when the replies read says the person can (never from their role). The
// completion evidence is chosen from the read's list with nothing preselected; the acceptance is the read's own. If the read already
// names the milestone it is shown and sent unchanged; otherwise the PMO Lead types the exact name. The result is told from the re-read.
import { useState } from 'react';

import { Select, TextArea, TextField, type SelectOption } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { milestoneHeld, milestoneInputs, NAME_LIMIT, NOTE_LIMIT, TEXT, type Replies } from './goLiveModel';
import { Press, type Send } from './Press';

export function MilestoneConfirmActions({ m, send, command }: { m: Replies['milestone']; send: Send; command: CommandDescriptor | undefined }) {
  const [name, setName] = useState('');
  const [evidence, setEvidence] = useState<string | undefined>();
  const [note, setNote] = useState('');
  if (!command) return null;
  const choice = { name, evidence, note };
  const held = milestoneHeld(m, choice);
  const options: SelectOption[] = m.proof_ids.map((id) => ({ value: String(id), label: `Completion evidence #${id}` }));
  return (
    <section className="wr-block" aria-label="Confirm and complete milestone">
      <h3 className="wr-head">Confirm and complete milestone</h3>
      {m.name !== null ? (
        <p className="wr-line">Milestone: {m.name}</p>
      ) : (
        <TextField label="Milestone name" value={name} maxLength={NAME_LIMIT} onChange={(ev) => setName(ev.target.value)} />
      )}
      {m.proof_ids.length === 0 ? <p className="wr-line">{TEXT.noEvidence}</p> : <Select label="Completion evidence" placeholder="Choose the completion evidence" options={options} value={evidence} onChange={setEvidence} />}
      <TextArea label="Note" optional limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Confirm and complete milestone" held={held} onPress={() => held === null && void send.run(command, milestoneInputs(m, choice))} />
      </div>
    </section>
  );
}
