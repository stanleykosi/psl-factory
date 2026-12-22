'use client';

// SCR-18: name checks on one matching run. Drawn only when the API says the check is configured; each control follows its own flag
// (compare, send the difference to HR) and the attest form offers only the sides the API lists. A row's key travels in a request body,
// never in an address. Staff names are shown only here, in this protected page's state.
import { useCallback, useState } from 'react';

import type { ApiError } from '@/api/errors';
import type { PayrollNameChecks, PayrollRow } from '@/api/types';
import { Button, Callout, Panel, RadioGroup, Select, TextField, useToastWhen } from '@/components';

import { attestName, compareNames, readNameChecks, routeDifference } from './api';
import { useLoad, usePayrollWrites } from './hooks';
import { nameControls, RESULT_WORDS, rowKeyOf } from './model';
import { PartNote } from './PayrollFrame';

type Result = { id: number; result: keyof typeof RESULT_WORDS; sent: boolean };

export function NameChecks({ caseId, runId, rows, snapshotId, onDenied }: { onDenied: (error: ApiError) => void; caseId: string; runId: number; rows: PayrollRow[]; snapshotId: number | null }) {
  const read = useCallback(() => readNameChecks(caseId), [caseId]);
  const { state, reload } = useLoad<PayrollNameChecks>(read, onDenied);
  const writes = usePayrollWrites(`${caseId}:names:${runId}`, reload, onDenied);
  const [results, setResults] = useState<Record<string, Result>>({});
  const [side, setSide] = useState<string | undefined>(undefined);
  const [rowChoice, setRowChoice] = useState<string | undefined>(undefined);
  const [name, setName] = useState('');
  const [source, setSource] = useState('');
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);

  if (state.status === 'loading') return null;
  if (state.status === 'error') return <PartNote error={state.error} />;
  const flags = state.data;
  const names = nameControls(flags, undefined);
  if (!names.any) return null;
  const keyed = rows.filter((r) => rowKeyOf(r) !== null);
  const busy = writes.pending !== null;
  const label = (r: PayrollRow) => `Row ${r.data_row ?? r.position} · ${r.employee}`;
  const chosen = keyed.find((r) => String(r.position) === rowChoice);
  const recordId = side === 'payroll' ? (chosen?.sources[0]?.input_id ?? null) : side === 'hr' ? snapshotId : null;
  const attestHeld = writes.locked.has('attest') ? 'Check the page before trying again.' : !chosen ? 'Choose a row first.' : side === undefined ? 'Choose whose name this is.' : recordId === null ? 'The HR snapshot isn’t known on this page.' : name.trim() === '' || source.trim() === '' ? 'Fill in the name and where it comes from.' : null;
  const mine = writes.notice?.scope.startsWith('attest') ? writes.notice : null;

  async function compare(r: PayrollRow) {
    const key = rowKeyOf(r);
    const input = r.sources[0]?.input_id;
    if (key === null || input === undefined) return;
    const { outcome, result } = await writes.run(`compare-${r.position}`, () => compareNames(caseId, flags.revision, runId, input, key), () => 'The names were compared.');
    if (outcome === 'sent' && result) setResults((now) => ({ ...now, [String(r.position)]: { id: result.id, result: result.result, sent: false } }));
  }

  async function route(r: PayrollRow) {
    const found = results[String(r.position)];
    if (!found) return;
    const { outcome } = await writes.run(`route-${r.position}`, () => routeDifference(caseId, found.id, flags.revision), () => 'The difference was sent to HR.');
    if (outcome === 'sent') setResults((now) => ({ ...now, [String(r.position)]: { ...found, sent: true } }));
  }

  async function attest() {
    const key = chosen ? rowKeyOf(chosen) : null;
    if (attestHeld !== null || key === null || recordId === null || (side !== 'payroll' && side !== 'hr')) return;
    const which = side;
    const { outcome } = await writes.run('attest', () => attestName(caseId, { revision: flags.revision, side: which, record_id: recordId, row_key: key, name: name.trim(), source_reference: source.trim() }), () => 'The name was recorded.');
    if (outcome === 'sent') {
      setName('');
      setSource('');
    }
  }

  return (
    <Panel head="Name checks" headingLevel={2} bodyClassName="pr-stack">
      {keyed.length === 0 && <p className="pr-line">No row here has a name to compare.</p>}
      <ul className="pr-list">
        {keyed.map((r) => {
          const found = results[String(r.position)];
          const control = nameControls(flags, found?.result);
          return (
            <li key={r.position} className="pr-card">
              <p className="pr-title">{label(r)}</p>
              {found && <p className="pr-line">{RESULT_WORDS[found.result]}</p>}
              {found?.sent && <p className="pr-line">Sent to HR</p>}
              <div className="pr-buttons">
                {control.compare && !found && (
                  <Button kind="secondary" busy={writes.pending === `compare-${r.position}`} busyLabel="Comparing…" disabled={busy || writes.locked.has(`compare-${r.position}`)} onClick={() => void compare(r)}>
                    Compare the two names
                  </Button>
                )}
                {control.route && !found?.sent && (
                  <Button kind="secondary" busy={writes.pending === `route-${r.position}`} busyLabel="Sending…" disabled={busy || writes.locked.has(`route-${r.position}`)} onClick={() => void route(r)}>
                    Send the difference to HR
                  </Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {names.sides.length > 0 && keyed.length > 0 && (
        <form
          className="pr-form"
          aria-label="Record a name"
          onSubmit={(ev) => {
            ev.preventDefault();
            void attest();
          }}
        >
          <Select label="Row" placeholder="Choose the row" options={keyed.map((r) => ({ value: String(r.position), label: label(r) }))} value={rowChoice} onChange={setRowChoice} />
          <RadioGroup legend="Whose name is this" options={names.sides.map((s) => ({ value: s, label: s === 'payroll' ? 'Payroll’s name' : 'HR’s name' }))} value={side} onChange={setSide} />
          <TextField label="Name as held" value={name} onChange={(ev) => setName(ev.target.value)} error={mine?.fields.name} />
          <TextField label="Where it comes from" value={source} onChange={(ev) => setSource(ev.target.value)} error={mine?.fields.source_reference} />
          <div className="pr-buttons">
            <Button type="submit" busy={writes.pending === 'attest'} busyLabel="Recording…" disabled={busy || attestHeld !== null} reason={attestHeld}>
              Record this name
            </Button>
          </div>
        </form>
      )}
      {writes.notice?.kind === 'error' && <Callout kind="problem">{writes.notice.text}</Callout>}
    </Panel>
  );
}
