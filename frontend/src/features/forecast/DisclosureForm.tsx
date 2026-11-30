'use client';

// F-103B: what the group may see of the forecast: rows, recipients, the independent check and the decision rule only from the lists the read returns;
// fields and details from the contract's closed list (which holds no staff name and no individual pay); reviewer and publisher roles chosen by the person
// with nothing preselected, and the preparer-review waiver starting off. One press drafts it and sends it for group review; it sends nothing to the group.
// A payroll row exists here only if the read lists its key, and then only as that key's text.
import { useState } from 'react';

import { Checkbox, Select, TextField } from '@/components';
import type { LiveForecast } from '@/api/types';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import {
  DISCLOSURE_FIELDS,
  DISCLOSURE_METADATA,
  ROLES,
  TEXT,
  choiceLabel,
  disclosureHeld,
  disclosureInputs,
  disclosureRows,
  startingDisclosure,
  type DisclosureState,
} from './forecastCommands';
import { words } from './labels';
import { Press, type Send } from './Press';

const toggle = <T,>(list: T[], value: T): T[] => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

function Group<T extends string | number>({ legend, options, chosen, onChange, disabled }: { legend: string; options: { value: T; label: string }[]; chosen: T[]; onChange: (next: T[]) => void; disabled: boolean }) {
  if (options.length === 0) return null;
  return (
    <fieldset className="psl-field cmp-fieldset">
      <legend className="psl-label">{legend}</legend>
      {options.map((o) => (
        <Checkbox key={String(o.value)} label={o.label} checked={chosen.includes(o.value)} disabled={disabled} onChange={() => onChange(toggle(chosen, o.value))} />
      ))}
    </fieldset>
  );
}

export function DisclosureForm({ forecast, send, command }: { forecast: LiveForecast; send: Send; command: CommandDescriptor }) {
  const d = forecast.disclosure!;
  const [form, setForm] = useState<DisclosureState>(() => startingDisclosure(d));
  const held = disclosureHeld(form);
  const set = (patch: Partial<DisclosureState>) => setForm({ ...form, ...patch });
  const press = async () => {
    if (held !== null) return;
    await send.run(command, disclosureInputs(form));
  };
  const rows = disclosureRows(d);
  return (
    <section className="wr-block" aria-label="Group rows">
      <h3 className="wr-head">Group rows</h3>
      <p className="wr-line">{TEXT.groupNotSent}</p>
      <Group legend="Rows to share" options={rows.map((r) => ({ value: r, label: r }))} chosen={form.rows} onChange={(rows) => set({ rows })} disabled={send.busy} />
      <Group legend="Fields to share" options={DISCLOSURE_FIELDS.map((f) => ({ value: f as string, label: words(f) }))} chosen={form.fields} onChange={(fields) => set({ fields })} disabled={send.busy} />
      <Group legend="Details to share" options={DISCLOSURE_METADATA.map((m) => ({ value: m as string, label: words(m) }))} chosen={form.metadata} onChange={(metadata) => set({ metadata })} disabled={send.busy} />
      <Group legend="Recipients" options={d.recipient_ids.map((id) => ({ value: id, label: `Recipient ${id}` }))} chosen={form.recipients} onChange={(recipients) => set({ recipients })} disabled={send.busy} />
      <Select label="Independent check" placeholder="Choose the independent check" options={d.oracle_choices.map((c) => ({ value: String(c.id), label: choiceLabel(c) }))} value={form.oracle} onChange={(oracle) => set({ oracle })} />
      <Select label="Decision rule" placeholder="Choose the decision rule" options={d.decision_choices.map((c) => ({ value: String(c.id), label: choiceLabel(c) }))} value={form.decision} onChange={(decision) => set({ decision })} />
      <Group legend="Reviewer roles" options={ROLES.map((r) => ({ value: r as string, label: r }))} chosen={form.reviewerRoles} onChange={(reviewerRoles) => set({ reviewerRoles })} disabled={send.busy} />
      <Group legend="Publisher roles" options={ROLES.map((r) => ({ value: r as string, label: r }))} chosen={form.publisherRoles} onChange={(publisherRoles) => set({ publisherRoles })} disabled={send.busy} />
      <Checkbox label="The person who prepared it may also review it" checked={form.allowPreparerReview} disabled={send.busy} onChange={() => set({ allowPreparerReview: !form.allowPreparerReview })} />
      <TextField label="Takes effect from" type="datetime-local" value={form.effectiveFrom} onChange={(ev) => set({ effectiveFrom: ev.target.value })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Send for group review" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}
