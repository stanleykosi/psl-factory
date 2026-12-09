'use client';

// Line 12: Emergency production fix — one-step Start work form (D-238).
// Calls POST /api/v1/projects/{case_id}/emergency-start so PM or PMO Lead logs the incident,
// classifies it (critical production & P1), and starts the Emergency production fix line in one submit.
import { RadioGroup, TextArea, TextField } from '@/components';
import { csrfHeader, liveApi } from '@/api/client';

import type { FieldValue } from '../intake';
import { START_TIMEOUT_MS } from '../useStartWork';
import type { LineForm, LineFormProps } from './index';

export const EMERGENCY_KEY = 'pmo-emergency/v1';

export type EmergencyBody = {
  case_revision: number;
  request_id: string;
  module: string;
  plan: string;
  critical_production: boolean | null;
  p1: boolean | null;
  background: true;
};

export type EmergencyPrepared = { caseId: string; emergency: EmergencyBody };
export const isEmergency = (prepared: unknown): prepared is EmergencyPrepared =>
  typeof prepared === 'object' && prepared !== null && 'emergency' in prepared;

const textOf = (value: FieldValue | undefined) => (typeof value === 'string' ? value : '');
const triOf = (value: FieldValue | undefined): boolean | null => (value === 'yes' ? true : value === 'no' ? false : null);

const TRI_OPTIONS = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
  { value: 'unknown', label: 'Not known' },
];

function EmergencyFields({ values, setValue, errors, readOnly }: LineFormProps) {
  return (
    <>
      <TextField
        label="Affected service or module"
        maxLength={160}
        disabled={readOnly}
        value={textOf(values.module)}
        error={errors.module}
        onChange={(ev) => setValue('module', ev.target.value)}
      />
      <TextArea
        label="What happened and the fix plan"
        limit={4000}
        disabled={readOnly}
        value={textOf(values.plan)}
        error={errors.plan}
        onChange={(ev) => setValue('plan', ev.target.value)}
      />
      <RadioGroup
        legend="Is this a critical production incident?"
        options={TRI_OPTIONS}
        value={textOf(values.critical_production) || 'yes'}
        onChange={(v) => setValue('critical_production', v)}
      />
      <RadioGroup
        legend="Confirmed Priority 1 (P1) incident?"
        options={TRI_OPTIONS}
        value={textOf(values.p1) || 'yes'}
        onChange={(v) => setValue('p1', v)}
      />
    </>
  );
}

const TARGETS: Record<string, string> = {
  case_revision: 'project',
  request_id: 'general',
  module: 'module',
  plan: 'plan',
  critical_production: 'critical_production',
  p1: 'p1',
};

export const pmoEmergency: LineForm = {
  key: EMERGENCY_KEY,
  startLabel: 'Start emergency fix',
  drawerTitle: 'Emergency production fix',
  Form: EmergencyFields,
  missing(values) {
    return [
      ...(textOf(values.module).trim() ? [] : [{ name: 'module', label: 'Affected service or module' }]),
      ...(textOf(values.plan).trim() ? [] : [{ name: 'plan', label: 'What happened and the fix plan' }]),
    ];
  },
  buildBody(values, ctx): EmergencyPrepared {
    const crit = values.critical_production === undefined ? true : triOf(values.critical_production);
    const p1 = values.p1 === undefined ? true : triOf(values.p1);
    return {
      caseId: ctx.caseId,
      emergency: {
        case_revision: ctx.caseRevision,
        request_id: ctx.idempotencyKey,
        module: textOf(values.module).trim(),
        plan: textOf(values.plan).trim(),
        critical_production: crit,
        p1,
        background: true,
      },
    };
  },
  send(prepared) {
    if (!isEmergency(prepared)) return Promise.reject(new Error('Not an emergency start'));
    return liveApi.POST('/api/v1/projects/{case_id}/emergency-start' as never, {
      params: { path: { case_id: prepared.caseId }, ...csrfHeader },
      body: prepared.emergency as never,
      signal: AbortSignal.timeout(START_TIMEOUT_MS),
    } as never);
  },
  target: (name) => TARGETS[name],
};
