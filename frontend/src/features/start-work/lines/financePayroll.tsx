'use client';

// F-141: Payroll, restricted (SCR-04-*-payroll). The payroll request is chosen; its two accepted provider files and the HR staff
// snapshots sent to this person are read for it (`payroll/requests/{id}/start-choices`). No row, name or pay is read or shown. Only
// the people the server admits see the line or its choices; a refusal says nothing about why.
import { useCallback, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';

import { TextControl, WaitingRecord } from '../engine/controls';
import type { OptionSource } from '../RecordPicker';
import type { LineOption, StartBody } from '../types';
import { chosen, control, hasIntake, ListOne, missingOf, optionOf, Pick, targeter, textOf } from './financeControls';
import type { LineForm, LineFormProps } from './index';

const KEY = 'finance-payroll/v1';
const REQUEST = control('request', 'Payroll request', true);
const FILES = control('inputs', 'Accepted provider files', true);
export const NOT_READ = 'We couldn’t read the files for this request. Choose it again to try once more.';
export const NEEDS_BOTH = 'Both providers’ files must be accepted before payroll can start.';

type Choices = { inputs: { id: number; provider: string; version: number }[]; snapshots: { id: number; captured_at: string; period: string }[] };
const choicesOf = (value: unknown): Choices | null => {
  try {
    return typeof value === 'string' ? (JSON.parse(value) as Choices) : null;
  } catch {
    return null;
  }
};
const day = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

function PayrollFields({ values, setValue, errors, readOnly, caseId, onRevision }: LineFormProps) {
  const [reading, setReading] = useState(false);
  const [failed, setFailed] = useState(false);
  const latest = useRef(0);
  const request = optionOf(values.request);
  const choices = choicesOf(values.choices);

  const requests = useCallback<OptionSource>(
    async (q, cursor) => {
      const page = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests', { params: { path: { case_id: caseId! }, query: { page: cursor ? Number.parseInt(cursor, 10) : undefined } } }));
      onRevision(page.revision);
      const needle = q.trim().toLowerCase();
      const items = page.items.map((r) => ({ value: String(r.id), label: `${r.reference} · ${r.period}` }) as LineOption).filter((o) => o.label.toLowerCase().includes(needle));
      return { items, next_cursor: page.next_page === null ? undefined : String(page.next_page) };
    },
    [caseId, onRevision],
  );

  async function choose(next: LineOption | undefined) {
    const seq = ++latest.current;
    setValue('request', next);
    setValue('choices', undefined);
    setValue('snapshot', undefined);
    setFailed(false);
    if (!next || !caseId) return;
    setReading(true);
    try {
      const read = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/start-choices', { params: { path: { case_id: caseId, request_id: Number.parseInt(next.value, 10) } } }));
      if (seq !== latest.current) return;
      onRevision(read.case_revision);
      setValue('choices', JSON.stringify({ inputs: read.inputs, snapshots: read.hr_snapshots }));
    } catch {
      if (seq === latest.current) setFailed(true);
    } finally {
      if (seq === latest.current) setReading(false);
    }
  }

  return (
    <>
      <ListOne caseId={caseId} lineKey={KEY} onRevision={onRevision} disabled={readOnly} field={REQUEST} source={requests} value={request} error={errors.request} onChange={(next) => void choose(next)} />
      {request ? (
        <div className="psl-field sw-field" data-field="inputs" id="sw-field-inputs" tabIndex={-1}>
          <span className="psl-label">Accepted provider files</span>
          {reading && <p className="psl-hint" role="status">Reading the files…</p>}
          {failed && <p className="psl-hint" role="status">{NOT_READ}</p>}
          {choices && (
            <ul className="psl-hint">
              {choices.inputs.map((input) => (
                <li key={input.id}>
                  {input.provider} · accepted · version {input.version}
                </li>
              ))}
            </ul>
          )}
          {choices && choices.inputs.length !== 2 && <p className="psl-hint">{NEEDS_BOTH}</p>}
          {errors.inputs && <span className="psl-error">{errors.inputs}</span>}
        </div>
      ) : (
        <WaitingRecord field={FILES} why="Choose the payroll request first." />
      )}
      {choices && (
        <Pick
          name="snapshot"
          label="HR staff snapshot"
          optional
          options={choices.snapshots.map((s) => ({ value: String(s.id), label: `${s.period} · captured ${day(s.captured_at)}` }))}
          value={typeof values.snapshot === 'string' ? values.snapshot : undefined}
          onChange={(next) => setValue('snapshot', next)}
          disabled={readOnly}
          error={errors.snapshot}
        />
      )}
      <p className="psl-hint">Only nominated HR readers can start payroll.</p>
      <TextControl name="reference" label="Reference" required maxLength={160} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />
    </>
  );
}

export const financePayroll: LineForm = {
  key: KEY,
  startLabel: 'Start payroll',
  drawerTitle: 'Payroll (restricted)',
  projectBound: ['request', 'choices', 'snapshot'],
  Form: PayrollFields,
  available: hasIntake,
  missing: (values) =>
    missingOf([
      ['request', 'Payroll request', chosen(values.request)],
      ['inputs', 'Accepted provider files', choicesOf(values.choices)?.inputs.length === 2],
      ['reference', 'Reference', textOf(values.reference) !== ''],
    ]),
  buildBody: (values, ctx) =>
    ({
      line: KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: {
        request_id: Number.parseInt(optionOf(values.request)!.value, 10),
        inputs: { input_ids: choicesOf(values.choices)!.inputs.map((i) => i.id), hr_snapshot_id: typeof values.snapshot === 'string' ? Number.parseInt(values.snapshot, 10) : null },
      },
      reference: textOf(values.reference),
    }) as StartBody,
  target: targeter({ request_id: 'request', 'inputs.input_ids': 'inputs', 'inputs.hr_snapshot_id': 'snapshot', inputs: 'inputs' }),
};
