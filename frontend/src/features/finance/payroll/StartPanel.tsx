'use client';

// SCR-09: "Continue to matching". The inputs come from start-choices (the accepted ones, newest of each provider); the button waits
// until both providers have one. The row count is in the label only when a ready count was served for every chosen input. One press
// sends one POST /work with a fresh key; the page then goes to the work item.
import { useState } from 'react';

import type { PayrollStartChoices } from '@/api/types';
import { Button, Callout, Select } from '@/components';

import { continueLabel, newestAccepted, TEXT } from './model';
import type { Notice } from './hooks';

export function StartPanel({ choices, readyById, notice, busy, locked, onStart }: { choices: PayrollStartChoices; readyById: Record<number, number>; notice: Notice | null; busy: boolean; locked: boolean; onStart: (inputIds: number[], snapshotId: number | null) => void }) {
  const [snapshot, setSnapshot] = useState<string | undefined>(undefined);
  const providers = choices.request.providers;
  const chosen = newestAccepted(choices.inputs, providers);
  const missing = providers.filter((p) => chosen[p] === null);
  const ids = providers.map((p) => chosen[p]).filter((n): n is number => n !== null);
  const reason = locked ? TEXT.uncertain : missing.length > 0 ? `Waiting for an accepted file from ${missing.join(' and ')}.` : null;
  const mine = notice?.scope === 'start' && notice.kind === 'error' ? notice : null;
  return (
    <div className="pr-stack">
      {choices.hr_snapshots.length > 0 && (
        <Select
          label="HR staff snapshot"
          optional
          placeholder="None"
          options={choices.hr_snapshots.map((s) => ({ value: String(s.id), label: `Snapshot ${s.id} · ${s.period}` }))}
          value={snapshot}
          onChange={setSnapshot}
        />
      )}
      {mine && <Callout kind="problem">{mine.text}</Callout>}
      <div className="pr-buttons">
        <Button busy={busy} busyLabel="Starting…" disabled={busy || reason !== null} reason={reason} onClick={() => onStart(ids, snapshot === undefined ? null : Number(snapshot))}>
          {continueLabel(ids.map((id) => readyById[id] ?? null))}
        </Button>
      </div>
    </div>
  );
}
