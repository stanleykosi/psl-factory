'use client';

// F-114B: correct or withdraw the client's current recorded reply. Drawn on a reply only where the read's `corrections[]` has an entry
// for it; the receipt, the reply being replaced and the roles come from that entry, the channels from the read. Every field starts
// empty. The contract needs a recorded proof id even for a withdrawal and no read supplies one (F-114 holds the first reply the
// same way), so the form is drawn but held with "Add a proof first". Nothing is sent to the client.
import { useState } from 'react';

import { Button, Checkbox, Select, TextArea, TextField, formatDayTime, type SelectOption } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { correctionFor, correctionHeld, correctionInputs, FIELD_LIMIT, NOTE_LIMIT, type Correction, type CorrectionChoice, type Replies, type Reply } from './goLiveModel';
import { Press, type Send } from './Press';

const CHANNELS: Record<string, string> = { email: 'Email', customer_portal: 'Customer portal', meeting: 'Meeting', phone: 'Phone', other: 'Other' };
const OUTCOMES: SelectOption[] = [
  { value: 'changes_requested', label: 'Changes requested' },
  { value: 'declined', label: 'Declined' },
];
/** No read supplies a recorded proof id for a reply (F-114's open question), so none is offered. */
const EVIDENCE_ID: number | null = null;

function Form({ r, reply, entry, mode, send, command }: { r: Replies; reply: Reply; entry: Correction; mode: 'correct' | 'withdraw'; send: Send; command: CommandDescriptor }) {
  const [outcome, setOutcome] = useState<string | undefined>();
  const [party, setParty] = useState('');
  const [respondedAt, setRespondedAt] = useState('');
  const [channel, setChannel] = useState<string | undefined>();
  const [role, setRole] = useState<string | undefined>();
  const [note, setNote] = useState('');
  const [attested, setAttested] = useState(false);
  const choice: CorrectionChoice = { mode, outcome, party, respondedAt, channel, role, note, attested, evidenceId: EVIDENCE_ID };
  const held = correctionHeld(r, entry, choice);
  const quote = [reply.party, reply.responded_at === null ? null : formatDayTime(reply.responded_at), reply.note === null ? null : `“${reply.note}”`].filter((x) => x !== null);
  const label = mode === 'withdraw' ? 'Withdraw this reply' : 'Correct this reply';
  return (
    <div className="wr-block" role="group" aria-label={`${label}: reply ${reply.number}`}>
      {quote.length > 0 && (
        <p className="wr-line">
          <strong>Reply being replaced</strong> {quote.join(' · ')}
        </p>
      )}
      {mode === 'correct' && <Select label="What the client said now" placeholder="Choose" options={OUTCOMES} value={outcome} onChange={setOutcome} />}
      <TextField label="Client name" value={party} maxLength={FIELD_LIMIT} onChange={(ev) => setParty(ev.target.value)} />
      <TextField label="Replied at" type="datetime-local" value={respondedAt} onChange={(ev) => setRespondedAt(ev.target.value)} />
      <Select label="Channel" placeholder="Choose a channel" options={r.channels.map((c) => ({ value: c, label: CHANNELS[c] ?? c }))} value={channel} onChange={setChannel} />
      <Select label="Your role" placeholder="Choose your role" options={entry.roles.map((x) => ({ value: x, label: x }))} value={role} onChange={setRole} />
      <TextArea label={mode === 'withdraw' ? 'Why you are withdrawing it' : 'Note'} limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      <Checkbox label="I attest this is what the client told us" checked={attested} onChange={(ev) => setAttested(ev.target.checked)} />
      <div className="wr-buttons">
        <Press send={send} command={command} label={label} held={held} onPress={() => held === null && void send.run(command, correctionInputs(entry, choice))} />
      </div>
    </div>
  );
}

function Row({ r, reply, entry, send, command }: { r: Replies; reply: Reply; entry: Correction; send: Send; command: CommandDescriptor }) {
  const [mode, setMode] = useState<'correct' | 'withdraw' | null>(null);
  return (
    <section className="wr-block" aria-label={`Reply ${reply.number}`}>
      <h3 className="wr-head">Reply {reply.number}</h3>
      <div className="wr-buttons">
        <Button kind="secondary" disabled={send.busy} onClick={() => setMode('correct')}>
          Correct
        </Button>
        <Button kind="secondary" disabled={send.busy} onClick={() => setMode('withdraw')}>
          Withdraw
        </Button>
      </div>
      {mode && <Form key={mode} r={r} reply={reply} entry={entry} mode={mode} send={send} command={command} />}
    </section>
  );
}

export function ReplyCorrectionActions({ r, send, command }: { r: Replies; send: Send; command: CommandDescriptor | undefined }) {
  if (!command) return null;
  return (
    <>
      {r.replies.map((reply) => {
        const entry = correctionFor(r, reply);
        return entry ? <Row key={reply.id} r={r} reply={reply} entry={entry} send={send} command={command} /> : null;
      })}
    </>
  );
}
