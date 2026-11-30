'use client';

// F-102B: the write forms of the fixed asset page: the review (one per listed option), capture a register, record dates with a PDF
// proof, and answer a return with a corrected proof. Nothing is preselected; a form keeps what was typed when a press is refused and
// is cleared only when the write was accepted. One press sends one request (useWorkCommand's lock); the result is told from the
// re-read, never from the answer to the press.
import { useState, type ReactNode } from 'react';

import type { LiveAssets } from '@/api/types';
import { Button, DateField, FileUpload, Select, TextArea, TextField } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import {
  ALL_IDS,
  BASES,
  captureHeld,
  captureInputs,
  datesHeld,
  datesInputs,
  emptyDates,
  emptyOpening,
  NOTE_LIMIT,
  openingHeld,
  openingInputs,
  REASON_LIMIT,
  reviewHeld,
  reviewInputs,
  TEXT,
  unclearAssetIds,
  type ReviewForm,
} from './assetsModel';

export type Send = ReturnType<typeof useWorkCommand>;
type Evidence = LiveAssets['review_evidence'];

/** Why this command may not be pressed, or null: the descriptor's own, a lock on any write here, then the form's. */
export const pressReason = (send: Send, command: CommandDescriptor, held: string | null) =>
  command.disabledReason ?? send.lockedReason(command.id) ?? (ALL_IDS.some((id) => send.lockedReason(id) !== null) ? TEXT.locked : null) ?? held;

function Press({ send, command, label, held, onPress, kind = 'primary' }: { send: Send; command: CommandDescriptor; label: string; held: string | null; onPress: () => void; kind?: 'primary' | 'secondary' | 'reject' }) {
  const reason = pressReason(send, command, held);
  return (
    <Button kind={kind} disabled={send.busy || reason !== null} busy={send.pending === command.id} busyLabel="Working…" reason={reason} onClick={onPress}>
      {label}
    </Button>
  );
}

function EvidenceSelect({ evidence, value, onChange }: { evidence: Evidence; value: string; onChange: (v: string) => void }) {
  return (
    <Select
      label="Evidence"
      placeholder="Choose the evidence"
      options={evidence.map((e) => ({ value: String(e.id), label: `${e.kind} · version ${e.version}` }))}
      value={value || undefined}
      onChange={onChange}
    />
  );
}

type FormProps = { send: Send; command: CommandDescriptor; evidence: Evidence; notice: ReactNode };

export function ReviewFormBlock({ form, send, command, evidence, notice, onPress }: FormProps & { form: ReviewForm; onPress: () => void }) {
  const [evidenceId, setEvidenceId] = useState('');
  const [note, setNote] = useState('');
  const press = async (verdict: ReviewForm['verdicts'][number]['verdict']) => {
    if (reviewHeld(verdict, evidence.length, evidenceId, note) !== null) return;
    onPress();
    if ((await send.run(command, reviewInputs(form.option, verdict, evidenceId, note))) === 'sent') {
      setEvidenceId('');
      setNote('');
    }
  };
  return (
    <section className="wr-block" aria-label={form.heading}>
      <h3 className="wr-head">{form.heading}</h3>
      {evidence.length === 0 ? <p className="wr-line">{TEXT.noEvidence}</p> : <EvidenceSelect evidence={evidence} value={evidenceId} onChange={setEvidenceId} />}
      <TextArea label="Note" hint="Needed to return, reject or withdraw" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      <div className="wr-buttons">
        {form.verdicts.map((v) => (
          <Press key={v.verdict} send={send} command={command} label={v.label} kind={v.verdict === 'approve' ? 'primary' : v.verdict === 'reject' ? 'reject' : 'secondary'} held={reviewHeld(v.verdict, evidence.length, evidenceId, note)} onPress={() => void press(v.verdict)} />
        ))}
      </div>
      {notice}
    </section>
  );
}

export function CaptureFormBlock({ send, command, evidence, notice }: FormProps) {
  const [reference, setReference] = useState('');
  const [evidenceId, setEvidenceId] = useState('');
  const held = captureHeld(evidence.length, evidenceId, reference);
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, captureInputs(evidenceId, reference))) === 'sent') {
      setReference('');
      setEvidenceId('');
    }
  };
  return (
    <section className="wr-block" aria-label="Capture the register">
      <h3 className="wr-head">Capture the register</h3>
      <TextField label="Register reference" maxLength={100} value={reference} onChange={(ev) => setReference(ev.target.value)} />
      <EvidenceSelect evidence={evidence} value={evidenceId} onChange={setEvidenceId} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Capture the register" held={held} onPress={() => void press()} />
      </div>
      {notice}
    </section>
  );
}

export function DatesFormBlock({ assets, send, command, evidence, notice }: FormProps & { assets: LiveAssets }) {
  const [form, setForm] = useState(emptyDates);
  const held = datesHeld(evidence.length, form);
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, datesInputs(form))) === 'sent') setForm(emptyDates());
  };
  return (
    <section className="wr-block" aria-label="Record the dates">
      <h3 className="wr-head">Record the dates</h3>
      <Select label="Asset" placeholder="Choose the asset" options={unclearAssetIds(assets).map((id) => ({ value: id, label: id }))} value={form.assetId || undefined} onChange={(v) => setForm({ ...form, assetId: v })} />
      <DateField label="Delivery date" optional value={form.delivery} onChange={(v) => setForm({ ...form, delivery: v })} />
      <DateField label="In-service date" optional value={form.service} onChange={(v) => setForm({ ...form, service: v })} />
      <Select label="How the fraction is decided" placeholder="Choose one" options={BASES} value={form.basis || undefined} onChange={(v) => setForm({ ...form, basis: v })} />
      <EvidenceSelect evidence={evidence} value={form.evidenceId} onChange={(v) => setForm({ ...form, evidenceId: v })} />
      <ProofField file={form.file} onFile={(file) => setForm({ ...form, file })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Record the dates" held={held} onPress={() => void press()} />
      </div>
      {notice}
    </section>
  );
}

export function OpeningFormBlock({ send, command, notice }: Omit<FormProps, 'evidence'>) {
  const [form, setForm] = useState(emptyOpening);
  const held = openingHeld(form);
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, openingInputs(form))) === 'sent') setForm(emptyOpening());
  };
  return (
    <section className="wr-block" aria-label="Correct and resubmit">
      <h3 className="wr-head">Correct and resubmit</h3>
      <TextArea label="Why the proof is corrected" limit={REASON_LIMIT} value={form.reason} onChange={(ev) => setForm({ ...form, reason: ev.target.value })} />
      <ProofField file={form.file} onFile={(file) => setForm({ ...form, file })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Correct and resubmit" held={held} onPress={() => void press()} />
      </div>
      {notice}
    </section>
  );
}

/** The PDF proof, in this action's own field. The zone refuses a wrong type or an oversize file before anything is sent. */
function ProofField({ file, onFile }: { file: File | null; onFile: (f: File | null) => void }) {
  return (
    <FileUpload label="Proof (PDF)" accept={['.pdf']} state={file ? { status: 'uploaded', name: file.name, size: file.size } : { status: 'empty' }} onFile={(f) => onFile(f)} onRemove={() => onFile(null)} />
  );
}
