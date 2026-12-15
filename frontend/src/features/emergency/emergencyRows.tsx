'use client';
/* eslint-disable no-restricted-syntax -- the L12 boards draw compact one-line fields inside a row (labelled by aria-label); the shared fields always draw their own label above */

// 10 Dec 2026 (L12 boards): the three row fields the shared station rows (features/stations/rows) do not have: a text box that takes several
// lines (what was done, a reason), a date and time, and a plain choice among records. They use the same box as RowInput (.st-input).
import type { ReactNode } from 'react';

import { DateField } from '@/components';

import './emergency.css';

/** A labelled field in the receipt (the board's right panel): the words above, the field under them. */
export function ReceiptField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="em-field">
      <span className="sl-label">{label}</span>
      {children}
    </div>
  );
}

/** Several lines of text in a row; edit by clicking into it. */
export function RowArea({ label, value, onChange, readOnly = false, maxLength = 4000 }: { label: string; value: string; onChange: (v: string) => void; readOnly?: boolean; maxLength?: number }) {
  return <textarea className="psl-input st-input em-area" aria-label={label} rows={3} maxLength={maxLength} value={value} readOnly={readOnly} onChange={(e) => onChange(e.target.value)} />;
}

/** A date and time as one box. `value` is "YYYY-MM-DDTHH:mm" in the reader's time, or empty. */
export function RowDateTime({ label, value, onChange, max }: { label: string; value: string; onChange: (v: string) => void; max?: string }) {
  return <DateField time hideLabel label={label} value={value} onChange={onChange} unavailable={max ? (iso) => (iso > max.slice(0, 10) ? 'That day has not happened yet.' : undefined) : undefined} fieldClassName="st-date em-when" />;
}

/** One record out of those the read lists. */
export function RowSelect({ label, value, onChange, options, placeholder }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; placeholder: string }) {
  return (
    <select className="psl-input st-input" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{placeholder}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
