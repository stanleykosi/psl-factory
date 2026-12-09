'use client';

// F-140: Archive a project. The schema's `inventory` is an object whose keys are the evidence kinds the project's archive rules ask for,
// so the engine cannot draw it from the schema alone. The kinds come from the served source fields (`inventory.<kind>` in
// `GET /projects/{case_id}/intake-sources`); each is one optional record, and a kind left empty is sent as null (declared unprovided).
import { useEffect } from 'react';

import { textOf } from '../engine/body';
import { TextControl } from '../engine/controls';
import { referenceOf } from '../engine/schema';
import { SourcePicker } from '../SourcePicker';
import type { FieldValue } from '../intake';
import type { StartBody } from '../types';
import { fetchSources } from '../useStartWork';
import type { LineForm, LineFormProps } from '.';

const KEY = 'delivery-archive/v1';
const KINDS = 'inventory_kinds';
const PREFIX = 'inventory.';

const optionOf = (value: FieldValue | undefined) => (value && typeof value === 'object' && 'value' in value ? value : undefined);
const idOf = (value: FieldValue | undefined) => {
  const option = optionOf(value);
  const id = option ? Number.parseInt(String(option.value), 10) : Number.NaN;
  return Number.isSafeInteger(id) ? id : null;
};
// `inventory_kinds` is the comma list of the project's kinds; a single space says "read, and the project asks for none".
const kindsOf = (values: Record<string, FieldValue | undefined>) => (typeof values[KINDS] === 'string' ? (values[KINDS] as string).split(',').map((k) => k.trim()).filter(Boolean) : []);
const words = (kind: string) => {
  const text = kind.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

function Form({ values, setValue, errors, readOnly, caseId, line, onRevision }: LineFormProps) {
  const reference = referenceOf(line.request_schema);
  // The kinds are the project's own: read them once the project is chosen.
  useEffect(() => {
    if (!caseId) return;
    let live = true;
    void fetchSources(caseId, KEY).then(
      (page) => live && setValue(KINDS, page.fields.filter((f) => f.startsWith(PREFIX)).map((f) => f.slice(PREFIX.length)).join(',') || ' '),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [caseId, setValue]);
  const dossier = optionOf(values.dossier_id);
  return (
    <>
      {caseId ? (
        <SourcePicker
          key={caseId}
          caseId={caseId}
          lineKey={KEY}
          field="dossier_id"
          label="Delivery record"
          emptyText="This project has no delivery record to start from yet."
          value={dossier ? { id: Number.parseInt(String(dossier.value), 10), label: dossier.label } : undefined}
          onChange={(one) => setValue('dossier_id', one ? { value: String(one.id), label: one.label } : undefined)}
          onRevision={onRevision}
          disabled={readOnly}
          error={errors.dossier_id}
        />
      ) : (
        <div className="psl-field sw-field" data-field="dossier_id">
          <span className="psl-label">Delivery record</span>
          <span className="psl-input sw-display" aria-disabled="true">
            —
          </span>
          <span className="psl-hint">Choose a project first.</span>
        </div>
      )}
      {caseId &&
        kindsOf(values).map((kind) => {
          const chosen = optionOf(values[PREFIX + kind]);
          return (
            <SourcePicker
              key={`${caseId}-${kind}`}
              caseId={caseId}
              lineKey={KEY}
              field={PREFIX + kind}
              label={`${words(kind)} (optional)`}
              value={chosen ? { id: Number.parseInt(String(chosen.value), 10), label: chosen.label } : undefined}
              onChange={(one) => setValue(PREFIX + kind, one ? { value: String(one.id), label: one.label } : undefined)}
              onRevision={onRevision}
              disabled={readOnly}
              error={errors[PREFIX + kind]}
            />
          );
        })}
      {reference && !reference.optional && <TextControl name="reference" label="Reference" required maxLength={reference.maxLength} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />}
    </>
  );
}

export const deliveryArchive: LineForm = {
  key: KEY,
  startLabel: 'Start archive',
  drawerTitle: 'Archive the project',
  projectBound: ['dossier_id', KINDS, PREFIX],
  available: (line) => (line.request_schema as { properties?: { intake?: { properties?: { inventory?: unknown } } } } | null)?.properties?.intake?.properties?.inventory !== undefined,
  Form,
  missing(values, line) {
    const out: { name: string; label: string }[] = [];
    if (idOf(values.dossier_id) === null) out.push({ name: 'dossier_id', label: 'Delivery record' });
    // Without the project's kinds the inventory would be declared empty by mistake.
    else if (values[KINDS] === undefined) out.push({ name: 'inventory', label: 'Evidence inventory' });
    if (line && referenceOf(line.request_schema) && !referenceOf(line.request_schema)?.optional && !textOf(values.reference)) out.push({ name: 'reference', label: 'Reference' });
    return out;
  },
  buildBody(values, ctx, line) {
    const inventory: Record<string, number | null> = {};
    for (const kind of kindsOf(values)) inventory[kind] = idOf(values[PREFIX + kind]);
    return {
      line: KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: { dossier_id: idOf(values.dossier_id), inventory },
      ...(line && referenceOf(line.request_schema) && textOf(values.reference) ? { reference: textOf(values.reference) } : {}),
    } as unknown as StartBody;
  },
  target(name) {
    if (name === 'case_id' || name === 'case_revision') return 'project';
    if (name === 'line' || name === 'idempotency_key') return 'general';
    if (name === 'reference') return 'reference';
    const bare = name.startsWith('intake.') ? name.slice('intake.'.length) : name;
    if (bare === 'dossier_id') return 'dossier_id';
    if (bare.startsWith(PREFIX)) return bare;
    return undefined;
  },
};
