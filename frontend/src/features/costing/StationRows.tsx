'use client';
/* eslint-disable no-restricted-syntax -- the boards draw compact stepper and one-line row controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 7 Dec 2026 (CON-SP-F): the editable rows the station pages are made of: a small stepper, a group of titled rows with a quiet "Add a line"
// row at its end (the same empty row the header "+" opens), and a group of one-line rows. Rows are 56px with an 8px gap and a soft divider.
import { Fragment, useState, type ReactNode } from 'react';

import { Button, Icon, TextArea } from '@/components';

import { useMoneyInput } from './moneyInput';
import type { MilestoneRow, Titled } from './sow';

/** A ₦ amount box: the naira sign beside a fixed-width, right-aligned input that groups thousands as you type (the value stays plain). */
export function MoneyBox({ label, value, onChange, readOnly = false, describedBy }: { label: string; value: string; onChange: (plain: string) => void; readOnly?: boolean; describedBy?: string }) {
  const money = useMoneyInput(value, onChange);
  return (
    <span className="sl-money">
      <span className="sl-money__sign" aria-hidden="true">
        ₦
      </span>
      <input {...money} aria-label={label} aria-describedby={describedBy} readOnly={readOnly} />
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
            <Fragment key={n}>
            <li className={`${changed ? 'sl-row sl-row--changed' : 'sl-row'}${phone ? ' sl-row--stack' : ''}`}>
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
              {phone && whyBlock}
            </li>
            {/* 7 Dec 2026: Why? opens a full-width row directly under its own row, never beside it */}
            {!phone && whyBlock && <li className="sl-whyrow">{whyBlock}</li>}
            </Fragment>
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
        {rows.map((row, n) => {
          const whyBlock = open === n && (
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
          );
          return (
          <Fragment key={n}>
          <li className={phone ? 'sl-row sl-row--stack' : 'sl-row'}>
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
            {phone && whyBlock}
          </li>
          {!phone && whyBlock && <li className="sl-whyrow">{whyBlock}</li>}
          </Fragment>
          );
        })}
        {!readOnly && <AddLineRow group={title} onAdd={onAdd} />}
      </ul>
    </div>
  );
}

/** The milestones, laid out as a table: name, then From week … to week …, one row each, and where the payment per milestone is set. */
export function MilestoneRows({ rows, onChange, readOnly = false, ask }: { rows: MilestoneRow[]; onChange: (rows: MilestoneRow[]) => void; readOnly?: boolean; /** Tola's "plan the milestones" button, shown while there are none. */ ask?: ReactNode }) {
  const set = (n: number, change: Partial<MilestoneRow>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <div className="sl-strip" role="group" aria-label="Milestones">
      <div className="sl-strip__head">
        <span className="sl-label">Milestones · by week</span>
        <span className="sl-label">From week · to week</span>
      </div>
      <ul className="sl-mslist">
        {rows.map((m, n) => (
          <li key={n} className="sl-ms">
            <input className="sl-ms__name" aria-label={`Milestone ${n + 1}`} value={m.name} maxLength={160} readOnly={readOnly} onChange={(e) => set(n, { name: e.target.value })} />
            <span className="sl-ms__weeks">
              <span className="sl-ms__word">Week</span>
              <input aria-label={`Milestone ${n + 1}, start week`} inputMode="numeric" value={m.start_week} readOnly={readOnly} onChange={(e) => set(n, { start_week: e.target.value })} />
              <span className="sl-ms__word">to</span>
              <input aria-label={`Milestone ${n + 1}, end week`} inputMode="numeric" value={m.end_week} readOnly={readOnly} onChange={(e) => set(n, { end_week: e.target.value })} />
            </span>
            {!readOnly && (
              <Button kind="text" aria-label={`Remove milestone ${n + 1}`} onClick={() => onChange(rows.filter((_, i) => i !== n))}>
                <Icon name="close" />
              </Button>
            )}
          </li>
        ))}
      </ul>
      <div className="sl-strip__foot">
        {!readOnly && (
          <Button kind="text" icon="plus" onClick={() => onChange([...rows, { name: '', start_week: '', end_week: '' }])}>
            Add a milestone
          </Button>
        )}
        {rows.length === 0 && ask}
        <p className="sl-strip__hint">Payment per milestone is set at Price &amp; billing split.</p>
      </div>
    </div>
  );
}
