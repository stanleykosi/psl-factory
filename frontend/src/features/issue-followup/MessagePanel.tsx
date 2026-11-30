'use client';

// F-111B: "Message the owner", under Chasing. Which step is offered comes from the structure of the newest message (messageSteps.ts),
// never from its wording. Sending is one press, one request, only from a button here: nothing sends on load, a timer, a poll or
// text from an agent. After a send whose result is unknown the page locks and offers only "Check what happened" until a re-read
// shows something new. The result is told from the re-read, and "Delivered" only from a receipt that says so.
import { useState } from 'react';

import { Callout, Checkbox, RadioGroup, Select, TextArea, TextField } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { ProofSelect } from './IssueFields';
import {
  attestHeld,
  attestInputs,
  cancelHeld,
  editHeld,
  emptyAttest,
  IDS,
  LIMITS,
  prepareHeld,
  releaseHeld,
  reviewHeld,
  ROLES,
  SEND_CHANNELS,
  UNCERTAIN,
  type AttestForm,
} from './issueFollowupCommands';
import { messageSteps, type MessageItem } from './messageSteps';
import type { IssueMessages } from './model';
import { Press, type Panel } from './Press';

type Props = { messages: IssueMessages; commands: CommandDescriptor[]; panel: Panel; uncertain: boolean };

const receiptLine = (item: MessageItem) => (!item.receipt ? null : item.receipt.delivered ? 'Delivered' : 'Receipt recorded: not delivered');

export function MessagePanel({ messages, commands, panel, uncertain }: Props) {
  const { current, steps } = messageSteps(messages);
  const [role, setRole] = useState('');
  const [begun, setBegun] = useState<number | null>(null);
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const evidence = messages.evidence;
  const has = (step: (typeof steps)[number]) => !uncertain && steps.includes(step);
  const needsRole = steps.some((s) => s === 'review' || s === 'release' || s === 'check' || s === 'manual' || s === 'cancel');
  const run = panel.run;
  const check = cmd(IDS.lookup);
  const line = current ? receiptLine(current) : null;

  return (
    <section className="wr-block" aria-label="Message the owner">
      <h3 className="wr-head">Message the owner</h3>
      {line && <p className="wr-line">{line}</p>}
      {uncertain && <Callout kind="warning">{UNCERTAIN}</Callout>}
      {needsRole && <Select label="Acting as" placeholder="Choose your role" options={ROLES.map((r) => ({ value: r, label: r }))} value={role || undefined} onChange={setRole} disabled={panel.busy} />}
      {has('prepare') && cmd(IDS.prepare) && <PrepareStep panel={panel} command={cmd(IDS.prepare)!} />}
      {has('edit') && current && cmd(IDS.edit) && <EditStep key={current.draft_id} panel={panel} command={cmd(IDS.edit)!} item={current} evidence={evidence} />}
      {has('review') && cmd(IDS.review) && <ReviewStep panel={panel} command={cmd(IDS.review)!} role={role} evidence={evidence} />}
      {has('release') && cmd(IDS.release) && <ReleaseStep panel={panel} command={cmd(IDS.release)!} role={role} />}
      {steps.includes('check') && check && (
        <div className="wr-buttons">
          <Press
            panel={panel}
            command={check}
            label="Check what happened"
            kind="secondary"
            held={roleOnly(role)}
            onPress={() => void run('lookup', check, { role })}
          />
        </div>
      )}
      {has('manual') && current && cmd(IDS.beginManual) && cmd(IDS.attest) && (
        <ManualStep key={current.dispatch_id} panel={panel} begin={cmd(IDS.beginManual)!} attest={cmd(IDS.attest)!} role={role} evidence={evidence} begun={begun === current.dispatch_id} onBegun={() => setBegun(current.dispatch_id)} />
      )}
      {has('cancel') && cmd(IDS.cancel) && <CancelStep panel={panel} command={cmd(IDS.cancel)!} role={role} />}
    </section>
  );
}

const roleOnly = (role: string) => ((ROLES as readonly string[]).includes(role) ? null : 'Choose who you are acting as.');

function PrepareStep({ panel, command }: { panel: Panel; command: CommandDescriptor }) {
  const [kind, setKind] = useState('');
  const held = prepareHeld(kind);
  return (
    <div className="wr-block">
      <Select label="What to send" placeholder="Choose" options={[{ value: 'request', label: 'Ask for an update' }, { value: 'reminder', label: 'Remind them' }]} value={kind || undefined} onChange={setKind} disabled={panel.busy} />
      <div className="wr-buttons">
        <Press
          panel={panel}
          command={command}
          label="Prepare a message"
          held={held}
          onPress={() => {
            if (held === null) void panel.run('prepare', command, { kind }).then((o) => o === 'sent' && setKind(''));
          }}
        />
      </div>
    </div>
  );
}

type Evidence = IssueMessages['evidence'];
const proofProps = (evidence: Evidence) => ({ proofs: evidence, loading: false, failed: false });

function EditStep({ panel, command, item, evidence }: { panel: Panel; command: CommandDescriptor; item: MessageItem; evidence: Evidence }) {
  const [body, setBody] = useState<string | null>(null);
  const [proof, setProof] = useState('');
  const [reason, setReason] = useState('');
  const text = body ?? item.body;
  const held = editHeld(text, proof, reason, evidence.length);
  return (
    <div className="wr-block">
      <TextArea label="Message" limit={LIMITS.draft} value={text} disabled={panel.busy} onChange={(ev) => setBody(ev.target.value)} />
      <ProofSelect {...proofProps(evidence)} value={proof} onChange={setProof} disabled={panel.busy} />
      <TextArea label="Why you changed it" limit={LIMITS.reason} value={reason} disabled={panel.busy} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Press
          panel={panel}
          command={command}
          label="Edit draft"
          held={held}
          onPress={() => {
            if (held === null) void panel.run('edit', command, { body: text.trim(), evidence_id: Number(proof), reason: reason.trim() }).then((o) => o === 'sent' && (setBody(null), setProof(''), setReason('')));
          }}
        />
      </div>
    </div>
  );
}

function ReviewStep({ panel, command, role, evidence }: { panel: Panel; command: CommandDescriptor; role: string; evidence: Evidence }) {
  const [proof, setProof] = useState('');
  const [reason, setReason] = useState('');
  const held = reviewHeld(role, proof, reason, evidence.length);
  const press = (verdict: 'approve' | 'return' | 'reject') => {
    if (held === null) void panel.run('review', command, { role, verdict, evidence_id: Number(proof), reason: reason.trim() }).then((o) => o === 'sent' && (setProof(''), setReason('')));
  };
  return (
    <div className="wr-block">
      <ProofSelect {...proofProps(evidence)} value={proof} onChange={setProof} disabled={panel.busy} />
      <TextArea label="Your review" limit={LIMITS.reason} value={reason} disabled={panel.busy} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Press panel={panel} command={command} label="Approve" held={held} onPress={() => press('approve')} />
        <Press panel={panel} command={command} label="Return" kind="secondary" held={held} onPress={() => press('return')} />
        <Press panel={panel} command={command} label="Reject" kind="reject" held={held} onPress={() => press('reject')} />
      </div>
    </div>
  );
}

function ReleaseStep({ panel, command, role }: { panel: Panel; command: CommandDescriptor; role: string }) {
  const [channel, setChannel] = useState('');
  const held = releaseHeld(role, channel);
  return (
    <div className="wr-block">
      <Select label="Send it by" placeholder="Choose how" options={SEND_CHANNELS.map((c) => ({ value: c.value, label: c.label }))} value={channel || undefined} onChange={setChannel} disabled={panel.busy} />
      <div className="wr-buttons">
        <Press panel={panel} command={command} label="Send to the owner" held={held} onPress={() => held === null && void panel.run('release', command, { role, channel })} />
      </div>
    </div>
  );
}

function ManualStep({ panel, begin, attest, role, evidence, begun, onBegun }: { panel: Panel; begin: CommandDescriptor; attest: CommandDescriptor; role: string; evidence: Evidence; begun: boolean; onBegun: () => void }) {
  const [form, setForm] = useState<AttestForm>(emptyAttest);
  const set = <K extends keyof AttestForm>(key: K, value: AttestForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const held = attestHeld(role, form, evidence.length);
  return (
    <div className="wr-block">
      <h4 className="wr-sub">Record it by hand</h4>
      {!begun ? (
        <div className="wr-buttons">
          <Press panel={panel} command={begin} label="Begin recording by hand" kind="secondary" held={null} onPress={() => void panel.run('begin_manual', begin, {}).then((o) => o === 'sent' && onBegun())} />
        </div>
      ) : (
        <>
          <ProofSelect {...proofProps(evidence)} value={form.proof} onChange={(v) => set('proof', v)} disabled={panel.busy} />
          <TextField label="Reference" maxLength={LIMITS.reference} value={form.reference} disabled={panel.busy} onChange={(ev) => set('reference', ev.target.value)} />
          <RadioGroup legend="Was it delivered?" options={[{ value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }]} value={form.delivered || undefined} onChange={(v) => set('delivered', v)} disabled={panel.busy} />
          <TextField label="When it was delivered" optional type="datetime-local" value={form.deliveredAt} disabled={panel.busy} onChange={(ev) => set('deliveredAt', ev.target.value)} />
          <Checkbox label="I checked the source" checked={form.checked} disabled={panel.busy} onChange={() => set('checked', !form.checked)} />
          <div className="wr-buttons">
            <Press panel={panel} command={attest} label="Record what happened" held={held} onPress={() => held === null && void panel.run('attest', attest, attestInputs(role, form)).then((o) => o === 'sent' && setForm(emptyAttest()))} />
          </div>
        </>
      )}
    </div>
  );
}

function CancelStep({ panel, command, role }: { panel: Panel; command: CommandDescriptor; role: string }) {
  const [reason, setReason] = useState('');
  const held = cancelHeld(role, reason);
  return (
    <div className="wr-block">
      <TextArea label="Why cancel the send" limit={LIMITS.reason} value={reason} disabled={panel.busy} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Press panel={panel} command={command} label="Cancel the send" kind="secondary" held={held} onPress={() => held === null && void panel.run('cancel', command, { role, reason: reason.trim() }).then((o) => o === 'sent' && setReason(''))} />
      </div>
    </div>
  );
}
