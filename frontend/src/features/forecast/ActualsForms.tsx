'use client';

// F-103B: one forecast month's expected items and actuals (GET /work/{id}/forecast/actuals/{month}) and the three things a person may do there:
// record an actual, match it to an expected item, or leave it unmatched with a reason. Match is offered only for a row not already matched; an actual with
// no amount is shown Unknown and cannot be chosen; the amount is typed text, checked as a decimal and sent exactly as typed (nothing is filled in, summed or
// shown as a remainder). A row says "Matched" only when the month read, taken again after the write, says so. A write reloads the forecast and, through
// the new read, this month.
import { useEffect, useMemo, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { Money, Select, Table, TextArea, TextField, Button } from '@/components';
import type { LiveForecast } from '@/api/types';
import { newIdempotencyKey } from '@/features/start-work/intake';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import {
  REASON_LIMIT,
  actualHeld,
  actualInputs,
  amountHeld,
  leaveUnmatchedCommand,
  matchHeld,
  matchInputs,
  unmatchedHeld,
  unmatchedInputs,
  IDS,
  type MonthRead,
} from './forecastCommands';
import { words } from './labels';
import { Press, type Send } from './Press';
import { EvidenceSelect } from './ReviewForm';
import type { ForecastEvidence } from './useForecastEvidence';

type Row = MonthRead['rows'][number];
type Actual = MonthRead['actuals'][number];
type Month = { status: 'loading' } | { status: 'failed' } | { status: 'ready'; read: MonthRead };

/** The month read; it is taken again whenever a new forecast read lands, so a write is shown from the re-read. Nothing is sent from here. */
function useMonth(workId: number, month: string, readback: unknown): Month {
  const [state, setState] = useState<{ month: string; result: Month } | null>(null);
  useEffect(() => {
    if (month === '') return;
    let active = true;
    call(liveApi.GET('/api/v1/work/{work_id}/forecast/actuals/{month}', { params: { path: { work_id: workId, month } } }))
      .then((read) => active && setState({ month, result: { status: 'ready', read } }))
      .catch(() => active && setState({ month, result: { status: 'failed' } }));
    return () => {
      active = false;
    };
  }, [workId, month, readback]);
  return state?.month === month ? state.result : { status: 'loading' };
}

const actualLabel = (a: Actual, currency: string) => `Actual ${a.id} · ${a.direction === 'outflow' ? 'Out' : 'In'} · ${a.amount === null ? 'Unknown' : `${currency} ${a.amount}`}`;
const actualOptions = (actuals: Actual[], currency: string) =>
  actuals.map((a) => ({ value: String(a.id), label: actualLabel(a, currency), ...(a.amount === null ? { disabledReason: 'No amount is recorded for this actual.' } : {}) }));

function MatchForm({ send, command, row, actuals, evidence, currency, revision }: { send: Send; command: CommandDescriptor; row: Row; actuals: Actual[]; evidence: ForecastEvidence; currency: string; revision: number | null }) {
  const [form, setForm] = useState({ actual: '', amount: '', evidence: '' });
  const [sent, setSent] = useState(0);
  // one key for this open form: a repeat of the same press carries it; a success or a re-read that changes the revision makes a new one
  const operationKey = useMemo(() => newIdempotencyKey(), [revision, sent, row.key]); // eslint-disable-line react-hooks/exhaustive-deps
  const held = matchHeld(form);
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, matchInputs({ itemKey: row.key, ...form }, operationKey))) === 'sent') {
      setForm({ actual: '', amount: '', evidence: '' });
      setSent((n) => n + 1);
    }
  };
  return (
    <div className="wr-block" role="group" aria-label={`Match ${row.key}`}>
      <Select label="Actual" placeholder="Choose the actual" options={actualOptions(actuals, currency)} value={form.actual} onChange={(v) => setForm({ ...form, actual: v })} />
      <TextField label="Amount" inputMode="decimal" autoComplete="off" hint="Type the amount exactly, for example 1000000.00" error={form.amount !== '' ? (amountHeld(form.amount) ?? undefined) : undefined} value={form.amount} onChange={(ev) => setForm({ ...form, amount: ev.target.value })} />
      <EvidenceSelect evidence={evidence} value={form.evidence} onChange={(v) => setForm({ ...form, evidence: v })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Match actual" held={held} onPress={() => void press()} />
      </div>
    </div>
  );
}

function UnmatchedForm({ send, command, row, actuals, currency }: { send: Send; command: CommandDescriptor; row: Row; actuals: Actual[]; currency: string }) {
  const [form, setForm] = useState({ actual: '', reason: '' });
  const held = unmatchedHeld(form);
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, unmatchedInputs({ itemKey: row.key, ...form }))) === 'sent') setForm({ actual: '', reason: '' });
  };
  return (
    <div className="wr-block" role="group" aria-label={`Leave ${row.key} unmatched`}>
      <Select label="Actual" placeholder="Choose the actual" options={actualOptions(actuals, currency)} value={form.actual} onChange={(v) => setForm({ ...form, actual: v })} />
      <TextArea label="Reason (needed)" limit={REASON_LIMIT} value={form.reason} onChange={(ev) => setForm({ ...form, reason: ev.target.value })} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Leave unmatched" kind="secondary" held={held} onPress={() => void press()} />
      </div>
    </div>
  );
}

function RecordForm({ send, command, evidence }: { send: Send; command: CommandDescriptor; evidence: ForecastEvidence }) {
  const [chosen, setChosen] = useState('');
  const held = actualHeld({ evidence: chosen });
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, actualInputs({ evidence: chosen }))) === 'sent') setChosen('');
  };
  return (
    <section className="wr-block" aria-label="Record an actual">
      <h4 className="wr-sub">Record an actual</h4>
      <EvidenceSelect evidence={evidence} value={chosen} onChange={setChosen} />
      <div className="wr-buttons">
        <Press send={send} command={command} label="Record actual" kind="secondary" held={held} onPress={() => void press()} />
      </div>
    </section>
  );
}

export function ActualsForms({ forecast, workId, readback, send, commands }: { forecast: LiveForecast; workId: number; readback: unknown; send: Send; commands: CommandDescriptor[] }) {
  const months = forecast.result!.periods.map((p) => p.month);
  const currency = forecast.result!.currency;
  const [month, setMonth] = useState(() => {
    const asked = new URLSearchParams(window.location.search).get('month');
    return asked !== null && months.includes(asked) ? asked : '';
  });
  const [asked, setOpen] = useState<{ key: string; kind: 'match' | 'unmatched' } | null>(null);
  const read = useMonth(workId, month, readback);
  const match = commands.find((c) => c.id === IDS.match);
  const actual = commands.find((c) => c.id === IDS.actual);
  const unmatched = useMemo(() => leaveUnmatchedCommand(forecast, { workId }, month), [forecast, workId, month]);

  if (months.length === 0 || !match || !actual) return null;
  const ready = read.status === 'ready' ? read.read : null;
  // a form closes once the re-read shows its row matched
  const open = asked && ready?.rows.find((r) => r.key === asked.key)?.status.toLowerCase() !== 'matched' ? asked : null;
  const toggle = (key: string, kind: 'match' | 'unmatched') => setOpen(open?.key === key && open.kind === kind ? null : { key, kind });

  return (
    <section className="wr-block" aria-label="Actuals by month">
      <h3 className="wr-head">Actuals by month</h3>
      <Select label="Month" placeholder="Choose a month" options={months.map((m) => ({ value: m, label: m }))} value={month} onChange={(v) => { setMonth(v); setOpen(null); }} />
      {read.status === 'failed' && <p className="wr-line">We couldn’t load this month.</p>}
      {ready && ready.rows.length === 0 && <p className="wr-line">Nothing is expected in this month.</p>}
      {ready && ready.rows.length > 0 && (
        <Table
          caption={`Expected items for ${ready.month}`}
          rows={ready.rows}
          rowKey={(r) => r.key}
          empty=""
          wrapClassName="ws-tablewrap"
          tableClassName="ws-table"
          columns={[
            { key: 'key', header: 'Item', cell: (r) => <>{r.key}{r.notes.map((n) => <span key={n.id} className="ws-cite">Left unmatched: {n.reason}</span>)}</> },
            { key: 'expected', header: `Expected (${currency})`, num: true, cell: (r) => <Money value={r.expected} sign={false} /> },
            { key: 'actual', header: `Actual (${currency})`, num: true, cell: (r) => <Money value={r.actual} sign={false} /> },
            { key: 'status', header: 'Status', cell: (r) => words(r.status) },
            {
              key: 'do',
              header: 'Actions',
              hideHeader: true,
              cell: (r) =>
                r.status.toLowerCase() === 'matched' ? null : (
                  <span className="wr-buttons">
                    <Button kind="secondary" size="sm" aria-expanded={open?.key === r.key && open.kind === 'match'} disabled={send.busy} onClick={() => toggle(r.key, 'match')}>
                      Match
                    </Button>
                    <Button kind="secondary" size="sm" aria-expanded={open?.key === r.key && open.kind === 'unmatched'} disabled={send.busy} onClick={() => toggle(r.key, 'unmatched')}>
                      Leave unmatched
                    </Button>
                  </span>
                ),
            },
          ]}
          expanded={(r) => {
            if (!ready || open?.key !== r.key) return null;
            return open.kind === 'match' ? (
              <MatchForm send={send} command={match} row={r} actuals={ready.actuals} evidence={{ status: 'ready', choices: forecast.evidence_choices.match }} currency={currency} revision={forecast.expected_revision} />
            ) : unmatched ? (
              <UnmatchedForm send={send} command={unmatched} row={r} actuals={ready.actuals} currency={currency} />
            ) : null;
          }}
        />
      )}
      {ready?.more_actuals && <p className="wr-line">More actuals exist than are listed here.</p>}
      {ready && <RecordForm send={send} command={actual} evidence={{ status: 'ready', choices: forecast.evidence_choices.actual }} />}
    </section>
  );
}
