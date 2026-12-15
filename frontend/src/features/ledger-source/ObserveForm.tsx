'use client';

// F-104: "Record what you found". Nothing is chosen and no file is held when it opens; the button stays off, with its reason beside it,
// until both are set. The proof is a PNG or PDF within the size limit; FileUpload refuses anything else before a request.
import { useState } from 'react';

import { Button, FileUpload, PROOF_MAX_BYTES, Select } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { emptyObserve, observeHeld, PROOF_ACCEPT, STATES, STATE_WORDS, TEXT, type ObserveForm, type Readback, type State } from './labels';

export function ObserveFormView({ readback, command, idle, busy, lock, onRecord }: { readback: Readback; command: CommandDescriptor; idle: boolean; busy: boolean; lock: string | null; onRecord: (state: State, file: File | null) => void }) {
  const [form, setForm] = useState<ObserveForm>(emptyObserve);
  const held = observeHeld(readback, form);
  const reason = command.disabledReason ?? lock ?? held;
  return (
    <form
      className="wr-block"
      aria-label="Record what you found"
      onSubmit={(ev) => {
        ev.preventDefault();
        if (reason === null && idle && form.state !== '') onRecord(form.state, readback.proof_required ? form.file : null);
      }}
    >
      <h3 className="wr-head">Record what you found</h3>
      <Select label="What you found" placeholder="Choose…" options={STATES.map((s) => ({ value: s, label: STATE_WORDS[s] }))} value={form.state} onChange={(v) => setForm({ ...form, state: v as State })} />
      {readback.proof_required && (
        <>
          <p className="wr-line">{TEXT.proofWhy}</p>
          <FileUpload
        label="Proof"
        accept={PROOF_ACCEPT}
        maxBytes={PROOF_MAX_BYTES}
        state={form.file ? { status: 'uploaded', name: form.file.name, size: form.file.size } : { status: 'empty' }}
        onFile={(file) => setForm({ ...form, file })}
        onRemove={() => setForm({ ...form, file: null })}
      />
        </>
      )}
      <div className="wr-buttons">
        <Button type="submit" disabled={!idle || reason !== null} busy={busy} busyLabel="Working…" reason={reason}>
          {command.label}
        </Button>
      </div>
      <p className="wr-line">{TEXT.note}</p>
    </form>
  );
}
