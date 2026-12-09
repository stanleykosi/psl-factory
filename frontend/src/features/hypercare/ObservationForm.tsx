'use client';

// F-115B: "Log an observation": one structured reading by Engineering or Infrastructure, with the approved metrics of the chosen owner and
// a proof chosen from the list the read serves. Nothing is preselected or defaulted (never 0); "Not known" is sent as null. Success is
// told from a re-read of the stability read, never from the 201. The stability request has no note field, so none is drawn.
import { useState } from 'react';

import { Checkbox, DateField, RadioGroup, Select, TextField } from '@/components';
import { readPanel, type CommandDescriptor } from '@/features/workspace/adapter';
import { WORK_COMMAND_TEXT } from '@/features/workspace/useWorkCommand';

import {
  emptyObservation,
  metricName,
  metricRule,
  metricsOf,
  observationAdded,
  observationHeld,
  observationInputs,
  parseNumber,
  proofOptions,
  REFERENCE_LIMIT,
  TEXT,
  type ObservationForm as Form,
} from './hypercareForms';
import { HypercarePress, type Outcome, type Send } from './HypercarePress';
import type { Stability } from './hypercareModel';

export const readStability = (workId: number) => readPanel<Stability>({ key: 'stability', url: `/api/v1/work/${workId}/stability` }).catch(() => null);

export function ObservationForm({ readback, workId, send, command, onStart, onOutcome }: { readback: Stability; workId: number; send: Send; command: CommandDescriptor; onStart: () => void; onOutcome: (o: Outcome) => void }) {
  const [form, setForm] = useState<Form>(() => ({
    ...emptyObservation(),
    owner: readback.observation_owners.length === 1 ? readback.observation_owners[0] : '',
  }));
  const held = observationHeld(readback, form);
  const metrics = metricsOf(readback, form.owner);
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const changed = notice !== null && (notice.text === WORK_COMMAND_TEXT.changed || `${notice.text} ${notice.detail ?? ''}`.includes('STALE_VERSION'));
  // the rule changed while the form was open: the metric values are cleared, everything else is kept
  const [cleared, setCleared] = useState<object | null>(null);
  if (changed && notice !== cleared) {
    setCleared(notice);
    setForm((f) => ({ ...f, readings: {} }));
  }

  const press = async () => {
    if (held !== null) return;
    onStart();
    const owner = form.owner;
    const outcome = await send.run(command, observationInputs(readback, form));
    if (outcome === 'refused' || outcome === 'skipped') return;
    const fresh = await readStability(workId);
    if (fresh && observationAdded(readback, fresh, owner)) {
      setForm(emptyObservation());
      onOutcome({ done: `Observation recorded for ${owner}.`, settled: true });
    } else if (outcome === 'sent') {
      onOutcome({ problem: 'Sent. We couldn’t confirm that the observation was recorded. Check the page before trying again.' });
    }
  };
  const setReading = (key: string, patch: Partial<{ value: string; unknown: boolean }>) =>
    setForm((f) => ({ ...f, readings: { ...f.readings, [key]: { ...(f.readings[key] ?? { value: '', unknown: false }), ...patch } } }));
  const proofs = proofOptions(readback);

  return (
    <section className="wr-block" aria-label="Log an observation">
      <h3 className="wr-head">Log an observation</h3>
      <Select label="Who" placeholder="Choose who is recording this" options={readback.observation_owners.map((o) => ({ value: o, label: o }))} value={form.owner || undefined} onChange={(owner) => setForm({ ...form, owner, readings: {} })} />
      <DateField time label="Observed at" value={form.observedAt} onChange={(observedAt) => setForm({ ...form, observedAt })} />
      <RadioGroup
        legend="Confirmed stable?"
        options={[
          { value: 'yes', label: 'Yes' },
          { value: 'no', label: 'No' },
          { value: 'unknown', label: 'Not known' },
        ]}
        value={form.confirmed || undefined}
        onChange={(v) => setForm({ ...form, confirmed: v as Form['confirmed'] })}
      />
      {metrics.map((m) => {
        const r = form.readings[m.key] ?? { value: '', unknown: false };
        return (
          <div key={m.key}>
            <TextField
              label={metricName(m)}
              hint={`Needs ${metricRule(m)}`}
              inputMode="decimal"
              value={r.value}
              disabled={r.unknown}
              error={r.value.trim() !== '' && parseNumber(r.value) === null ? 'Enter a number.' : undefined}
              onChange={(ev) => setReading(m.key, { value: ev.target.value })}
            />
            <Checkbox label={`Not known (${metricName(m)})`} checked={r.unknown} onChange={() => setReading(m.key, { unknown: !r.unknown, value: '' })} />
          </div>
        );
      })}
      <TextField label="Reference" maxLength={REFERENCE_LIMIT} hint={`Up to ${REFERENCE_LIMIT} characters`} value={form.reference} onChange={(ev) => setForm({ ...form, reference: ev.target.value })} />
      {proofs.length === 0 ? <p className="wr-line">Your observation details will be recorded as evidence.</p> : <Select label="Proof" optional placeholder="Choose a proof record" options={proofs} value={form.proof || undefined} onChange={(proof) => setForm({ ...form, proof })} />}
      <div className="wr-buttons">
        <HypercarePress send={send} command={command} label="Record observation" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}
