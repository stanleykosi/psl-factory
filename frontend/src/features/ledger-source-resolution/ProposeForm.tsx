'use client';

// F-104B: "Resolve this duplicate". Nothing is ticked, kept, chosen or typed when it opens; the button stays off, with its reason
// beside it, until every part is set. The reference is picked from the ticked captures' own references, never typed.
import { useState } from 'react';

import { Button, Checkbox, RadioGroup, Select, Tag, TextArea } from '@/components';

import { EVIDENCE_LIMIT, MODES, MODE_WORDS, REASON_LIMIT, TEXT, type Mode } from './labels';
import { emptyPropose, proposeHeld, referenceChoices, tickedClaims, type ProposeForm, type Resolutions } from './resolutionModel';

export function ProposeFormView({ data, thisId, otherId, idle, busy, lock, onPropose }: { data: Resolutions; thisId: number | null; otherId: number | null; idle: boolean; busy: boolean; lock: string | null; onPropose: (form: ProposeForm) => void }) {
  const [form, setForm] = useState<ProposeForm>(emptyPropose);
  const ticked = tickedClaims(data, form);
  const choices = referenceChoices(ticked);
  const held = proposeHeld(data, form);
  const reason = lock ?? held;
  const toggle = (id: number) => {
    const next = form.ticked.includes(id) ? form.ticked.filter((t) => t !== id) : [...form.ticked, id];
    setForm({ ...form, ticked: next, keep: form.keep !== null && next.includes(form.keep) ? form.keep : null });
  };
  return (
    <form
      className="wr-block"
      aria-label="Resolve this duplicate"
      onSubmit={(ev) => {
        ev.preventDefault();
        if (reason === null && idle) onPropose(form);
      }}
    >
      <h3 className="wr-head">Resolve this duplicate</h3>
      <fieldset className="wr-fieldset">
        <legend>Which captures are involved</legend>
        {data.claims.map((c) => (
          <div key={c.id} className="wr-line">
            <Checkbox
              label={
                <>
                  {c.source_reference}
                  {c.target_reference !== null && ` · target ${c.target_reference}`}
                  {c.id === thisId && <> <Tag tone="neutral">{TEXT.thisCapture}</Tag></>}
                  {c.id === otherId && <> <Tag tone="neutral">{TEXT.otherCapture}</Tag></>}
                </>
              }
              checked={form.ticked.includes(c.id)}
              onChange={() => toggle(c.id)}
            />
          </div>
        ))}
      </fieldset>
      {ticked.length > 0 && (
        <RadioGroup legend="Keep" options={ticked.map((c) => ({ value: String(c.id), label: c.target_reference === null ? c.source_reference : `${c.source_reference} · target ${c.target_reference}` }))} value={form.keep === null ? undefined : String(form.keep)} onChange={(v) => setForm({ ...form, keep: Number(v) })} />
      )}
      <RadioGroup legend="What kind" options={MODES.map((m) => ({ value: m, label: MODE_WORDS[m] }))} value={form.mode || undefined} onChange={(v) => setForm({ ...form, mode: v as Mode })} />
      <Select label="Reference" placeholder="Choose…" options={choices.map((v) => ({ value: v, label: v }))} value={choices.includes(form.reference) ? form.reference : undefined} onChange={(v) => setForm({ ...form, reference: v })} />
      <TextArea label="What you checked" limit={EVIDENCE_LIMIT} value={form.checked} onChange={(ev) => setForm({ ...form, checked: ev.target.value })} />
      <TextArea label="Reason" limit={REASON_LIMIT} value={form.reason} onChange={(ev) => setForm({ ...form, reason: ev.target.value })} />
      <div className="wr-buttons">
        <Button type="submit" disabled={!idle || reason !== null} busy={busy} busyLabel="Working…" reason={reason}>
          Propose resolution
        </Button>
      </div>
      <p className="wr-line">{TEXT.proposeNote}</p>
    </form>
  );
}
