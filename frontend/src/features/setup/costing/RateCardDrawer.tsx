'use client';

// Enter or change the rate card: the roles with their monthly rates, working days, the three margins (typed as percentages), the
// contingency (5 Dec 2026: PSL's percentage and what it applies to; required, never filled in for PSL), the currency, who owns
// the rule and its price check, and the signed decision the card stands on. The server checks every value.
import { useState } from 'react';

import { Button, Drawer, MoneyField, Select, TextField } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { ProofFields, useProof } from '../ProofFields';
import { failureNotice, useSetupWrite } from '../writes';
import { sendCommand, type ContingencyBase, type CostingRuleRead } from './api';
import { fractionToPercent, percentToFraction, roleKey } from './model';

type Role = Extract<Parameters<typeof sendCommand>[1], { action: 'rate_card' }>['owner_role'];
type Row = { key: string | null; name: string; rate: string };
type Errors = Partial<Record<'roles' | 'days' | 'standard' | 'baseline' | 'floor' | 'contingency' | 'currency' | 'owner' | 'ownerRole' | 'check' | 'checkRole', string>>;

export function RateCardDrawer({ caseId, read, onClose, onDone }: { caseId: string; read: CostingRuleRead; onClose: () => void; onDone: (message: string) => void }) {
  const { card, rule } = read;
  const [rows, setRows] = useState<Row[]>(card ? card.roles.map((r) => ({ key: r.key, name: r.name, rate: r.monthly_rate })) : [{ key: null, name: '', rate: '' }]);
  const [days, setDays] = useState(card ? String(card.working_days) : '');
  const [margins, setMargins] = useState({ standard: card ? fractionToPercent(card.margins.standard) : '', baseline: card ? fractionToPercent(card.margins.baseline) : '', floor: card ? fractionToPercent(card.margins.floor) : '' });
  const [contingency, setContingency] = useState(card?.contingency ? fractionToPercent(card.contingency.rate) : '');
  const [base, setBase] = useState<ContingencyBase>(card?.contingency?.base ?? 'resource_cost');
  const [currency, setCurrency] = useState(card?.currency ?? 'NGN');
  const [owner, setOwner] = useState<string | undefined>(rule ? String(rule.owner.id) : undefined);
  const [ownerRole, setOwnerRole] = useState<string | undefined>(rule?.owner.role);
  const [check, setCheck] = useState<string | undefined>(rule ? String(rule.price_check_owner.id) : undefined);
  const [checkRole, setCheckRole] = useState<string | undefined>(rule?.price_check_owner.role);
  const [errors, setErrors] = useState<Errors>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const proof = useProof(caseId, read.proofs.map((p) => ({ id: p.id, label: `Recorded decision ${p.id} (version ${p.version})` })));
  const { busy, run } = useSetupWrite();

  const change = (index: number, patch: Partial<Row>) => setRows((all) => all.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  const people = read.people.map((p) => ({ value: String(p.id), label: p.name }));
  const roles = read.roles.map((r) => ({ value: r, label: r }));

  const submit = async () => {
    const found: Errors = {};
    const filled = rows.filter((r) => r.name.trim() || r.rate.trim());
    if (filled.length === 0 || filled.some((r) => !r.name.trim() || !r.rate.trim())) found.roles = 'Give every role a name and a monthly rate.';
    if (!/^\d{1,2}$/.test(days.trim()) || Number(days) < 1 || Number(days) > 31) found.days = 'Enter a whole number from 1 to 31.';
    const fractions = { standard: percentToFraction(margins.standard), baseline: percentToFraction(margins.baseline), floor: percentToFraction(margins.floor) };
    (['standard', 'baseline', 'floor'] as const).forEach((name) => { if (fractions[name] === null) found[name] = 'Enter a percentage such as 20.'; });
    const contingencyRate = percentToFraction(contingency);
    if (contingencyRate === null) found.contingency = 'Enter PSL’s contingency percentage, such as 10. Enter 0 only if PSL decided on none.';
    if (!/^[A-Z]{3}$/.test(currency)) found.currency = 'Three capital letters, such as NGN.';
    if (!owner) found.owner = 'Choose the rule owner.';
    if (!ownerRole) found.ownerRole = 'Choose the owner’s role.';
    if (!check) found.check = 'Choose the price-check owner.';
    else if (check === owner) found.check = 'The price check needs someone other than the rule owner.';
    if (!checkRole) found.checkRole = 'Choose the price-check owner’s role.';
    setErrors(found);
    setNotice(null);
    const proofOk = proof.check();
    if (Object.keys(found).length > 0 || !proofOk) return;
    const taken: string[] = filled.filter((r) => r.key).map((r) => r.key as string);
    const roleRows = filled.map((r) => {
      const key = r.key ?? roleKey(r.name, taken);
      if (!r.key) taken.push(key);
      return { key, name: r.name.trim(), monthly_rate: r.rate.replace(/,/g, '').trim() };
    });
    let revision = read.revision;
    const result = await run(async () => {
      const evidence = await proof.attach(revision, (next) => { revision = next; });
      return sendCommand(caseId, {
        action: 'rate_card', revision, predecessor_id: rule?.id ?? null, evidence_id: evidence,
        card: { roles: roleRows, working_days: parseInt(days, 10), margins: { standard: fractions.standard!, baseline: fractions.baseline!, floor: fractions.floor! }, contingency: { rate: contingencyRate!, base }, currency },
        owner_id: Number(owner), owner_role: ownerRole! as Role, price_check_owner_id: Number(check), price_check_role: checkRole! as Role,
      });
    });
    if (!result) return;
    if (result.ok) onDone('The rate card is saved. Its price check and confirmations come next.');
    else setNotice(failureNotice(result.error));
  };

  return (
    <Drawer title="Rate card" eyebrow="COSTING RULE" subline="Monthly rates by role, and the margins PSL prices with." onClose={onClose}>
      <form className="costing-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <fieldset className="costing-roles">
          <legend>Roles and monthly rates</legend>
          {rows.map((row, i) => (
            <div className="costing-role" key={row.key ?? `new-${i}`}>
              <TextField label="Role" value={row.name} maxLength={80} onChange={(e) => change(i, { name: e.target.value })} />
              <MoneyField label="Monthly rate" value={row.rate} onChange={(v) => change(i, { rate: v ?? '' })} />
              {!row.key && rows.length > 1 && <Button kind="secondary" size="sm" onClick={() => setRows((all) => all.filter((_, j) => j !== i))}>Remove</Button>}
            </div>
          ))}
          {errors.roles && <p className="setup-help setup-help--error">{errors.roles}</p>}
          <div><Button kind="secondary" size="sm" onClick={() => setRows((all) => [...all, { key: null, name: '', rate: '' }])}>Add a role</Button></div>
        </fieldset>
        <TextField label="Working days in a month" value={days} inputMode="numeric" error={errors.days} onChange={(e) => setDays(e.target.value)} />
        <TextField label="Standard margin (%)" value={margins.standard} inputMode="decimal" error={errors.standard} onChange={(e) => setMargins({ ...margins, standard: e.target.value })} />
        <TextField label="Baseline margin (%)" value={margins.baseline} inputMode="decimal" error={errors.baseline} hint="Used if the client pushes back." onChange={(e) => setMargins({ ...margins, baseline: e.target.value })} />
        <TextField label="Minimum margin, the floor (%)" value={margins.floor} inputMode="decimal" error={errors.floor} hint="Never price below this." onChange={(e) => setMargins({ ...margins, floor: e.target.value })} />
        <TextField label="Contingency (%)" value={contingency} inputMode="decimal" error={errors.contingency} hint="PSL’s allowance for the unexpected. Enter 0 only if PSL decided on none." onChange={(e) => setContingency(e.target.value)} />
        <Select label="Contingency applies to" placeholder="Choose what it applies to" value={base} options={read.contingency_bases.map((b) => ({ value: b.key, label: b.label }))} onChange={(v) => setBase(v as ContingencyBase)} />
        <TextField label="Currency" value={currency} maxLength={3} error={errors.currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
        <Select label="Rule owner" placeholder="Choose a person" value={owner} options={people} error={errors.owner} onChange={setOwner} />
        <Select label="Owner’s role" placeholder="Choose a role" value={ownerRole} options={roles} error={errors.ownerRole} onChange={setOwnerRole} />
        <Select label="Price-check owner" placeholder="Choose a person" value={check} options={people} error={errors.check} hint="Enters and confirms the price-check examples." onChange={setCheck} />
        <Select label="Price-check owner’s role" placeholder="Choose a role" value={checkRole} options={roles} error={errors.checkRole} onChange={setCheckRole} />
        <ProofFields fields={proof.fields} disabled={busy} />
        {notice && <OutcomeNotice notice={notice} />}
        <div className="people-actions">
          <Button type="submit" busy={busy}>Save the rate card</Button>
          <Button kind="secondary" onClick={onClose}>Cancel</Button>
        </div>
      </form>
    </Drawer>
  );
}
