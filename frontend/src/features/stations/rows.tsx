'use client';
/* eslint-disable no-restricted-syntax -- the boards draw compact one-line row controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 10 Dec 2026: the row pieces every station page is made of, lifted out of the Costing line (costing/StationRows re-exports the ones it
// uses, unchanged) so the PM lines' stations (Log a received bid, Engagement) draw the same rows: a small stepper, a ₦ box, the quiet
// "Add a line" row, the floating "Changed · was …" tag, and the board's field rows (label, field, Why?, then × last).
import { useState, type ReactNode } from 'react';

import { Button, DateField, Icon } from '@/components';

import { useMoneyInput } from '../costing/moneyInput';

/** A ₦ amount box: the naira sign beside a fixed-width, right-aligned input that groups thousands as you type (the value stays plain). */
export function MoneyBox({ label, value, onChange, readOnly = false, describedBy, placeholder }: { label: string; value: string; onChange: (plain: string) => void; readOnly?: boolean; describedBy?: string; placeholder?: string }) {
  const money = useMoneyInput(value, onChange);
  return (
    <span className="sl-money">
      <span className="sl-money__sign" aria-hidden="true">
        ₦
      </span>
      <input {...money} aria-label={label} aria-describedby={describedBy} readOnly={readOnly} placeholder={placeholder} />
    </span>
  );
}

/** − [value] +: the buttons step by `step`, the field still takes typing. Empty or not a number steps from `from`. */
export function Stepper({ label, value, onChange, step = 1, from = 1, min = 0, decimal = false }: { label: string; value: string; onChange: (v: string) => void; step?: number; from?: number; min?: number; decimal?: boolean }) {
  const bump = (by: number) => {
    const n = Number(value);
    const now = value.trim() !== '' && Number.isFinite(n) ? n : from;
    onChange(String(Math.max(min, Math.round((now + by) * 1000) / 1000)));
  };
  return (
    <span className="sl-step" role="group" aria-label={label}>
      <button type="button" aria-label={`Fewer ${label.toLowerCase()}`} onClick={() => bump(-step)}>
        −
      </button>
      <input aria-label={label} inputMode={decimal ? 'decimal' : 'numeric'} value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="button" aria-label={`More ${label.toLowerCase()}`} onClick={() => bump(step)}>
        +
      </button>
    </span>
  );
}

/** A ref callback that puts the cursor in a newly added row once. */
export const focusWhen = (on: boolean) => (el: HTMLInputElement | null) => {
  if (on && el && !el.dataset.focused) {
    el.dataset.focused = '1';
    el.focus();
  }
};

export type Changed = { was: string } | 'new' | null;

/** The "Add a line" row at the end of a group. */
export function AddLineRow({ group, onAdd }: { group: string; onAdd: () => void }) {
  return (
    <li className="sl-row sl-row--add">
      <Button kind="text" icon="plus" aria-label={`Add a line to ${group}`} onClick={onAdd}>
        Add a line
      </Button>
    </li>
  );
}

export function ChangedTag({ changed }: { changed: Changed }) {
  if (!changed) return null;
  return (
    <span className="sl-was">
      <span className="sl-tag">{changed === 'new' ? 'New' : 'Changed'}</span> {changed !== 'new' && `was “${changed.was}”`}
    </span>
  );
}

// --- the board's field rows (PM lines) ---------------------------------------------------------------------------------------

/** A grey band between groups of rows: a title at the left and a count or note at the right. */
export function ColHead({ title, note }: { title: string; note?: string }) {
  return (
    <div className="st-head">
      <span>{title}</span>
      {note && <span>{note}</span>}
    </div>
  );
}

/** "Why this row?": Tola's reason, and the words it comes from when the server holds them. */
export function WhyBlock({ children, quote, agent = 'Tola', heading = 'why this?' }: { children: ReactNode; quote?: string | null; /** The agent whose reason it is (the Finance lines' boards say Chidi). */ agent?: string; /** The words after the agent's name ("why I can't date it."). */ heading?: string }) {
  return (
    <div className="st-why">
      <p>
        <strong>
          {agent} · {heading}
        </strong>{' '}
        {children}
      </p>
      {quote && <p className="st-why__quote">“{quote}”</p>}
    </div>
  );
}

type FieldProps = {
  /** The row's name; also the Why? button's accessible name. */
  label: string;
  /** The row has no label column (a requirement, a contact choice): the field takes its place. */
  bare?: boolean;
  /** Tola's reason; the row has no Why? without it. */
  why?: ReactNode;
  quote?: string | null;
  changed?: Changed;
  /** A quiet note beside the field ("Not in the bid", "PSL to confirm"). */
  note?: ReactNode;
  /** The field: an input, a choice group, or plain words. */
  children: ReactNode;
  onRemove?: () => void;
  removed?: boolean;
  onPutBack?: () => void;
  removeLabel?: string;
  /** The Finance boards' Why? names Chidi and says what it explains ("why this amount."). */
  agent?: string;
  whyHeading?: string;
};

/** One row of the board: label | field | Why? | × (last). A changed field carries one small tag on its top-right edge that never moves the layout. */
export function FieldRow({ label, bare = false, why, quote, changed = null, note, children, onRemove, removed = false, onPutBack, removeLabel, agent, whyHeading }: FieldProps) {
  const [open, setOpen] = useState(false);
  const last = removed || onRemove;
  return (
    <>
      <div className={`st-row${bare ? ' st-row--bare' : ''}${last ? ' st-row--last' : ''}${changed ? ' st-row--changed' : ''}${removed ? ' st-row--removed' : ''}`}>
        {!bare && <strong className="st-row__label">{label}</strong>}
        <span className="st-row__field">
          {children}
          {changed && changed !== 'new' && <span className="st-was">Changed · was {changed.was}</span>}
          {changed === 'new' && <span className="st-was">New</span>}
          {note && <span className="st-note">{note}</span>}
        </span>
        {why ? (
          <Button kind="text" aria-expanded={open} aria-label={`Why? ${label}`} onClick={() => setOpen(!open)}>
            Why?
          </Button>
        ) : (
          <span />
        )}
        {removed ? (
          <Button kind="text" onClick={onPutBack}>
            Put back
          </Button>
        ) : (
          onRemove && (
            <Button kind="text" aria-label={removeLabel ?? `Remove ${label}`} onClick={onRemove}>
              <Icon name="close" />
            </Button>
          )
        )}
      </div>
      {open && why && (
        <div className="st-whyrow">
          <WhyBlock quote={quote} agent={agent} heading={whyHeading}>
            {why}
          </WhyBlock>
        </div>
      )}
    </>
  );
}

/** The one-line text input of a row: edit by clicking into it, keep by leaving it. */
export function RowInput({ label, value, onChange, readOnly = false, inputMode, maxLength = 160, type }: { label: string; value: string; onChange: (v: string) => void; readOnly?: boolean; inputMode?: 'numeric' | 'decimal' | 'text'; maxLength?: number; type?: 'email' }) {
  return <input className="psl-input st-input" aria-label={label} type={type} inputMode={inputMode} maxLength={maxLength} value={value} readOnly={readOnly} onChange={(e) => onChange(e.target.value)} />;
}

/** The date (or, with `time`, date and time) of a row, from the design system's calendar; the label is read, not drawn. */
export function RowDate({ label, value, onChange, readOnly = false, time = false }: { label: string; value: string; onChange: (v: string) => void; readOnly?: boolean; time?: boolean }) {
  return <DateField hideLabel label={label} value={value} onChange={onChange} time={time} disabled={readOnly} fieldClassName="st-date" />;
}

/** A value the page shows but this step cannot change: plain words in the field's place. */
export function RowText({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="st-text" role="group" aria-label={label}>
      {children}
    </span>
  );
}

export type Choice = { value: string; label: string };

/** A group of one-of-many choices, each only as wide as its words. */
export function ChoiceGroup({ label, choices, value, onChange, readOnly = false }: { label: string; choices: Choice[]; value: string | null; onChange: (value: string) => void; readOnly?: boolean }) {
  return (
    <span className="st-choices" role="radiogroup" aria-label={label}>
      {choices.map((c) => (
        <button key={c.value} type="button" role="radio" aria-checked={value === c.value} disabled={readOnly && value !== c.value} className="st-choice" onClick={() => !readOnly && onChange(c.value)}>
          {c.label}
        </button>
      ))}
    </span>
  );
}
