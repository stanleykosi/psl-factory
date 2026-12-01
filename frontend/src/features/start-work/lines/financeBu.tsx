'use client';

// F-141: Business-unit totals (SCR-04-*-bu). Staff work starts from an exact payroll match and its exception rules; event work starts
// from an accepted event source and may be compared with a Finance allocation run. The project's choices come from one read of
// `business-unit-intake`; no name or pay is read or shown here.
import { useEffect, useMemo, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';

import { ChoiceControl, TextControl, WaitingRecord } from '../engine/controls';
import type { OptionSource } from '../RecordPicker';
import type { LineOption, StartBody } from '../types';
import { chosen, control, hasIntake, idsOf, ListMany, ListOne, missingOf, optionOf, optionsOf, Pick, targeter, textOf } from './financeControls';
import type { LineForm, LineFormProps } from './index';

const KEY = 'finance-bu/v1';
const MODE = { ...control('mode', 'Mode', true, 'choice'), values: ['staff', 'event'], valueLabels: { staff: 'Staff', event: 'Event' } };
const PAYROLL = control('payroll_id', 'Payroll staff match', true);
const SOURCE = control('source_id', 'Event source', true);
const COMPARISON = control('comparison', 'Compare with', false);
const METRICS = ['revenue', 'direct_cost', 'staff_cost', 'opex', 'other'].map((value) => ({ value, label: value.charAt(0).toUpperCase() + value.slice(1).replace('_', ' ') }));

type Read = Awaited<ReturnType<typeof readIntake>>;
const readIntake = (caseId: string) => call(liveApi.GET('/api/v1/projects/{case_id}/business-unit-intake', { params: { path: { case_id: caseId } } }));

/** The project's choices, read once per project. `null` while it is being read. */
function useChoices(caseId: string | null, onRevision: (caseRevision: number) => void) {
  const [state, setState] = useState<{ caseId: string; data: Read | null } | null>(null);
  const revision = useRef(onRevision);
  useEffect(() => {
    revision.current = onRevision;
  });
  useEffect(() => {
    if (!caseId) return undefined;
    let live = true;
    readIntake(caseId).then(
      (data) => {
        if (!live) return;
        setState({ caseId, data });
        revision.current(data.case_revision);
      },
      () => live && setState({ caseId, data: null }),
    );
    return () => {
      live = false;
    };
  }, [caseId]);
  return state && state.caseId === caseId ? state : null;
}

const listOf = (items: LineOption[]): OptionSource => async (q) => {
  const needle = q.trim().toLowerCase();
  return { items: items.filter((item) => item.label.toLowerCase().includes(needle)) };
};
const option = (id: number, label: string) => ({ value: String(id), label }) as LineOption;

function BuFields({ values, setValue, errors, readOnly, caseId, onRevision }: LineFormProps) {
  const read = useChoices(caseId, onRevision);
  const data = read?.data ?? null;
  const mode = typeof values.mode === 'string' ? values.mode : undefined;
  const payroll = optionOf(values.payroll_id);
  const payrolls = useMemo(() => listOf((data?.payroll ?? []).map((p) => option(p.id, `${p.reference} · #${p.id}`))), [data]);
  const events = useMemo(() => listOf((data?.events ?? []).map((e) => option(e.id, `${e.reference} · ${e.version} · #${e.id}`))), [data]);
  const rules = useMemo(
    () => listOf((data?.rules ?? []).filter((r) => payroll && r.payroll_id === Number.parseInt(payroll.value, 10)).map((r) => option(r.id, `${r.reference} · ${r.version} · #${r.id}`))),
    [data, payroll],
  );
  const runs = useMemo(() => listOf((data?.comparisons ?? []).map((id) => option(id, `Allocation run #${id}`))), [data]);
  const common = { caseId, lineKey: KEY, onRevision, disabled: readOnly };
  const reading = caseId !== null && read === null;
  const failed = read !== null && data === null;

  return (
    <>
      <ChoiceControl
        field={MODE}
        value={mode}
        onChange={(next) => {
          setValue('mode', next);
          for (const name of ['payroll_id', 'rule_ids', 'source_id', 'comparison', 'metric']) setValue(name, undefined);
        }}
        disabled={readOnly}
        error={errors.mode}
      />
      {(reading || failed) && (
        <p className="psl-hint" role="status">
          {reading ? 'Reading this project’s choices…' : 'We couldn’t read this project’s choices. Choose the project again to try once more.'}
        </p>
      )}
      {mode === 'staff' && (
        <>
          <ListOne {...common} field={PAYROLL} source={payrolls} value={payroll} error={errors.payroll_id} onChange={(next) => { setValue('payroll_id', next); setValue('rule_ids', undefined); }} />
          <p className="psl-hint">You must be a payroll reader.</p>
          {payroll ? (
            <ListMany {...common} name="rule_ids" label="Exception rules" optional source={rules} value={optionsOf(values.rule_ids)} error={errors.rule_ids} onChange={(next) => setValue('rule_ids', next.length > 0 ? next : undefined)} />
          ) : (
            <WaitingRecord field={control('rule_ids', 'Exception rules', false)} why="Choose the payroll staff match first." />
          )}
        </>
      )}
      {mode === 'event' && (
        <>
          <ListOne {...common} field={SOURCE} source={events} value={optionOf(values.source_id)} error={errors.source_id} onChange={(next) => setValue('source_id', next)} />
          <ListOne {...common} field={COMPARISON} source={runs} value={optionOf(values.comparison)} error={errors.comparison} onChange={(next) => { setValue('comparison', next); if (!next) setValue('metric', undefined); }} />
          {optionOf(values.comparison) && <Pick name="metric" label="Compare on" optional={false} options={METRICS} value={typeof values.metric === 'string' ? values.metric : undefined} onChange={(next) => setValue('metric', next)} disabled={readOnly} error={errors.metric} />}
        </>
      )}
      <TextControl name="reference" label="Description" required maxLength={160} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />
      <p className="psl-hint">No names or pay.</p>
    </>
  );
}

const id = (value: Parameters<typeof optionOf>[0]) => Number.parseInt(optionOf(value)!.value, 10);

export const financeBu: LineForm = {
  key: KEY,
  startLabel: 'Start BU totals',
  drawerTitle: 'Business-unit totals',
  projectBound: ['mode', 'payroll_id', 'rule_ids', 'source_id', 'comparison', 'metric'],
  Form: BuFields,
  available: hasIntake,
  missing: (values) =>
    missingOf([
      ['mode', 'Mode', values.mode === 'staff' || values.mode === 'event'],
      ...(values.mode === 'staff' ? ([['payroll_id', 'Payroll staff match', chosen(values.payroll_id)]] as [string, string, boolean][]) : []),
      ...(values.mode === 'event' ? ([['source_id', 'Event source', chosen(values.source_id)]] as [string, string, boolean][]) : []),
      ...(values.mode === 'event' && chosen(values.comparison) ? ([['metric', 'Compare on', typeof values.metric === 'string']] as [string, string, boolean][]) : []),
      ['reference', 'Description', textOf(values.reference) !== ''],
    ]),
  buildBody(values, ctx) {
    const staff = values.mode === 'staff';
    const inputs = staff
      ? { mode: 'staff', payroll_id: id(values.payroll_id), source_id: null, rule_ids: idsOf(values.rule_ids), comparison: null }
      : { mode: 'event', payroll_id: null, source_id: id(values.source_id), rule_ids: [], comparison: chosen(values.comparison) ? { run_id: id(values.comparison), metric: values.metric } : null };
    return { line: KEY, case_id: ctx.caseId, case_revision: ctx.caseRevision, idempotency_key: ctx.idempotencyKey, intake: { inputs }, reference: textOf(values.reference) } as StartBody;
  },
  target: targeter({ 'inputs.mode': 'mode', 'inputs.payroll_id': 'payroll_id', 'inputs.rule_ids': 'rule_ids', 'inputs.source_id': 'source_id', 'inputs.comparison.metric': 'metric', 'inputs.comparison': 'comparison', inputs: 'mode' }),
};
