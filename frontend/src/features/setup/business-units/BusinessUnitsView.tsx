'use client';

// /setup/business-units (design engineer decision, 15 Dec 2026): PSL Group's business units, fixed and set here by an administrator, not
// uploaded by Finance each month. Each unit may be connected to one of the factory's own revenue lines; today that is SaaS, the PM line.
// A unit with no connected line says "Not connected yet" and has no figure anywhere. Two steps: what is in force, and (for an administrator)
// the change form. Every value and every permission is the server's; `can_edit` only says whether to draw the form.
import { Suspense, useState } from 'react';

import { Button, formatDayTime, Panel, Select, Tag, TextField, useToastWhen } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { failureNotice, useSetupWrite } from '../writes';
import { readBusinessUnits, saveBusinessUnits, type BusinessUnitsRead } from './api';

import './business-units.css';

type Line = BusinessUnitsRead['lines'][number];
type Row = { id: number; name: string; line: string };

export const NOT_CONNECTED = 'Not connected yet';

export function BusinessUnitsPageView() {
  return (
    <Suspense>
      <ScopedPage home>{({ caseId }) => <BusinessUnitsBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function BusinessUnitsBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readBusinessUnits(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the business units" />;
  return <Units caseId={caseId} read={state.data} refresh={async () => void (await refresh())} />;
}

function Units({ caseId, read, refresh }: { caseId: string; read: BusinessUnitsRead; refresh: () => Promise<void> }) {
  const [message, setMessage] = useState<string | null>(null);
  useToastWhen(message);
  return (
    <div className="setup-page bu-setup-page">
      <h2 className="people-title">Business units</h2>
      <p className="setup-help">
        PSL Group’s divisions. They are fixed and set here, not uploaded by Finance each month. A unit connected to a line takes its figures from the factory’s own records: invoices and payments on that line count to the unit automatically.
        A unit that is not connected yet has no figure anywhere, never 0. Add the others as their lines connect.
      </p>
      <Panel
        head={<span className="bu-setup-head"><span>In force</span><Tag tone={read.confirmed ? 'done' : 'waiting'}>{read.confirmed ? `Version ${read.version}` : 'Not yet confirmed'}</Tag></span>}
        headingLevel={2}
        className="bu-setup-step"
      >
        <ul className="bu-setup-units" aria-label="Business units in force">
          {read.units.map((unit) => (
            <li key={unit.name} className="bu-setup-unit">
              <span className="bu-setup-name">{unit.name}</span>
              {unit.connected ? <Tag tone="done">{`Connected to ${unit.line_title}`}</Tag> : <Tag tone="waiting">{NOT_CONNECTED}</Tag>}
            </li>
          ))}
        </ul>
        {!read.confirmed && <p className="setup-help">Nobody has confirmed these yet. Until an administrator saves them, the Business-unit report says “PSL to confirm” for the number of units.</p>}
        {read.confirmed && read.set_at && <p className="setup-help">Set by {read.set_by ?? 'the factory'} on {formatDayTime(read.set_at)}.</p>}
        <p className="setup-help">Revenue that does not come from a connected line still comes from the revenue map and the accounting connection. Anything unmapped stays Finance’s call in the report.</p>
      </Panel>

      {read.can_edit ? (
        <Panel head={<span className="bu-setup-head"><span>Change the units</span></span>} headingLevel={2} className="bu-setup-step">
          <ChangeForm caseId={caseId} read={read} onDone={(text) => { setMessage(text); void refresh(); }} />
        </Panel>
      ) : (
        <p className="setup-help">Only an administrator can change the business units.</p>
      )}

      {read.history.length > 0 && (
        <Panel head={<span className="bu-setup-head"><span>Versions so far</span></span>} headingLevel={2} className="bu-setup-step">
          <ul className="bu-setup-history" aria-label="Versions so far">
            {read.history.map((v) => (
              <li key={v.version}>
                <span className="bu-setup-name">Version {v.version}</span>
                <span className="setup-help">{v.units.join(', ')} · {v.set_by ?? 'the factory'} · {formatDayTime(v.set_at)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

const lineOptions = (lines: Line[]) => [
  { value: '', label: NOT_CONNECTED },
  ...lines.map((l) => ({ value: l.key, label: l.title, ...(l.connected ? {} : { disabledReason: 'Not connected to the factory yet' }) })),
];

function ChangeForm({ caseId, read, onDone }: { caseId: string; read: BusinessUnitsRead; onDone: (text: string) => void }) {
  const [rows, setRows] = useState<Row[]>(() => read.units.map((u, id) => ({ id, name: u.name, line: u.line ?? '' })));
  const [nextId, setNextId] = useState(read.units.length);
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const options = lineOptions(read.lines);

  const edit = (id: number, patch: Partial<Row>) => {
    setRows((current) => current.map((r) => (r.id === id ? { ...r, ...patch } : r)));
    setProblem(null);
  };

  const submit = async () => {
    setNotice(null);
    const names = rows.map((r) => r.name.trim().replace(/\s+/g, ' '));
    if (names.some((n) => n === '')) return setProblem('Give every unit a name.');
    if (new Set(names.map((n) => n.toLowerCase())).size !== names.length) return setProblem('Each unit name must be different.');
    const result = await run(() => saveBusinessUnits(caseId, { version: read.version, units: rows.map((r, i) => ({ name: names[i], line: (r.line || null) as Line['key'] | null })) }));
    if (!result) return;
    if (result.ok) onDone('Business units saved.');
    else setNotice(failureNotice(result.error));
  };

  return (
    <form className="bu-setup-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <ul className="bu-setup-rows" aria-label="Business units to save">
        {rows.map((row, i) => (
          <li key={row.id} className="bu-setup-row">
            <TextField label="Unit name" value={row.name} maxLength={40} disabled={busy} onChange={(e) => edit(row.id, { name: e.target.value })} fieldClassName="bu-setup-field" />
            <Select label="Connected to" options={options} value={row.line} onChange={(v) => edit(row.id, { line: v })} placeholder={NOT_CONNECTED} disabled={busy} fieldClassName="bu-setup-field" />
            <Button kind="secondary" type="button" disabled={busy || rows.length === 1} aria-label={`Remove ${row.name || `unit ${i + 1}`}`} onClick={() => { setRows((c) => c.filter((r) => r.id !== row.id)); setProblem(null); }}>Remove</Button>
          </li>
        ))}
      </ul>
      {problem && <p className="setup-help setup-help--error" role="alert">{problem}</p>}
      {notice && <OutcomeNotice notice={notice} />}
      <div className="bu-setup-actions">
        <Button kind="secondary" type="button" disabled={busy || rows.length >= read.max_units} onClick={() => { setRows((c) => [...c, { id: nextId, name: '', line: '' }]); setNextId(nextId + 1); }}>Add a unit</Button>
        <Button type="submit" busy={busy}>Save the business units</Button>
      </div>
      <p className="setup-help">Saving records you and the time, and keeps the earlier version. A unit connected to a line takes that line’s figures automatically; the others show “{NOT_CONNECTED}”.</p>
    </form>
  );
}
