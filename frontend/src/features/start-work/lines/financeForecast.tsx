'use client';

// F-141: Cash forecast (SCR-04-*-forecast). The scenario is chosen; its as-of date, months and source records are read from the
// server (`forecast-scenarios/{id}/intake`) and sent back exactly as read, never typed. The audience is a plain choice and the
// template is optional. No amount is read or shown.
import { useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';

import { ChoiceControl, TextControl, WaitingRecord } from '../engine/controls';
import type { StartBody } from '../types';
import { chosen, control, hasIntake, missingOf, optionOf, SourceOne, targeter, textOf } from './financeControls';
import type { LineForm, LineFormProps } from './index';

const KEY = 'finance-forecast/v1';
const SCENARIO = control('scenario', 'Scenario', true);
const TEMPLATE = control('template', 'Template', false);
const AUDIENCE = { ...control('audience', 'Audience', true, 'choice'), values: ['internal', 'management', 'group'] };

type Selection = { protocol: string; as_of: string; months: string[]; source_ids: number[] };
const selectionOf = (value: unknown): Selection | null => {
  try {
    return typeof value === 'string' ? (JSON.parse(value) as Selection) : null;
  } catch {
    return null;
  }
};
const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;
export const NOT_READ = 'We couldn’t read this scenario’s months and sources. Choose it again to try once more.';

function ForecastFields({ values, setValue, errors, readOnly, caseId, onRevision }: LineFormProps) {
  const [reading, setReading] = useState(false);
  const [failed, setFailed] = useState(false);
  const latest = useRef(0);
  const scenario = optionOf(values.scenario);
  const selection = selectionOf(values.selection);
  const common = { caseId, lineKey: KEY, onRevision, disabled: readOnly };

  async function choose(next: ReturnType<typeof optionOf>) {
    const seq = ++latest.current;
    setValue('scenario', next);
    setValue('selection', undefined);
    setFailed(false);
    if (!next || !caseId) return;
    setReading(true);
    try {
      const read = await call(liveApi.GET('/api/v1/projects/{case_id}/forecast-scenarios/{scenario_id}/intake', { params: { path: { case_id: caseId, scenario_id: Number.parseInt(next.value, 10) } } }));
      if (seq !== latest.current) return;
      onRevision(read.case_revision);
      setValue('selection', JSON.stringify({ protocol: read.protocol, as_of: read.as_of, months: read.months, source_ids: read.source_ids }));
    } catch {
      if (seq === latest.current) setFailed(true);
    } finally {
      if (seq === latest.current) setReading(false);
    }
  }

  return (
    <>
      <SourceOne {...common} field={SCENARIO} sourceField="value.scenario_id" value={scenario} error={errors.scenario} onChange={(next) => void choose(next)} />
      {scenario && (
        <p className="psl-hint" role="status">
          {reading ? 'Reading the scenario…' : failed ? NOT_READ : selection ? `As of ${day(selection.as_of)} · ${count(selection.months.length, 'month')} · ${count(selection.source_ids.length, 'source')}` : ''}
        </p>
      )}
      <ChoiceControl field={AUDIENCE} value={typeof values.audience === 'string' ? values.audience : undefined} onChange={(v) => setValue('audience', v)} disabled={readOnly} error={errors.audience} />
      {caseId ? <SourceOne {...common} field={TEMPLATE} sourceField="value.template_id" value={optionOf(values.template)} error={errors.template} onChange={(next) => setValue('template', next)} /> : <WaitingRecord field={TEMPLATE} why="Choose a project first." />}
      <TextControl name="reference" label="Reference" required maxLength={160} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />
    </>
  );
}

export const financeForecast: LineForm = {
  key: KEY,
  startLabel: 'Start forecast',
  drawerTitle: 'Cash forecast',
  projectBound: ['scenario', 'selection', 'template'],
  Form: ForecastFields,
  available: hasIntake,
  missing: (values) =>
    missingOf([
      ['scenario', 'Scenario', chosen(values.scenario) && selectionOf(values.selection) !== null],
      ['audience', 'Audience', typeof values.audience === 'string'],
      ['reference', 'Reference', textOf(values.reference) !== ''],
    ]),
  buildBody(values, ctx) {
    const read = selectionOf(values.selection)!;
    const template = optionOf(values.template);
    return {
      line: KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: {
        value: {
          protocol: read.protocol,
          scenario_id: Number.parseInt(optionOf(values.scenario)!.value, 10),
          as_of: read.as_of,
          months: read.months,
          source_ids: read.source_ids,
          template_id: template ? Number.parseInt(template.value, 10) : null,
          audience: values.audience,
        },
      },
      reference: textOf(values.reference),
    } as StartBody;
  },
  target: targeter({ 'value.scenario_id': 'scenario', 'value.as_of': 'scenario', 'value.months': 'scenario', 'value.source_ids': 'scenario', 'value.protocol': 'scenario', 'value.template_id': 'template', 'value.audience': 'audience', value: 'scenario' }),
};
