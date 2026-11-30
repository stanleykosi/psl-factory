'use client';

// F-105: submit a trial balance. Nothing is prefilled: the completeness has no default, and an empty control total is sent as null
// ("Not given"). The file is uploaded into this project through the shared picker; the write takes an evidence id, so the file's
// evidence is chosen from the list the intake read supplies, and a file with none is said not to be evidence yet. The form keeps
// what was typed when a press is refused (a changed list, a 422), and the field messages sit beside their fields.
import { useRef, useState } from 'react';

import { Button, Callout, DateField, RadioGroup, Select, TextField } from '@/components';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';

import { emptySubmit, extractLabel, submitHeld, type IntakeRead, type SubmitForm as Form } from './model';
import type { Notice, Outcome } from './useIntake';

export function SubmitForm({ caseId, intake, notice, busy, locked, onSubmit, onUploaded, onRecord }: { caseId: string; intake: IntakeRead; notice: Notice | null; busy: boolean; locked: boolean; onSubmit: (form: Form) => Promise<Outcome>; onUploaded: () => void; onRecord: (uploadId: number) => Promise<{ outcome: Outcome; evidenceId: number | null }> }) {
  const [form, setForm] = useState<Form>(emptySubmit);
  const [uploaded, setUploaded] = useState<UploadedFile | null>(null);
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const held = submitHeld(form, uploaded !== null, intake.extracts);
  const mine = notice?.scope === 'submit' ? notice : null;
  const filed = notice?.scope === 'file' && notice.kind === 'error' ? notice : null;
  const field = (name: string) => mine?.fields[name];
  const options = intake.extracts.map((e) => ({ value: String(e.id), label: extractLabel(e) }));
  const reason = locked ? 'Check the page before trying again.' : held;
  const box = useRef<HTMLFormElement>(null);

  async function record() {
    if (!uploaded || busy || locked) return;
    const { outcome, evidenceId } = await onRecord(uploaded.upload_id);
    if (outcome === 'sent' && evidenceId !== null) set({ evidenceId: String(evidenceId) });
  }

  async function press() {
    if (held !== null || busy || locked) return;
    if ((await onSubmit(form)) === 'sent') {
      setForm(emptySubmit());
      setUploaded(null);
    }
  }

  return (
    <form
      ref={box}
      id="accounts-submit"
      className="ai-form"
      aria-label="Submit a trial balance"
      onSubmit={(ev) => {
        ev.preventDefault();
        void press();
      }}
    >
      <EvidencePicker
        caseId={caseId}
        label="Trial balance file"
        accept={['.csv']}
        value={uploaded}
        onChange={(file) => {
          setUploaded(file);
          if (file) onUploaded();
        }}
      />
      {options.length === 0 ? (
        <p className="ai-note">No evidence is recorded for this project yet.</p>
      ) : (
        <Select label="Evidence for the trial balance" placeholder="Choose the evidence" options={options} value={form.evidenceId || undefined} onChange={(v) => set({ evidenceId: v })} error={field('evidence_id')} />
      )}
      {uploaded && form.evidenceId === '' && <p className="ai-note">This file is not yet recorded as evidence.</p>}
      {uploaded && form.evidenceId === '' && (
        <div className="ai-buttons">
          <Button kind="secondary" busy={busy} busyLabel="Recording…" disabled={busy || locked} onClick={() => void record()}>
            Record this file as evidence
          </Button>
        </div>
      )}
      {filed && <Callout kind="problem">{filed.text}</Callout>}
      <TextField label="Reference" maxLength={160} value={form.reference} onChange={(ev) => set({ reference: ev.target.value })} error={field('reference')} />
      <TextField label="Entity" value={form.entity} onChange={(ev) => set({ entity: ev.target.value })} error={field('context.entity') ?? field('entity')} />
      <TextField label="Period" hint="Year and month, like 2026-10." placeholder="2026-10" value={form.period} onChange={(ev) => set({ period: ev.target.value })} error={field('context.period') ?? field('period')} />
      <TextField label="Currency" hint="Three capital letters, like NGN." maxLength={3} value={form.currency} onChange={(ev) => set({ currency: ev.target.value })} error={field('context.currency') ?? field('currency')} />
      <TextField label="Accounting basis" value={form.basis} onChange={(ev) => set({ basis: ev.target.value })} error={field('context.accounting_basis') ?? field('accounting_basis')} />
      <DateField label="Extracted at" time value={form.extractedAt} onChange={(v) => set({ extractedAt: v })} error={field('context.extracted_at') ?? field('extracted_at')} />
      <RadioGroup
        legend="Is the extract complete?"
        options={[
          { value: 'complete', label: 'Complete' },
          { value: 'partial', label: 'Partial' },
          { value: 'unknown', label: 'Unknown' },
        ]}
        value={form.completeness || undefined}
        onChange={(v) => set({ completeness: v as Form['completeness'] })}
        error={field('context.completeness') ?? field('completeness')}
      />
      <TextField label="Control total" optional hint="Not given if left empty." value={form.controlTotal} onChange={(ev) => set({ controlTotal: ev.target.value })} error={field('context.control_total') ?? field('control_total')} />
      <Select label="Source evidence" placeholder="Choose the source evidence" options={options} value={form.sourceEvidenceId || undefined} onChange={(v) => set({ sourceEvidenceId: v })} disabled={options.length === 0} error={field('context.source_evidence_id') ?? field('source_evidence_id')} />
      {mine && mine.kind === 'error' && <Callout kind="problem">{mine.text}</Callout>}
      <div className="ai-buttons">
        <Button type="submit" busy={busy} busyLabel="Sending…" disabled={busy || reason !== null} reason={reason}>
          Submit trial balance
        </Button>
      </div>
    </form>
  );
}
