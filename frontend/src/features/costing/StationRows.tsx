'use client';
/* eslint-disable no-restricted-syntax -- the boards draw compact stepper and one-line row controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 7 Dec 2026 (CON-SP-F): the editable rows the station pages are made of: a small stepper, a group of titled rows with a quiet "Add a line"
// row at its end (the same empty row the header "+" opens), and a group of one-line rows. Rows are 56px with an 8px gap and a soft divider.
import { useState, type ReactNode } from 'react';

import { Button, Icon, TextArea } from '@/components';

import type { Titled } from './sow';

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
const focusWhen = (on: boolean) => (el: HTMLInputElement | null) => {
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

function ChangedTag({ changed, onUndo }: { changed: Changed; onUndo?: () => void }) {
  if (!changed) return null;
  return (
    <span className="sl-was">
      {changed === 'new' ? 'New' : `Changed · was “${changed.was}”`}
      {onUndo && changed !== 'new' && (
        <>
          {' '}
          <Button kind="link" onClick={onUndo}>
            Undo
          </Button>
        </>
      )}
    </span>
  );
}

/** One group of titled rows (a title and a description each); the description opens under "Details". */
export function TitledGroup({
  title,
  one,
  rows,
  onChange,
  changedOf,
  onUndo,
  onAdd,
  readOnly,
  autoFocusRow,
}: {
  title: string;
  one: string;
  rows: Titled[];
  onChange: (rows: Titled[]) => void;
  changedOf?: (n: number) => Changed;
  onUndo?: (n: number) => void;
  onAdd: () => void;
  readOnly: boolean;
  autoFocusRow: number | null;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const set = (n: number, change: Partial<Titled>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <div className="sl-group">
      <h4 className="sl-group__head">
        <span>{title}</span>
        <span>{rows.length === 1 ? '1 row' : `${rows.length} rows`}</span>
      </h4>
      <ul className="sl-rows" aria-label={title}>
        {rows.map((row, n) => {
          const changed = changedOf?.(n) ?? null;
          return (
            <li key={n} className={changed ? 'sl-row sl-row--changed' : 'sl-row'}>
              <span className="sl-row__main">
                <input
                  className="psl-input"
                  aria-label={`${title}, row ${n + 1}`}
                  value={row.title}
                  maxLength={120}
                  ref={focusWhen(autoFocusRow === n)}
                  onChange={(e) => set(n, { title: e.target.value })}
                />
              </span>
              <ChangedTag changed={changed} onUndo={onUndo && !readOnly ? () => onUndo(n) : undefined} />
              <Button kind="text" aria-expanded={open === n} onClick={() => setOpen(open === n ? null : n)}>
                {open === n ? 'Hide details' : 'Details'}
              </Button>
              {!readOnly && (
                <Button kind="text" aria-label={`Remove ${one} ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
                  <Icon name="close" />
                </Button>
              )}
              {open === n && (
                <div className="sl-row__more">
                  <TextArea label={`${n + 1}. Description`} limit={400} value={row.description} onChange={(e) => set(n, { description: e.target.value })} />
                </div>
              )}
            </li>
          );
        })}
        {!readOnly && <AddLineRow group={title} onAdd={onAdd} />}
      </ul>
    </div>
  );
}

/** One group of one-line rows (what is out of scope). */
export function LinesGroup({ title, one, rows, onChange, onAdd, readOnly, autoFocusRow, children }: { title: string; one: string; rows: string[]; onChange: (rows: string[]) => void; onAdd: () => void; readOnly: boolean; autoFocusRow: number | null; children?: ReactNode }) {
  const set = (n: number, v: string) => onChange(rows.map((r, i) => (i === n ? v : r)));
  return (
    <div className="sl-group">
      <h4 className="sl-group__head">
        <span>{title}</span>
        <span>{rows.length === 1 ? '1 row' : `${rows.length} rows`}</span>
      </h4>
      <ul className="sl-rows" aria-label={title}>
        {rows.map((row, n) => (
          <li key={n} className="sl-row">
            <span className="sl-row__main">
              <input className="psl-input" aria-label={`${title}, row ${n + 1}`} value={row} maxLength={400} ref={focusWhen(autoFocusRow === n)} onChange={(e) => set(n, e.target.value)} />
            </span>
            {!readOnly && (
              <Button kind="text" aria-label={`Remove ${one} ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
                <Icon name="close" />
              </Button>
            )}
          </li>
        ))}
        {!readOnly && <AddLineRow group={title} onAdd={onAdd} />}
      </ul>
      {children}
    </div>
  );
}
