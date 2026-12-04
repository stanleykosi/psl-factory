'use client';

// Enter or change the price-check examples (the price-check owner only): one normal example with the prices the owner expects,
// and one example where a single value is unknown, which must leave the project unpriced rather than counted as zero.
import { useState } from 'react';

import { Button, Drawer, MoneyField, Select, TextField } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { failureNotice, useSetupWrite } from '../writes';
import { sendCommand, type Card, type CostingRuleRead } from './api';

type Amounts = Record<string, string>;

function Inputs({ card, read, values, onChange, prefix }: { card: Card; read: CostingRuleRead; values: Amounts; onChange: (key: string, value: string) => void; prefix: string }) {
  return (
    <div className="costing-grid">
      {card.roles.map((r) => (
        <TextField key={r.key} label={`${r.name}: days`} value={values[`days:${r.key}`] ?? ''} inputMode="decimal" onChange={(e) => onChange(`days:${r.key}`, e.target.value)} id={`${prefix}-days-${r.key}`} />
      ))}
      {read.running.map((r) => (
        <MoneyField key={r.key} label={r.label} value={values[`running:${r.key}`] ?? ''} onChange={(v) => onChange(`running:${r.key}`, v ?? '')} id={`${prefix}-running-${r.key}`} />
      ))}
    </div>
  );
}

const pairs = (values: Amounts, prefix: 'days' | 'running') =>
  Object.entries(values).filter(([k, v]) => k.startsWith(`${prefix}:`) && v.trim() !== '').map(([k, v]) => ({ key: k.slice(prefix.length + 1), value: v.replace(/,/g, '').trim() }));

export function ExamplesDrawer({ caseId, read, card, ruleId, onClose, onDone }: { caseId: string; read: CostingRuleRead; card: Card; ruleId: number; onClose: () => void; onDone: (message: string) => void }) {
  const [normal, setNormal] = useState<Amounts>({});
  const [expected, setExpected] = useState<Amounts>({});
  const [exception, setException] = useState<Amounts>({});
  const [unknown, setUnknown] = useState<string | undefined>();
  const [errors, setErrors] = useState<{ expected?: string; unknown?: string }>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const unknowns = [...card.roles.map((r) => ({ value: `days:${r.key}`, label: `${r.name}: days` })), ...read.running.map((r) => ({ value: `running:${r.key}`, label: r.label }))];

  const submit = async () => {
    const found: typeof errors = {};
    if (read.outputs.some((o) => !(expected[o.key] ?? '').trim())) found.expected = 'Enter every expected amount.';
    if (!unknown) found.unknown = 'Choose the value that is unknown.';
    setErrors(found);
    setNotice(null);
    if (Object.keys(found).length > 0) return;
    const result = await run(() => sendCommand(caseId, {
      action: 'examples', revision: read.revision, rule_id: ruleId, predecessor_id: read.examples?.id ?? null,
      normal: { days: pairs(normal, 'days'), running: pairs(normal, 'running'), expected: read.outputs.map((o) => ({ key: o.key, value: expected[o.key].replace(/,/g, '').trim() })) },
      exception: { days: pairs(exception, 'days'), running: pairs(exception, 'running'), unknown: unknown! },
    }));
    if (!result) return;
    if (result.ok) onDone('The price-check examples are saved. Both confirmations come next.');
    else setNotice(failureNotice(result.error));
  };

  return (
    <Drawer title="Price-check examples" eyebrow="COSTING RULE" subline="Work two projects out yourself and enter what you expect." onClose={onClose}>
      <form className="costing-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <h3 className="costing-example__title">Normal example</h3>
        <p className="setup-help">Leave a role empty if it is not used in this example.</p>
        <Inputs card={card} read={read} values={normal} prefix="n" onChange={(k, v) => setNormal((x) => ({ ...x, [k]: v }))} />
        <div className="costing-grid">
          {read.outputs.map((o) => (
            <MoneyField key={o.key} label={`Expected: ${o.label.toLowerCase()}`} value={expected[o.key] ?? ''} onChange={(v) => setExpected((x) => ({ ...x, [o.key]: v ?? '' }))} id={`expected-${o.key.replace(':', '-')}`} />
          ))}
        </div>
        {errors.expected && <p className="setup-help setup-help--error">{errors.expected}</p>}
        <h3 className="costing-example__title">Example with an unknown value</h3>
        <p className="setup-help">Pick the one value that is not known. The project must then be held, not priced.</p>
        <Inputs card={card} read={read} values={exception} prefix="x" onChange={(k, v) => setException((x) => ({ ...x, [k]: v }))} />
        <Select label="The unknown value" placeholder="Choose a value" value={unknown} options={unknowns} error={errors.unknown} onChange={setUnknown} />
        {notice && <OutcomeNotice notice={notice} />}
        <div className="people-actions">
          <Button type="submit" busy={busy}>Save the examples</Button>
          <Button kind="secondary" onClick={onClose}>Cancel</Button>
        </div>
      </form>
    </Drawer>
  );
}
