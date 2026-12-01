'use client';

// F-141: the controls the Finance lines share (accounts, forecast, business units, payroll). Each reads its own record lists, so they
// are drawn here from the engine's frames rather than from a served schema; the word for an empty list is one sentence for all of them.
import { useCallback, useId } from 'react';

import { Select } from '@/components';

import { pickedId } from '../engine/body';
import { RecordControl, WaitingRecord } from '../engine/controls';
import type { EngineField } from '../engine/plan';
import type { FieldValue } from '../intake';
import { RecordPicker, type OptionSource } from '../RecordPicker';
import type { Field, Line, LineOption } from '../types';
import { fetchSources } from '../useStartWork';
import type { Missing } from './index';

export const NOTHING_TO_START_FROM = 'This project has nothing to start from yet.';

/** A control the form draws by name; the engine's frames take this shape. */
export const control = (name: string, label: string, required: boolean, kind: EngineField['kind'] = 'record'): EngineField => ({
  name,
  path: name,
  label,
  kind,
  required,
  nullable: !required,
  omit: false,
  values: [],
});

export const optionOf = (value: FieldValue | undefined) => (value && typeof value === 'object' && 'value' in value ? (value as LineOption) : undefined);
export const optionsOf = (value: FieldValue | undefined) => (Array.isArray(value) ? (value as LineOption[]) : []);
export const idsOf = (value: FieldValue | undefined) => optionsOf(value).map((o) => Number.parseInt(o.value, 10));
export const textOf = (value: unknown) => (typeof value === 'string' ? value.trim() : '');
export const hasIntake = (line: Line) => Boolean((line.request_schema as { properties?: { intake?: unknown } } | null)?.properties?.intake);

/** The required controls left empty, in the order given. */
export const missingOf = (checks: [name: string, label: string, filled: boolean][]): Missing[] =>
  checks.filter(([, , filled]) => !filled).map(([name, label]) => ({ name, label }));
export const chosen = (value: FieldValue | undefined) => pickedId(value) !== null;

/** A server field name to a control: the longest listed name it equals or sits under, after `intake.`; the case names are the project's. */
export function targeter(names: Record<string, string>) {
  return (serverName: string): string | undefined => {
    if (serverName === 'case_id' || serverName === 'case_revision') return 'project';
    if (serverName === 'line' || serverName === 'idempotency_key') return 'general';
    if (serverName === 'reference') return 'reference';
    const bare = serverName.startsWith('intake.') ? serverName.slice('intake.'.length) : serverName;
    const hit = Object.keys(names)
      .filter((name) => bare === name || bare.startsWith(`${name}.`) || bare.startsWith(`${name}[`))
      .sort((a, b) => b.length - a.length)[0];
    return hit === undefined ? undefined : names[hit];
  };
}

type Common = { caseId: string | null; lineKey: string; onRevision: (caseRevision: number) => void; disabled: boolean; error: string | undefined };

/** The served intake-sources page for one field, as a record list. */
function useSourceList(caseId: string | null, lineKey: string, sourceField: string, parentId: number | undefined, onRevision: (caseRevision: number) => void) {
  return useCallback<OptionSource>(
    async (q, cursor) => {
      if (!caseId) return { items: [] };
      const page = await fetchSources(caseId, lineKey, { field: sourceField, parentId, before: cursor ? Number.parseInt(cursor, 10) : undefined });
      onRevision(page.caseRevision);
      const needle = q.trim().toLowerCase();
      const items = page.items.filter((item) => item.label.toLowerCase().includes(needle)).map((item) => ({ value: String(item.id), label: item.label }) as LineOption);
      return { items, next_cursor: page.nextBefore === null ? undefined : String(page.nextBefore) };
    },
    [caseId, lineKey, onRevision, parentId, sourceField],
  );
}

/** One record from a field of `GET /projects/{case_id}/intake-sources`. */
export function SourceOne({ field, sourceField, parentId, value, onChange, caseId, lineKey, onRevision, disabled, error }: Common & { field: EngineField; sourceField: string; parentId?: number; value: LineOption | undefined; onChange: (value: LineOption | undefined) => void }) {
  const source = useSourceList(caseId, lineKey, sourceField, parentId, onRevision);
  if (!caseId) return <WaitingRecord field={field} why="Choose a project first." />;
  return <RecordControl field={field} caseId={caseId} lineKey={lineKey} parentId={undefined} value={value} onChange={onChange} onRevision={onRevision} list={{ source, emptyText: NOTHING_TO_START_FROM }} disabled={disabled} error={error} />;
}

/** One record from a list the form read itself. */
export function ListOne({ field, source, value, onChange, caseId, lineKey, onRevision, disabled, error }: Common & { field: EngineField; source: OptionSource; value: LineOption | undefined; onChange: (value: LineOption | undefined) => void }) {
  if (!caseId) return <WaitingRecord field={field} why="Choose a project first." />;
  return <RecordControl field={field} caseId={caseId} lineKey={lineKey} parentId={undefined} value={value} onChange={onChange} onRevision={onRevision} list={{ source, emptyText: NOTHING_TO_START_FROM }} disabled={disabled} error={error} />;
}

/** Several records (the picker's multiple choice) from a list. `sourceField` reads intake-sources; `source` is a list the form read itself. */
export function ListMany({ name, label, optional, sourceField, parentId, source, value, onChange, caseId, lineKey, onRevision, disabled, error }: Common & { name: string; label: string; optional: boolean; sourceField?: string; parentId?: number; source?: OptionSource; value: LineOption[]; onChange: (value: LineOption[]) => void }) {
  const labelId = `${useId()}-label`;
  const served = useSourceList(caseId, lineKey, sourceField ?? '', parentId, onRevision);
  const shape = { name, label, type: 'records', required: !optional } as Field;
  return (
    <div className="psl-field sw-field" data-field={name} id={`sw-field-${name}`} tabIndex={-1}>
      <span className="psl-label" id={labelId}>
        {optional ? `${label} (optional)` : label}
      </span>
      <RecordPicker
        lineKey={lineKey}
        field={shape}
        parent={undefined}
        value={value}
        onChange={(next) => onChange(Array.isArray(next) ? next : [])}
        disabled={disabled}
        labelId={labelId}
        describedBy={undefined}
        invalid={error !== undefined}
        source={source ?? served}
        emptyText={NOTHING_TO_START_FROM}
      />
      {error && <span className="psl-error">{error}</span>}
    </div>
  );
}

/** A choice of a few words as a select (the engine's own choice control is drawn from a served schema). */
export function Pick({ name, label, optional, options, value, onChange, disabled, error }: { name: string; label: string; optional: boolean; options: { value: string; label: string }[]; value: string | undefined; onChange: (value: string | undefined) => void; disabled: boolean; error: string | undefined }) {
  return (
    <div className="psl-field sw-field" data-field={name} id={`sw-field-${name}`} tabIndex={-1}>
      <Select label={optional ? `${label} (optional)` : label} options={options} value={value} placeholder="Choose…" disabled={disabled} error={error} onChange={(next) => onChange(next || undefined)} />
    </div>
  );
}
