'use client';

// F-111B: the three forms of the issue page that are not about messages: post an owner update, record the owner's reply, set an owner.
// Nothing is preselected except the next action (the read's own, editable). A refused press keeps what was typed; an accepted one
// clears the form. One press sends one request, and the result is told from the re-read, never from the answer to the press.
import { useState } from 'react';

import { Button, RadioGroup, Select, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { ProofSelect, TeamFields, type ProofList } from './IssueFields';
import {
  emptyOwner,
  emptyUpdate,
  LIMITS,
  NO_OWNERS,
  OPERATIONS,
  ownerHeld,
  ownerInputs,
  replyInputs,
  updateHeld,
  updateInputs,
  type OwnerForm,
  type ReplyFields,
  type UpdateForm,
} from './issueFollowupCommands';
import type { Followup } from './model';
import { Press, type Panel } from './Press';

type ProofState = { proofs: ProofList; loading: boolean; failed: boolean };

/** Post an update (mode 'update', with the team fields when the owner is a team) or record a reply (mode 'reply', always with them). */
export function UpdateFormView({ mode, team, nextAction, panel, command, proofs }: { mode: 'update' | 'reply'; team: boolean; nextAction: string; panel: Panel; command: CommandDescriptor; proofs: ProofState }) {
  const [form, setForm] = useState<UpdateForm>(() => emptyUpdate());
  const [edited, setEdited] = useState<string | null>(null);
  const effective = { ...form, nextAction: edited ?? nextAction };
  const withTeam = mode === 'reply' || team;
  const held = withTeam && proofs.loading ? 'Loading the proofs.' : withTeam && proofs.failed ? 'We couldn’t load the proofs. Reload the page to try again.' : updateHeld(effective, withTeam);
  const set = <K extends keyof UpdateForm>(key: K, value: UpdateForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const title = mode === 'update' ? 'Post an update' : 'Record the owner’s reply';
  const press = async () => {
    if (held !== null) return;
    const inputs = mode === 'update' ? updateInputs(effective, withTeam) : replyInputs(effective);
    if ((await panel.run(mode, command, inputs)) === 'sent') {
      setForm(emptyUpdate());
      setEdited(null);
    }
  };
  return (
    <section className="wr-block" aria-label={title}>
      <h3 className="wr-head">{title}</h3>
      <Select label="Update type" placeholder="Choose the type of update" options={OPERATIONS.map((o) => ({ value: o.value, label: o.label }))} value={form.operation || undefined} onChange={(v) => set('operation', v)} disabled={panel.busy} />
      <TextArea label="Update" limit={LIMITS.note} value={form.note} disabled={panel.busy} onChange={(ev) => set('note', ev.target.value)} />
      <TextArea label="Next action" limit={LIMITS.nextAction} value={effective.nextAction} disabled={panel.busy} onChange={(ev) => setEdited(ev.target.value)} />
      {withTeam && <TeamFields form={form} disabled={panel.busy} set={(key: keyof ReplyFields, value: string) => set(key, value)} />}
      <ProofSelect {...proofs} optional={!withTeam} value={form.proof} onChange={(v) => set('proof', v)} disabled={panel.busy} />
      <div className="wr-buttons">
        <Press panel={panel} command={command} label={mode === 'update' ? 'Post update' : 'Record the reply'} held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}

/** Set an owner: opened by a button (so the register is read only then); the coordinators and proofs are the register's own lists. */
export function OwnerFormView({ panel, command, owners, proofs, open, onOpen, assignment }: { panel: Panel; command: CommandDescriptor; owners: { id: number; name: string }[]; proofs: ProofState; open: boolean; onOpen: () => void; assignment?: Followup['assignment'] }) {
  const [form, setForm] = useState<OwnerForm>(emptyOwner);
  const set = (key: keyof OwnerForm, value: string) => setForm((f) => ({ ...f, [key]: value }));
  const held = proofs.loading ? 'Loading.' : proofs.failed ? 'We couldn’t load the owners. Reload the page to try again.' : ownerHeld(form, owners.length, proofs.proofs.length, assignment);
  const chosen = owners.some((o) => String(o.id) === form.owner) ? form.owner : undefined;
  const press = async () => {
    if (held !== null) return;
    if ((await panel.run('assign', command, ownerInputs({ ...form, owner: chosen ?? '' }))) === 'sent') setForm(emptyOwner());
  };
  if (!open) {
    return (
      <section className="wr-block" aria-label="Set an owner">
        <h3 className="wr-head">Set an owner</h3>
        <div className="wr-buttons">
          <OpenButton panel={panel} onOpen={onOpen} />
        </div>
      </section>
    );
  }
  return (
    <section className="wr-block" aria-label="Set an owner">
      <h3 className="wr-head">Set an owner</h3>
      <p className="wr-line">{assignment ? 'Choose who owns this issue and who follows it up.' : 'The owner is a person in the factory. Choose who follows this issue up.'}</p>
      {assignment && (
        <>
          <RadioGroup
            legend="Who owns it"
            options={[
              { value: 'person', label: 'A person in the factory' },
              { value: 'team', label: 'An external team' },
            ]}
            value={form.kind || undefined}
            onChange={(v) => set('kind', v)}
            disabled={panel.busy}
          />
          {form.kind === 'team' && (
            <>
              <Select label="Team" placeholder="Choose a team" options={assignment.teams.map((t) => ({ value: t.key, label: t.label }))} value={form.team || undefined} onChange={(v) => set('team', v)} disabled={panel.busy} />
              <Select label="Role they record as" placeholder="Choose a role" options={assignment.recorder_roles.map((r) => ({ value: r, label: r }))} value={form.role || undefined} onChange={(v) => set('role', v)} disabled={panel.busy} />
            </>
          )}
        </>
      )}
      {owners.length === 0 && !proofs.loading && !proofs.failed ? (
        <p className="wr-line">{NO_OWNERS}</p>
      ) : (
        <Select
          label="Follow-up coordinator"
          placeholder={proofs.loading ? 'Loading' : 'Choose a person'}
          options={owners.map((o) => ({ value: String(o.id), label: o.name }))}
          value={chosen}
          onChange={(v) => set('owner', v)}
          disabled={panel.busy || proofs.loading || proofs.failed}
        />
      )}
      {form.kind === 'team' && (
        <>
          <TextArea label="Reason" limit={LIMITS.reason} value={form.reason} disabled={panel.busy} onChange={(ev) => set('reason', ev.target.value)} />
          <ProofSelect {...proofs} value={form.proof} onChange={(v) => set('proof', v)} disabled={panel.busy} />
        </>
      )}
      <div className="wr-buttons">
        <Press panel={panel} command={command} label="Set the owner" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}

function OpenButton({ panel, onOpen }: { panel: Panel; onOpen: () => void }) {
  return (
    <Button kind="secondary" disabled={panel.busy} onClick={onOpen}>
      Set an owner
    </Button>
  );
}
