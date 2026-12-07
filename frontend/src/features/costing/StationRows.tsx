'use client';
/* eslint-disable no-restricted-syntax -- the boards draw compact stepper and one-line row controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 7 Dec 2026 (CON-SP-F): the editable rows the station pages are made of: a small stepper, a group of titled rows with a quiet "Add a line"
// row at its end (the same empty row the header "+" opens), and a group of one-line rows. Rows are 56px with an 8px gap and a soft divider.
import { useState } from 'react';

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

function ChangedTag({ changed }: { changed: Changed }) {
  if (!changed) return null;
  return (
    <span className="sl-was">
      <span className="sl-tag">{changed === 'new' ? 'New' : 'Changed'}</span> {changed !== 'new' && `was “${changed.was}”`}
    </span>
  );
}

type GroupProps = { phone?: boolean; title: string; one: string; readOnly: boolean; autoFocusRow: number | null; onAdd: () => void; source: string; why: string };

function Head({ title, count }: { title: string; count: number }) {
  return (
    <h4 className="sl-group__head">
      <span>{title}</span>
      <span>{count === 1 ? '1 row' : `${count} rows`}</span>
    </h4>
  );
}

function RowTail({ source, open, onWhy, onRemove, one, n, readOnly }: { source: string; open: boolean; onWhy: () => void; onRemove: () => void; one: string; n: number; readOnly: boolean }) {
  return (
    <>
      <span className="sl-row__gap" />
      {source && <span className="sl-source__chip">{source}</span>}
      <Button kind="text" aria-expanded={open} onClick={onWhy}>
        Why?
      </Button>
      {!readOnly && (
        <Button kind="text" aria-label={`Remove ${one} ${n + 1}`} onClick={onRemove}>
          <Icon name="close" />
        </Button>
      )}
    </>
  );
}

/** One group of titled rows (a title and a description each): the title is the row; Why? opens Tola's reason and the description under it. */
export function TitledGroup({ title, one, rows, onChange, changedOf, onUndo, onAdd, readOnly, autoFocusRow, source, why, phone = false }: GroupProps & { rows: Titled[]; onChange: (rows: Titled[]) => void; changedOf?: (n: number) => Changed; onUndo?: (n: number) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const set = (n: number, change: Partial<Titled>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <div className="sl-group">
      <Head title={title} count={rows.length} />
      <ul className="sl-rows" aria-label={title}>
        {rows.map((row, n) => {
          const changed = changedOf?.(n) ?? null;
          // a phone shows a row as one line; the tapped row and a changed row open to the edit
          const edit = !phone || changed !== null || editing === n || autoFocusRow === n;
          const whyBlock = open === n && (
            <div className="sl-why">
              <p>
                <strong>Tola · why this row?</strong> {why}
              </p>
              {changed && changed !== 'new' && onUndo && !readOnly && (
                <p className="sl-why__effect">
                  You changed it from “{changed.was}”.{' '}
                  <Button kind="link" onClick={() => onUndo(n)}>
                    Undo
                  </Button>
                </p>
              )}
              <TextArea label={`${n + 1}. Description`} limit={400} value={row.description} onChange={(e) => set(n, { description: e.target.value })} />
              {phone && !readOnly && (
                <p>
                  <Button kind="link" aria-label={`Remove ${one} ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
                    Remove this row
                  </Button>
                </p>
              )}
            </div>
          );
          if (phone && !edit) {
            return (
              <li key={n} className="sl-row sl-row--stack">
                <div className="sl-line">
                  <button type="button" className="sl-line__text" onClick={() => setEditing(n)}>
                    {row.title || 'Empty row'}
                  </button>
                  {source && <span className="sl-source__chip">{source.split(' · ')[0]}</span>}
                  <Button kind="text" aria-expanded={open === n} onClick={() => setOpen(open === n ? null : n)}>
                    Why?
                  </Button>
                </div>
                {whyBlock}
              </li>
            );
          }
          return (
            <li key={n} className={`${changed ? 'sl-row sl-row--changed' : 'sl-row'}${phone ? ' sl-row--stack' : ''}`}>
              <span className="sl-row__main">
                {phone && <span className="sl-label">Row</span>}
                <input className="psl-input" aria-label={`${title}, row ${n + 1}`} value={row.title} maxLength={120} ref={focusWhen(autoFocusRow === n)} onChange={(e) => set(n, { title: e.target.value })} />
              </span>
              {phone ? (
                <div className="sl-open__foot">
                  <ChangedTag changed={changed} />
                  <span className="sl-row__gap" />
                  <Button kind="text" aria-expanded={open === n} onClick={() => setOpen(open === n ? null : n)}>
                    Why?
                  </Button>
                  {changed && changed !== 'new' && onUndo && (
                    <Button kind="text" onClick={() => onUndo(n)}>
                      Undo
                    </Button>
                  )}
                </div>
              ) : (
                <>
                  <ChangedTag changed={changed} />
                  <RowTail source={source} open={open === n} onWhy={() => setOpen(open === n ? null : n)} onRemove={() => onChange(rows.filter((_, i) => i !== n))} one={one} n={n} readOnly={readOnly} />
                </>
              )}
              {whyBlock}
            </li>
          );
        })}
        {!readOnly && <AddLineRow group={title} onAdd={onAdd} />}
      </ul>
    </div>
  );
}

/** One group of one-line rows (what is out of scope). */
export function LinesGroup({ title, one, rows, onChange, onAdd, readOnly, autoFocusRow, source, why, phone = false }: GroupProps & { rows: string[]; onChange: (rows: string[]) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const set = (n: number, v: string) => onChange(rows.map((r, i) => (i === n ? v : r)));
  return (
    <div className="sl-group">
      <Head title={title} count={rows.length} />
      <ul className="sl-rows" aria-label={title}>
        {rows.map((row, n) => (
          <li key={n} className={phone ? 'sl-row sl-row--stack' : 'sl-row'}>
            {phone && editing !== n && autoFocusRow !== n ? (
              <span className="sl-line">
                <button type="button" className="sl-line__text" onClick={() => setEditing(n)}>
                  {row || 'Empty row'}
                </button>
                {source && <span className="sl-source__chip">{source.split(' · ')[0]}</span>}
                <Button kind="text" aria-expanded={open === n} onClick={() => setOpen(open === n ? null : n)}>
                  Why?
                </Button>
              </span>
            ) : (
              <>
            <span className="sl-row__main">
              <input className="psl-input" aria-label={`${title}, row ${n + 1}`} value={row} maxLength={400} ref={focusWhen(autoFocusRow === n)} onChange={(e) => set(n, e.target.value)} />
            </span>
            <RowTail source={source} open={open === n} onWhy={() => setOpen(open === n ? null : n)} onRemove={() => onChange(rows.filter((_, i) => i !== n))} one={one} n={n} readOnly={readOnly} />
              </>
            )}
            {open === n && (
              <div className="sl-why">
                <p>
                  <strong>Tola · why this row?</strong> {why}
                </p>
                {phone && !readOnly && (
                  <p>
                    <Button kind="link" aria-label={`Remove ${one} ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
                      Remove this row
                    </Button>
                  </p>
                )}
              </div>
            )}
          </li>
        ))}
        {!readOnly && <AddLineRow group={title} onAdd={onAdd} />}
      </ul>
    </div>
  );
}

/** The milestones, compact: a name and its weeks on one row. */
export function MilestoneRows({ rows, onChange }: { rows: { name: string; start_week: string; end_week: string }[]; onChange: (rows: { name: string; start_week: string; end_week: string }[]) => void }) {
  const set = (n: number, change: Partial<(typeof rows)[number]>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <div className="sl-strip">
      <div className="sl-strip__head">
        <span className="sl-label">Milestones by week</span>
      </div>
      {rows.map((m, n) => (
        <div key={n} className="sl-ms">
          <input aria-label={`Milestone ${n + 1}`} value={m.name} maxLength={160} onChange={(e) => set(n, { name: e.target.value })} />
          <input aria-label="Start week" inputMode="numeric" size={4} value={m.start_week} onChange={(e) => set(n, { start_week: e.target.value })} />
          <input aria-label="End week" inputMode="numeric" size={4} value={m.end_week} onChange={(e) => set(n, { end_week: e.target.value })} />
          <Button kind="text" aria-label={`Remove milestone ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
            <Icon name="close" />
          </Button>
        </div>
      ))}
      <div className="sl-ms">
        <Button kind="text" icon="plus" onClick={() => onChange([...rows, { name: '', start_week: '', end_week: '' }])}>
          Add milestone
        </Button>
      </div>
    </div>
  );
}
