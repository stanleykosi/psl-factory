'use client';

// /setup/execution-settings (6 Dec 2026, D-218): what each line's agent work runs on, set once for the organisation and
// used by every project. Read only: one row per line and one for agent coordination, with the coordinator, the limits
// and the role whose person each line takes from Who does what at every run. Editing the limits comes later.
// Every value is the server's.
import { Suspense } from 'react';

import { Table, Tag, type Column } from '@/components';

import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { readExecutionSettings, type ExecutionSetting } from './api';

const ROLES: Record<string, string> = { PM: 'Project manager', Finance: 'Finance lead', 'PMO Lead': 'PMO lead' };

/** Use the largest whole unit that preserves the configured limit. */
export function ageText(seconds: number): string {
  const [amount, unit] = seconds % 86400 === 0 ? [seconds / 86400, 'day']
    : seconds % 3600 === 0 ? [seconds / 3600, 'hour']
    : seconds % 60 === 0 ? [seconds / 60, 'minute'] : [seconds, 'second'];
  return `${amount} ${unit}${amount === 1 ? '' : 's'}`;
}

export function limitsText(row: ExecutionSetting): string {
  const l = row.limits;
  if (!l) return 'Not applicable';
  return `${l.max_steps} steps, up to ${l.max_children} supporting tasks, evidence up to ${ageText(l.max_age_seconds)} old`;
}

export function peopleText(row: ExecutionSetting): string {
  if (row.line === null) return 'Whoever the work runs as';
  if (row.people.length === 0) return 'No person needed';
  return row.people.map((p) => `${p.field}: ${ROLES[p.role] ?? p.role}`).join('; ');
}

const COLUMNS: Column<ExecutionSetting>[] = [
  { key: 'line', header: 'Line', cell: (row) => row.title },
  { key: 'state', header: 'State', cell: (row) => (row.in_force ? <Tag tone="done">In force</Tag> : <Tag tone="waiting">Not set</Tag>) },
  { key: 'coordinator', header: 'Coordinator', cell: (row) => row.coordinator },
  { key: 'limits', header: 'Limits', cell: limitsText },
  { key: 'people', header: 'People, by role', cell: peopleText },
];

export function ExecutionSettingsPageView() {
  return (
    <Suspense>
      <ScopedPage home>{({ caseId }) => <ExecutionSettingsBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function ExecutionSettingsBody({ caseId }: { caseId: string }) {
  const { state, retry } = useRead(() => readExecutionSettings(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the execution settings" />;
  const read = state.data;
  const missing = read.items.filter((row) => !row.in_force).length;
  return (
    <div className="setup-page">
      <h2 className="people-title">Execution settings</h2>
      <p className="setup-help">What each line’s agent work runs on, set once for the organisation and used by every project, existing and new. {read.note}</p>
      {missing > 0 && <p className="setup-help">{missing} of {read.items.length} settings are not in force yet: work on those lines waits as “Execution rules need review”.</p>}
      <Table caption="Execution settings for every line" columns={COLUMNS} rows={read.items} rowKey={(row) => row.component} empty="No lines to show." />
    </div>
  );
}
