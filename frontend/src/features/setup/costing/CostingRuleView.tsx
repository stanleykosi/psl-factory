'use client';

// /setup/costing-rule: PSL's costing rule from its rate card, in four steps: the rate card, the price-check examples, the two
// confirmations and use for the organisation. Every value shown is the server's; who may do a step is the server's `can`, and a
// refusal is shown as it comes. The rate card and examples are entered by people, never supplied here.
import { Suspense, useState, type ReactNode } from 'react';

import { Button, Callout, Panel, Table, Tag, useToast, Money } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { ProofFields, useProof } from '../ProofFields';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { failureNotice, useSetupWrite } from '../writes';
import { readCostingRule, sendCommand, type CostingRuleRead, type Example } from './api';
import { ExamplesDrawer } from './ExamplesDrawer';
import { fractionToPercent, stepStates, type StepState } from './model';
import { RateCardDrawer } from './RateCardDrawer';

import './costing.css';

export function CostingRulePageView() {
  return (
    <Suspense>
      <ScopedPage workspaceOnly>{({ caseId }) => <CostingBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function CostingBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readCostingRule(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the costing rule" />;
  return <Steps caseId={caseId} read={state.data} refresh={async () => void (await refresh())} />;
}

function Step({ n, title, state, children }: { n: number; title: string; state: StepState; children: ReactNode }) {
  return (
    <Panel head={<span className="costing-head"><span>{n}. {title}</span><Tag tone={state.tone}>{state.label}</Tag></span>} headingLevel={2} className="costing-step">
      {state.waiting && <p className="setup-help">{state.waiting}</p>}
      {children}
    </Panel>
  );
}

function Steps({ caseId, read, refresh }: { caseId: string; read: CostingRuleRead; refresh: () => Promise<void> }) {
  const [editing, setEditing] = useState<'card' | 'examples' | null>(null);
  const states = stepStates(read);
  const { card, rule, examples, can } = read;
  const toast = useToast();
  const done = (message: string) => {
    setEditing(null);
    toast.show(message);
    void refresh();
  };
  return (
    <div className="setup-page costing-page">
      <h2 className="people-title">Costing rule</h2>
      <p className="setup-help">Projects are priced from the roles, days, operational costs and contingency below, then the margins. Each step shows who it waits on.</p>
      {!read.is_home && (
        <Callout kind="warning">
          The organisation’s costing rule is set on its home workspace. You are looking at another workspace, so nothing here is used for the organisation.
        </Callout>
      )}

      <Step n={1} title="Rate card" state={states[0]}>
        {card ? <CardTable card={card} bases={read.contingency_bases} /> : <p className="setup-plain">No rate card has been entered yet.</p>}
        {rule && !rule.has_contingency && (
          <Callout kind="warning">
            {rule.status === 'confirmed'
              ? 'This rate card was confirmed before contingency was added, so its costings have no contingency line. A changed rate card needs PSL’s contingency percentage.'
              : 'This rate card has no contingency, so it can’t be confirmed. Change the rate card and enter PSL’s contingency percentage.'}
          </Callout>
        )}
        {rule && (
          <ul className="costing-people">
            <li>Rule owner: <strong>{rule.owner.name}</strong> as {rule.owner.role}{!rule.owner.appointed && <> · <Tag tone="waiting">Not named for this role yet</Tag></>}</li>
            <li>Price-check owner: <strong>{rule.price_check_owner.name}</strong> as {rule.price_check_owner.role}{!rule.price_check_owner.appointed && <> · <Tag tone="waiting">Not named for this role yet</Tag></>}</li>
          </ul>
        )}
        {can.rate_card && <div><Button kind={card ? 'secondary' : 'primary'} onClick={() => setEditing('card')}>{card ? 'Change the rate card' : 'Enter the rate card'}</Button></div>}
        {card && can.rate_card && <p className="setup-help">A changed rate card needs its price check entered and both confirmations again.</p>}
      </Step>

      <Step n={2} title="Price-check examples" state={states[1]}>
        {examples && examples.items.map((item) => <ExampleTable key={item.key} example={item} />)}
        {rule && can.examples && <div><Button kind={examples ? 'secondary' : 'primary'} onClick={() => setEditing('examples')}>{examples ? 'Change the examples' : 'Enter the examples'}</Button></div>}
      </Step>

      <Step n={3} title="Confirmations" state={states[2]}>
        {rule && (
          <ul className="costing-people">
            <li>
              <span>The rule, confirmed by {rule.owner.name}</span> <Tag tone={rule.status === 'confirmed' ? 'done' : 'waiting'}>{wordFor(rule.status)}</Tag>
            </li>
            {examples && (
              <li>
                <span>The examples, confirmed by {rule.price_check_owner.name}</span> <Tag tone={examples.status === 'confirmed' ? 'done' : 'waiting'}>{wordFor(examples.status)}</Tag>
                {rule.status !== 'confirmed' && examples.status !== 'confirmed' && <span className="setup-help"> · after {rule.owner.name} confirms the rule</span>}
              </li>
            )}
          </ul>
        )}
        {rule && can.rule_review && <ConfirmRow caseId={caseId} read={read} kind="rule_review" onDone={done} />}
        {rule && examples && can.oracle_review && <ConfirmRow caseId={caseId} read={read} kind="oracle_review" onDone={done} />}
      </Step>

      <Step n={4} title="Use for the organisation" state={states[3]}>
        {read.publication.state === 'current' && <p className="setup-plain">New projects in {read.organisation} start with this rule.</p>}
        {can.publish && rule && examples && <Publish caseId={caseId} read={read} ruleId={rule.id} oracleId={examples.id} onDone={done} />}
      </Step>

      {editing === 'card' && <RateCardDrawer caseId={caseId} read={read} onClose={() => setEditing(null)} onDone={done} />}
      {editing === 'examples' && card && rule && <ExamplesDrawer caseId={caseId} read={read} card={card} ruleId={rule.id} onClose={() => setEditing(null)} onDone={done} />}
    </div>
  );
}

const wordFor = (status: 'waiting' | 'confirmed' | 'disputed' | 'withdrawn') => ({ waiting: 'Waiting', confirmed: 'Confirmed', disputed: 'Disputed', withdrawn: 'Withdrawn' })[status];

function contingencyText(card: NonNullable<CostingRuleRead['card']>, bases: CostingRuleRead['contingency_bases']): string {
  if (!card.contingency) return 'Not set in this version';
  const base = bases.find((b) => b.key === card.contingency!.base)?.label ?? 'Resource cost';
  return `${fractionToPercent(card.contingency.rate)}% of ${base.toLowerCase()}`;
}

function CardTable({ card, bases }: { card: NonNullable<CostingRuleRead['card']>; bases: CostingRuleRead['contingency_bases'] }) {
  return (
    <>
      <Table
        caption="Roles and monthly rates"
        columns={[
          { key: 'name', header: 'Role', cell: (r) => r.name },
          { key: 'rate', header: 'Monthly rate', num: true, cell: (r) => <Money value={r.monthly_rate} sign /> },
        ]}
        rows={card.roles}
        rowKey={(r) => r.key}
        empty="No roles."
      />
      <dl className="costing-facts">
        <div><dt>Working days a month</dt><dd>{card.working_days}</dd></div>
        <div><dt>Standard margin</dt><dd>{fractionToPercent(card.margins.standard)}%</dd></div>
        <div><dt>Baseline margin</dt><dd>{fractionToPercent(card.margins.baseline)}%</dd></div>
        <div><dt>Minimum margin (floor)</dt><dd>{fractionToPercent(card.margins.floor)}%</dd></div>
        <div><dt>Contingency</dt><dd>{contingencyText(card, bases)}</dd></div>
        <div><dt>Currency</dt><dd>{card.currency}</dd></div>
      </dl>
    </>
  );
}

function ExampleTable({ example }: { example: Example }) {
  const held = example.actual_status === 'held';
  const title = example.key === 'normal' ? 'Normal example' : 'Example with an unknown value';
  return (
    <section className="costing-example" aria-label={title}>
      <h3 className="costing-example__title">{title} <Tag tone={example.matches ? 'done' : 'person'}>{example.matches ? 'Calculated matches expected' : 'Does not match'}</Tag></h3>
      <p className="setup-help">{example.inputs.filter((i) => i.value !== '0').map((i) => `${i.label}: ${i.value === null ? 'unknown' : i.value}`).join(' · ')}</p>
      <Table
        caption={`${title}: expected and calculated`}
        columns={[
          { key: 'label', header: 'Output', cell: (r) => r.label },
          { key: 'expected', header: 'Expected', num: true, cell: (r) => <Money value={r.expected} sign /> },
          { key: 'actual', header: 'Calculated', num: true, cell: (r) => <Money value={r.actual} sign /> },
        ]}
        rows={example.expected.map((row, i) => ({ key: row.key, label: row.label, expected: row.value, actual: example.actual[i]?.value ?? null }))}
        rowKey={(r) => r.key}
        empty="No outputs."
      />
      {held && <p className="setup-help">Held, not priced: {example.findings.length ? example.findings.join(', ') : 'a value is unknown'}. An unknown value is never counted as zero.</p>}
    </section>
  );
}

function ConfirmRow({ caseId, read, kind, onDone }: { caseId: string; read: CostingRuleRead; kind: 'rule_review' | 'oracle_review'; onDone: (m: string) => void }) {
  const { busy, run } = useSetupWrite();
  const [notice, setNotice] = useState<Notice | null>(null);
  const { rule, examples } = read;
  if (!rule) return null;
  const send = async (verdict: 'confirm' | 'dispute') => {
    setNotice(null);
    const base = { revision: read.revision, rule_id: rule.id, verdict };
    const result = await run(() => sendCommand(caseId, kind === 'rule_review' ? { action: 'rule_review', ...base } : { action: 'oracle_review', ...base, oracle_id: examples!.id }));
    if (!result) return;
    if (result.ok) onDone(verdict === 'confirm' ? (kind === 'rule_review' ? 'You confirmed the rule.' : 'You confirmed the examples.') : 'Your dispute is recorded.');
    else setNotice(failureNotice(result.error));
  };
  return (
    <div className="costing-actions">
      <Button busy={busy} onClick={() => void send('confirm')}>{kind === 'rule_review' ? 'Confirm the rule' : 'Confirm the examples'}</Button>
      <Button kind="secondary" disabled={busy} onClick={() => void send('dispute')}>Dispute</Button>
      {notice && <OutcomeNotice notice={notice} />}
    </div>
  );
}

function Publish({ caseId, read, ruleId, oracleId, onDone }: { caseId: string; read: CostingRuleRead; ruleId: number; oracleId: number; onDone: (m: string) => void }) {
  const proof = useProof(caseId, read.proofs.map((p) => ({ id: p.id, label: `Recorded decision ${p.id} (version ${p.version})` })));
  const { busy, run } = useSetupWrite();
  const [notice, setNotice] = useState<Notice | null>(null);
  const submit = async () => {
    setNotice(null);
    if (!proof.check()) return;
    let revision = read.revision;
    const result = await run(async () => {
      const evidence = await proof.attach(revision, (next) => { revision = next; });
      return sendCommand(caseId, { action: 'publish', revision, rule_id: ruleId, oracle_id: oracleId, evidence_id: evidence });
    });
    if (!result) return;
    if (result.ok) onDone(`New projects in ${read.organisation} now start with this costing rule.`);
    else setNotice(failureNotice(result.error));
  };
  return (
    <form className="costing-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <p className="setup-help">Attach the signed decision to use this rule for the organisation. Projects already running keep the rule they started with.</p>
      <ProofFields fields={proof.fields} disabled={busy} />
      {notice && <OutcomeNotice notice={notice} />}
      <div><Button type="submit" busy={busy}>Use for the organisation</Button></div>
    </form>
  );
}
