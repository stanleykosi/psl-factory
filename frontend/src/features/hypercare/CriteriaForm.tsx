'use client';

// F-115B: "Set the criteria": drafts the stability criteria for a separate policy review. A draft replaces nothing until it is reviewed.
// Nothing is prefilled (no window, owner, unit or threshold); the clock and financial controls are fixed words, not fields. The issue
// clearance is not drawn: it needs a reader no read here names. The policy decision is chosen from the proofs the read serves.
import { useState } from 'react';

import { Button, Checkbox, Select, TextField } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import {
  criteriaHeld,
  criteriaInputs,
  emptyCriteria,
  emptyRow,
  hoursProblem,
  MAX_METRICS,
  OPERATORS,
  OWNERS,
  proofOptions,
  rowProblems,
  TEXT,
  type CriteriaForm as Form,
} from './hypercareForms';
import { HypercarePress, type Send } from './HypercarePress';
import type { Stability } from './hypercareModel';

export function CriteriaForm({ readback, send, command, onStart, onDrafted }: { readback: Stability; send: Send; command: CommandDescriptor; onStart: () => void; onDrafted: () => void }) {
  const [form, setForm] = useState<Form>(emptyCriteria);
  const held = criteriaHeld(readback, form);
  const problems = rowProblems(form);
  const policyProofs = proofOptions(readback, 'policy_decision');
  const hours = hoursProblem(form.hours);

  const press = async () => {
    if (held !== null) return;
    onStart();
    if ((await send.run(command, criteriaInputs(form))) !== 'sent') return;
    setForm(emptyCriteria());
    onDrafted();
  };
  const setRow = (i: number, patch: Partial<Form['metrics'][number]>) => setForm((f) => ({ ...f, metrics: f.metrics.map((m, j) => (j === i ? { ...m, ...patch } : m)) }));

  return (
    <section className="wr-block" aria-label="Set the criteria">
      <h3 className="wr-head">Set the criteria</h3>
      <TextField label="Window length (hours)" inputMode="decimal" value={form.hours} error={hours ?? undefined} onChange={(ev) => setForm({ ...form, hours: ev.target.value })} />
      <p className="wr-line">Counted in hours from the release</p>
      <fieldset className="psl-field cmp-fieldset">
        <legend className="psl-label">Who confirms stability</legend>
        {OWNERS.map((o) => (
          <Checkbox key={o} label={o} checked={form.owners.includes(o)} onChange={() => setForm({ ...form, owners: form.owners.includes(o) ? form.owners.filter((x) => x !== o) : [...form.owners, o] })} />
        ))}
      </fieldset>
      {form.metrics.map((m, i) => (
        <fieldset key={i} className="psl-field cmp-fieldset">
          <legend className="psl-label">Metric {i + 1}</legend>
          <TextField label={`Key (metric ${i + 1})`} value={m.key} error={problems[i]?.key} onChange={(ev) => setRow(i, { key: ev.target.value })} />
          <TextField label={`Unit (metric ${i + 1})`} maxLength={40} value={m.unit} error={problems[i]?.unit} onChange={(ev) => setRow(i, { unit: ev.target.value })} />
          <Select label={`Owner (metric ${i + 1})`} placeholder="Choose an owner" options={OWNERS.map((o) => ({ value: o, label: o }))} value={m.owner || undefined} onChange={(owner) => setRow(i, { owner })} error={problems[i]?.owner} />
          <Select label={`Rule (metric ${i + 1})`} placeholder="Choose a rule" options={OPERATORS.map((o) => ({ value: o.value, label: o.label }))} value={m.operator || undefined} onChange={(operator) => setRow(i, { operator })} />
          <TextField label={`Threshold (metric ${i + 1})`} inputMode="decimal" value={m.threshold} error={problems[i]?.threshold} onChange={(ev) => setRow(i, { threshold: ev.target.value })} />
          {form.metrics.length > 1 && (
            <div className="wr-buttons">
              <Button kind="secondary" size="sm" disabled={send.busy} onClick={() => setForm({ ...form, metrics: form.metrics.filter((_, j) => j !== i) })}>
                Remove metric {i + 1}
              </Button>
            </div>
          )}
        </fieldset>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" size="sm" disabled={send.busy || form.metrics.length >= MAX_METRICS} onClick={() => setForm({ ...form, metrics: [...form.metrics, emptyRow()] })}>
          Add a metric
        </Button>
      </div>
      <p className="wr-line">Financial controls stay independent</p>
      {policyProofs.length === 0 ? <p className="wr-line">{TEXT.noPolicyProof}</p> : <Select label="Policy decision" placeholder="Choose a policy decision" options={policyProofs} value={form.proof || undefined} onChange={(proof) => setForm({ ...form, proof })} />}
      <TextField label="Effective from" type="datetime-local" value={form.effectiveFrom} onChange={(ev) => setForm({ ...form, effectiveFrom: ev.target.value })} />
      <div className="wr-buttons">
        <HypercarePress send={send} command={command} label="Save the draft" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}
