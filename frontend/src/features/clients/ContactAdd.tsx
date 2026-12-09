'use client';

// SCR-35 project contact: the person the client page offers to record as the primary client contact (the one Engagement
// needs to register a project). Shown only when the server answers the options read, which it does for exactly the people
// allowed to record project contacts. The proof is picked from the project's own records in plain words.
import { useState } from 'react';

import { Button, Select, TextField, ValidationSummary, type FieldProblem } from '@/components';

import type { ContactProof } from './api';
import { useContactAdd } from './useContactAdd';

const KIND_WORDS: Record<string, string> = {
  engagement_source: 'Original client request',
  rfp_outcome: 'Bid outcome',
  policy_decision: 'Recorded decision',
};

/** "Bid outcome" or, when the project has several of one kind, "Bid outcome (2 of 3, newest first)". */
export function proofLabels(proofs: ContactProof[]): { value: string; label: string }[] {
  const total: Record<string, number> = {};
  for (const p of proofs) total[p.kind] = (total[p.kind] ?? 0) + 1;
  const seen: Record<string, number> = {};
  return proofs.map((p) => {
    seen[p.kind] = (seen[p.kind] ?? 0) + 1;
    const word = KIND_WORDS[p.kind] ?? 'Project record';
    return { value: String(p.id), label: total[p.kind] > 1 ? `${word} (${seen[p.kind]} of ${total[p.kind]}, newest first)` : word };
  });
}

export function ContactAdd({ caseId, clientName, onSaved }: { caseId: string; clientName: string; onSaved: () => void }) {
  const { state, save, submit, reset } = useContactAdd(caseId, onSaved);
  const blank = { client_name: clientName, name: '', email: '', role: '', proof: '' };
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [entries, setEntries] = useState(blank);
  if (state.status !== 'ready') return null;
  const set = (key: keyof typeof entries) => (value: string) => setEntries((prev) => ({ ...prev, [key]: value }));
  const proofs = proofLabels(state.options.proofs);
  const busy = save.status === 'saving';

  if (!open) {
    return (
      <Button kind="secondary" className="clients__more" onClick={() => setOpen(true)}>
        Add project contact
      </Button>
    );
  }

  const problems = {
    client_name: entries.client_name.trim() ? undefined : 'Add the client’s name.',
    name: entries.name.trim() ? undefined : 'Add the contact’s name.',
    proof: entries.proof ? undefined : 'Choose the record that shows this person is the client’s contact.',
  };
  const server: Record<string, string> = save.status === 'refused' ? Object.fromEntries(save.error.fields.map((f) => [f.name, f.message])) : {};
  const shown = (key: keyof typeof problems, serverKey: string) => (attempt > 0 ? problems[key] : undefined) ?? server[serverKey];
  const summary: FieldProblem[] = attempt > 0 ? [
    ...(problems.client_name ? [{ fieldId: 'contact-client_name', message: problems.client_name }] : []),
    ...(problems.name ? [{ fieldId: 'contact-name', message: problems.name }] : []),
    ...(problems.proof ? [{ fieldId: 'contact-proof', message: problems.proof }] : []),
  ] : [];

  const close = () => {
    setOpen(false);
    setAttempt(0);
    setEntries(blank);
    reset();
  };
  const send = async () => {
    setAttempt((n) => n + 1);
    if (Object.values(problems).some(Boolean)) return;
    const done = await submit(Number(entries.proof), { client_name: entries.client_name.trim(), name: entries.name.trim(), email: entries.email.trim(), role: entries.role.trim() });
    if (done) close();
  };

  return (
    <form
      className="clients__form"
      aria-label="Add project contact"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <p className="clients__meta">The newest project contact recorded here is the primary client contact used to register the project. Earlier ones stay in the record.</p>
      <ValidationSummary problems={summary} attempt={attempt} />
      <TextField id="contact-client_name" label="Client" value={entries.client_name} maxLength={160} onChange={(e) => set('client_name')(e.target.value)} error={shown('client_name', 'client_name')} />
      <TextField id="contact-name" label="Contact name" value={entries.name} maxLength={160} onChange={(e) => set('name')(e.target.value)} error={shown('name', 'name')} />
      <TextField id="contact-email" label="Email" optional type="email" value={entries.email} maxLength={254} onChange={(e) => set('email')(e.target.value)} error={server.email} />
      <TextField id="contact-role" label="Role or title" optional value={entries.role} maxLength={100} onChange={(e) => set('role')(e.target.value)} error={server.role} />
      <Select
        id="contact-proof"
        label="Record that shows this contact"
        placeholder={proofs.length === 0 ? 'No records to choose from yet' : 'Choose a record'}
        options={proofs}
        value={entries.proof || undefined}
        onChange={set('proof')}
        error={shown('proof', 'evidence')}
        disabled={proofs.length === 0}
      />
      {save.status === 'refused' && save.error.fields.length === 0 && (
        <p className="clients__help" role="alert">
          {save.error.message} Nothing was saved.
        </p>
      )}
      {save.status === 'unsure' && (
        <p className="clients__help" role="alert">
          We couldn’t confirm the contact was saved. Check the list before trying again.
        </p>
      )}
      <div className="clients__formactions">
        <Button type="submit" busy={busy} busyLabel="Saving…">
          Save contact
        </Button>
        <Button kind="secondary" disabled={busy} onClick={close}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
