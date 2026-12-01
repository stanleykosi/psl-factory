'use client';

// F-139: Prepare an RFP response. The served `intake.payload` is the RFP instruction: three optional evidence records, the three
// sources it was built from (requirements, plan, costing) and a requirements matrix of rows, each a key, a source record, the
// response text and how it is handled. Nothing is invented here: the choices are the project's own records
// (`intake-sources`, `payload.*`), and the server's 422 says what is still missing.
import { SourcePicker } from '../SourcePicker';
import { Button } from '@/components';
import { ChoiceControl, NOTHING_TO_START_FROM, TextControl } from '../engine/controls';
import type { EngineField } from '../engine/plan';
import { referenceOf, type JsonSchema } from '../engine/schema';
import type { FieldValue } from '../intake';
import type { LineOption } from '../types';
import type { LineForm, LineFormProps } from './index';
import { TextArea } from '@/components';

export const RFP_KEY = 'rfp-response/v1';

const SINGLES = [
  { name: 'response_evidence', label: 'Response document', field: 'payload.response_evidence' },
  { name: 'public_terms', label: 'Public commercial terms', field: 'payload.public_terms' },
  { name: 'lessons', label: 'Lessons learned', field: 'payload.lessons' },
  { name: 'requirements', label: 'Requirements', field: 'payload.sources.requirements' },
  { name: 'plan', label: 'Plan', field: 'payload.sources.plan' },
  { name: 'costing', label: 'Costing', field: 'payload.sources.costing' },
] as const;
const DISPOSITIONS = ['addressed', 'clarification', 'out_of_scope'];
const DISPOSITION_WORDS: Record<string, string> = { addressed: 'Addressed', clarification: 'Needs clarification', out_of_scope: 'Out of scope' };
const ROW_FIELDS = ['key', 'evidence', 'response', 'disposition'] as const;
const ROW_LABELS: Record<(typeof ROW_FIELDS)[number], string> = { key: 'Requirement key', evidence: 'Source record', response: 'Response', disposition: 'How it is handled' };
/** The schema's own row limit, read from the served `payload.matrix`; unlimited when the schema gives none. */
const MAX_ROWS_FALLBACK = 100;

const textOf = (value: unknown) => (typeof value === 'string' ? value.trim() : '');
const optionOf = (value: FieldValue | undefined) => (value && typeof value === 'object' && 'value' in value ? (value as LineOption) : undefined);
const idOf = (option: LineOption | undefined) => (option ? Number.parseInt(option.value, 10) : null);
const rowName = (i: number, field: (typeof ROW_FIELDS)[number]) => `matrix_${i}_${field}`;
const countOf = (values: LineFormProps['values']) => {
  const n = Number.parseInt(typeof values.matrix_n === 'string' ? values.matrix_n : '0', 10);
  return Number.isSafeInteger(n) && n > 0 ? n : 0;
};
const maxRows = (line: LineFormProps['line'] | undefined) =>
  (((line?.request_schema as JsonSchema | undefined)?.properties?.intake?.properties?.payload?.properties?.matrix as { maxItems?: number } | undefined)?.maxItems ?? MAX_ROWS_FALLBACK);

const disposition = (): EngineField =>
  ({ name: '', path: '', label: ROW_LABELS.disposition, kind: 'choice', required: true, nullable: false, omit: false, values: DISPOSITIONS, valueLabels: DISPOSITION_WORDS }) as EngineField;

function Fields({ values, setValue, errors, readOnly, caseId, line, onRevision }: LineFormProps) {
  const reference = referenceOf(line.request_schema);
  const rows = countOf(values);
  const limit = maxRows(line);

  const pickOf = (name: string) => {
    const option = optionOf(values[name]);
    return option ? { id: Number.parseInt(option.value, 10), label: option.label } : undefined;
  };
  const pick = (name: string) => (one: { id: number; label: string } | undefined) => setValue(name, one ? ({ value: String(one.id), label: one.label } as LineOption) : undefined);

  function removeRow(at: number) {
    // Rows below the removed one move up; the last one is cleared.
    for (let i = at; i < rows; i++) {
      for (const field of ROW_FIELDS) setValue(rowName(i, field), i + 1 < rows ? (values[rowName(i + 1, field)] as FieldValue | undefined) : undefined);
    }
    setValue('matrix_n', String(rows - 1));
  }

  return (
    <>
      {reference && <TextControl name="reference" label="Reference" required maxLength={reference.maxLength} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />}
      {SINGLES.map(({ name, label, field }) =>
        caseId ? (
          <SourcePicker key={name} caseId={caseId} lineKey={RFP_KEY} field={field} label={`${label} (optional)`} value={pickOf(name)} onChange={pick(name)} onRevision={onRevision} disabled={readOnly} error={errors[name]} emptyText={NOTHING_TO_START_FROM} />
        ) : (
          <div key={name} className="psl-field sw-field" data-field={name}>
            <span className="psl-label">{label} (optional)</span>
            <span className="psl-input sw-display" aria-disabled="true">
              —
            </span>
            <span className="psl-hint">Choose a project first.</span>
          </div>
        ),
      )}
      {Array.from({ length: rows }, (_, i) => (
        <fieldset key={i} className="psl-field sw-field" data-field={`matrix_${i}`}>
          <legend className="psl-label">Matrix row {i + 1}</legend>
          <TextControl name={rowName(i, 'key')} label={ROW_LABELS.key} required maxLength={100} value={textOf(values[rowName(i, 'key')])} onChange={(v) => setValue(rowName(i, 'key'), v)} disabled={readOnly} error={errors[rowName(i, 'key')]} />
          {caseId && <SourcePicker caseId={caseId} lineKey={RFP_KEY} field="payload.matrix.evidence_id" label={ROW_LABELS.evidence} value={pickOf(rowName(i, 'evidence'))} onChange={pick(rowName(i, 'evidence'))} onRevision={onRevision} disabled={readOnly} error={errors[rowName(i, 'evidence')]} emptyText={NOTHING_TO_START_FROM} />}
          <TextArea label={ROW_LABELS.response} limit={4000} value={textOf(values[rowName(i, 'response')])} onChange={(event) => setValue(rowName(i, 'response'), event.target.value)} readOnly={readOnly} error={errors[rowName(i, 'response')]} />
          <ChoiceControl field={{ ...disposition(), name: rowName(i, 'disposition') }} value={typeof values[rowName(i, 'disposition')] === 'string' ? (values[rowName(i, 'disposition')] as string) : undefined} onChange={(v) => setValue(rowName(i, 'disposition'), v)} disabled={readOnly} error={errors[rowName(i, 'disposition')]} />
          <Button kind="text" size="sm" disabled={readOnly} onClick={() => removeRow(i)}>
            Remove row {i + 1}
          </Button>
        </fieldset>
      ))}
      {errors.matrix && <span className="psl-error">{errors.matrix}</span>}
      <div className="psl-field sw-field">
        <Button kind="secondary" disabled={readOnly || rows >= limit} onClick={() => setValue('matrix_n', String(rows + 1))}>
          Add a matrix row
        </Button>
        {rows >= limit && <span className="psl-hint">A response holds at most {limit} rows.</span>}
      </div>
    </>
  );
}

/** A 422 name (`intake.payload.matrix.2.key`, `payload.sources.plan`) to the control it belongs to. */
function target(serverName: string): string | undefined {
  if (serverName === 'case_id' || serverName === 'case_revision') return 'project';
  if (serverName === 'line' || serverName === 'idempotency_key') return 'general';
  if (serverName === 'reference') return 'reference';
  const bare = serverName.replace(/^intake\./, '').replace(/^payload\.?/, '');
  const single = SINGLES.find((s) => bare === s.field.replace('payload.', '') || bare === `sources.${s.name}`);
  if (single) return single.name;
  if (bare === 'sources') return 'requirements';
  const row = /^matrix\.(\d+)(?:\.(\w+))?$/.exec(bare);
  if (row) {
    const field = row[2] === 'evidence_id' ? 'evidence' : (row[2] as (typeof ROW_FIELDS)[number] | undefined);
    return field && ROW_FIELDS.includes(field) ? rowName(Number(row[1]), field) : `matrix_${row[1]}`;
  }
  return bare === 'matrix' ? 'matrix' : undefined;
}

export const rfpResponse: LineForm = {
  key: RFP_KEY,
  startLabel: 'Start response',
  drawerTitle: 'Prepare an RFP response',
  // The records and rows belong to one project.
  projectBound: ['matrix_n', ...SINGLES.map((s) => s.name), ...Array.from({ length: MAX_ROWS_FALLBACK }, (_, i) => ROW_FIELDS.map((f) => rowName(i, f))).flat()],
  Form: Fields,
  missing(values, line) {
    const out: { name: string; label: string }[] = [];
    if (line && referenceOf(line.request_schema) && !textOf(values.reference)) out.push({ name: 'reference', label: 'Reference' });
    for (let i = 0; i < countOf(values); i++) {
      const empty = {
        key: !textOf(values[rowName(i, 'key')]),
        evidence: !optionOf(values[rowName(i, 'evidence')]),
        response: !textOf(values[rowName(i, 'response')]),
        disposition: typeof values[rowName(i, 'disposition')] !== 'string',
      };
      for (const f of ROW_FIELDS) if (empty[f]) out.push({ name: rowName(i, f), label: `Row ${i + 1} ${ROW_LABELS[f].toLowerCase()}` });
    }
    return out;
  },
  buildBody(values, ctx, line) {
    const one = (name: string) => idOf(optionOf(values[name]));
    const matrix = Array.from({ length: countOf(values) }, (_, i) => ({
      key: textOf(values[rowName(i, 'key')]),
      evidence_id: one(rowName(i, 'evidence')),
      response: textOf(values[rowName(i, 'response')]),
      disposition: values[rowName(i, 'disposition')],
    }));
    return {
      line: RFP_KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: { payload: { response_evidence: one('response_evidence'), public_terms: one('public_terms'), lessons: one('lessons'), sources: { requirements: one('requirements'), plan: one('plan'), costing: one('costing') }, matrix } },
      ...(line && referenceOf(line.request_schema) ? { reference: textOf(values.reference) } : {}),
    } as never;
  },
  available: (line) => JSON.stringify(line.request_schema).includes('"matrix"'),
  target,
};
