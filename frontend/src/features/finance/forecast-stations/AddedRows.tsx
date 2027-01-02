'use client';

// The rows Finance adds on station 1 (money in or out the records do not show): what it is, the amount or "not known yet", the date it is
// expected and why. The whole list is saved with the inputs; a row removed here is removed from the next version of the forecast.
import type React from 'react';

import { Button, Checkbox } from '@/components';
import { ChoiceGroup, MoneyBox, RowDate, RowInput } from '@/features/stations/rows';

import { UNKNOWN } from '../line-stations/common';
import { decimalsError, units, type AddedRow } from './model';

/** A field with its name above it; the field keeps its own label for screen readers. */
const Part = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div className="fls-added__part">
    <span className="fls-aside" aria-hidden="true">{title}</span>
    {children}
  </div>
);

const monthName = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export const additionLimit = (baseCount: number) => Math.min(50, 100 - baseCount);
const ROW_LIMIT = 'A forecast holds up to 50 added rows and 100 rows in total.';

/** Why the rows cannot be saved yet, in plain words; null when they can. */
export function addedHeld(rows: AddedRow[], months: string[], limit: number): string | null {
  if (rows.length > limit) return ROW_LIMIT;
  for (const [n, row] of rows.entries()) {
    const name = row.what?.trim();
    if (!name) return `Say what added row ${n + 1} is.`;
    if (!row.unknown && units(row.amount) === null) return `Write an amount for ${name}, or tick Not known yet.`;
    if (!row.expected_on) return `Choose an expected date for ${name}.`;
    if (!months.includes(row.expected_on.slice(0, 7))) return `Choose a date for ${name} from ${monthName(months[0])} to ${monthName(months[months.length - 1])}.`;
    if (!row.why.trim()) return `Give a reason for ${name}.`;
  }
  return null;
}

/** The rows as the save sends them. */
export const addedPayload = (rows: AddedRow[]) =>
  rows.map((row) => ({ ...(row.key ? { key: row.key } : {}), ...(row.book_key ? { book_key: row.book_key } : {}), direction: row.direction, what: row.what?.trim() ?? '', amount: row.unknown ? null : row.amount, expected_on: row.expected_on, why: row.why.trim() }));

export function AddedRows({ rows, months, currency, limit, readOnly, onChange, places = null, notes = {} }: { places?: number | null; /** What someone else changed under a row's typed words, by row id. */ notes?: Record<string, string>; currency: string; limit: number; rows: AddedRow[]; months: string[]; readOnly: boolean; onChange: (rows: AddedRow[]) => void }) {
  const put = (id: string, patch: Partial<AddedRow>) => onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  const add = () => {
    if (rows.length >= limit) return;
    let n = rows.length + 1;
    while (rows.some((r) => r.id === `new-${n}`)) n += 1;
    onChange([...rows, { id: `new-${n}`, key: null, direction: 'out', what: '', amount: '', unknown: false, expected_on: '', why: '' }]);
  };
  return (
    <>
      {rows.map((row, n) => {
        const name = row.what?.trim() || `added row ${n + 1}`;
        return (
          <div key={row.id} className="fls-added" role="group" aria-label={name}>
            <Part title="What it is">
              <RowInput label={`${name}, what it is`} value={row.what ?? ''} maxLength={160} onChange={(v) => put(row.id, { what: v })} readOnly={readOnly} />
            </Part>
            <Part title="Money">
              <ChoiceGroup label={`${name}, money in or out`} choices={[{ value: 'in', label: 'Money in' }, { value: 'out', label: 'Money out' }]} value={row.direction} onChange={(v) => put(row.id, { direction: v as AddedRow['direction'] })} readOnly={readOnly} />
            </Part>
            <Part title="Amount">
              <MoneyBox maxDecimals={places === null || places === undefined ? 8 : 30} error={row.unknown ? undefined : decimalsError(row.amount, places)} currency={currency} label={`${name}, amount`} value={row.unknown ? '' : row.amount} onChange={(v) => put(row.id, { amount: v, unknown: false })} readOnly={readOnly || row.unknown} placeholder={UNKNOWN} />
              <Checkbox label="Not known yet" checked={row.unknown} onChange={(e) => put(row.id, { unknown: e.target.checked })} disabled={readOnly} />
            </Part>
            <Part title="Expected on">
              <RowDate label={`${name}, expected date`} value={row.expected_on} onChange={(v) => put(row.id, { expected_on: v })} readOnly={readOnly} unavailable={(iso) => (months.includes(iso.slice(0, 7)) ? undefined : 'Outside this forecast.')} />
            </Part>
            <Part title="Why">
              <RowInput label={`${name}, why`} value={row.why} maxLength={500} onChange={(v) => put(row.id, { why: v })} readOnly={readOnly} />
            </Part>
            {notes[row.id] && <span className="st-note fls-added__note">{notes[row.id]}</span>}
            {!readOnly && (
              <Button kind="text" aria-label={`Remove ${name}`} onClick={() => onChange(rows.filter((r) => r.id !== row.id))}>
                Remove this row
              </Button>
            )}
          </div>
        );
      })}
      {!readOnly && (
        <div className="fls-add">
          <Button kind="secondary" onClick={add} disabled={rows.length >= limit} reason={rows.length >= limit ? ROW_LIMIT : undefined}>
            Add a money in or money out row
          </Button>
        </div>
      )}
    </>
  );
}
