'use client';

// /setup/rules/finance (design engineer, 18 Dec 2026): every Finance rule the Finance lines need, on the organisation's own workspace, in
// the hub's words: Ledger sources, Management accounts (the account maps), Income schedules, then the other Finance rules. Each says Set,
// Not set or PSL to confirm, its version and who set it. The Finance Lead (or an administrator) changes them here; everyone else reads them.
// Every value, every choice and every permission is the server's (apps/finance/books_rules.py); nothing here fills in a business value.
import { Suspense, useEffect, useState, type ReactNode } from 'react';

import { Breadcrumb, Button, Callout, Disclosure, formatDayTime, PageGate, PageTitle, Panel, Select, Table, Tag, TextArea, TextField, useToastWhen, type TagTone } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { RuleValue, versionLabel } from '../RulesView';
import { inArea } from '../rules';
import { ScopedPage } from '../SetupScope';
import { SetupGate, useKeptQuery, useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { useSetupRules } from '../useSetupRules';
import { failureNotice, useSetupWrite } from '../writes';
import { draftMaps, readFinanceRules, saveFinanceRule, type DraftRow, type FinanceRuleSave, type FinanceRulesRead, type Treatment } from './api';

import './finance-rules.css';

type Read = FinanceRulesRead;
type Stamp = Pick<Read['ledger'], 'status' | 'why' | 'version' | 'set_by' | 'set_at' | 'title' | 'anchor'>;
type Done = (read: Read, text: string) => void;
type LedgerSave = Extract<FinanceRuleSave, { rule: 'ledger' }>;

const STATUS: Record<Stamp['status'], [TagTone, string]> = { set: ['done', 'Set'], not_set: ['neutral', 'Not set'], confirm: ['waiting', 'PSL to confirm'] };
export const NOT_SET = 'Not set · PSL to confirm';

export const monthName = (period: string) =>
  new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${period}-01T00:00:00Z`));

export function FinanceRulesPageView() {
  return (
    <SetupGate>
      <PageGate>
        <Suspense>
          <ScopedPage home>{({ caseId }) => <Body caseId={caseId} />}</ScopedPage>
        </Suspense>
      </PageGate>
    </SetupGate>
  );
}

function Body({ caseId }: { caseId: string }) {
  const { state, retry, set } = useRead(() => readFinanceRules(caseId));
  const [message, setMessage] = useState<string | null>(null);
  useToastWhen(message);
  useSetupPhoneBack('RULES');
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  const ready = state.status === 'ready';
  // A link from the monthly hub names the section (#ledger-sources): open on it once the read has drawn it.
  useEffect(() => {
    if (!ready || !window.location.hash) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: 'start' });
  }, [ready]);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the Finance rules" />;
  const done: Done = (read, text) => {
    set({ status: 'ready', data: read });
    setMessage(null);
    setMessage(text);
  };
  return <Page caseId={caseId} read={state.data} done={done} />;
}

function Page({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const query = useKeptQuery();
  return (
    <div className="setup-page fr-page">
      <Breadcrumb items={[{ label: 'SETUP', href: `/setup${query}` }, { label: 'RULES', href: `/setup/rules${query}` }]} current="FINANCE" />
      <PageTitle size={32} phoneSize={20}>Finance rules</PageTitle>
      <p className="psl-hint setup-lead">
        Every value the Finance lines need before Chidi can start them from the books. Each is PSL’s decision; Chidi never guesses one. Saving makes a new version and keeps the earlier ones.
      </p>
      {read.set_note && <Callout kind="info">{read.set_note}</Callout>}
      <LedgerSection caseId={caseId} read={read} done={done} />
      <MapsSection caseId={caseId} read={read} done={done} />
      <IncomeSection caseId={caseId} read={read} done={done} />
      <OtherRules caseId={caseId} />
    </div>
  );
}

function Section({ stamp, children }: { stamp: Stamp; children: ReactNode }) {
  const [tone, label] = STATUS[stamp.status];
  return (
    <Panel id={stamp.anchor} headingLevel={2} className="fr-section" bodyClassName="fr-body"
      head={<span className="fr-head"><span>{stamp.title}</span><Tag tone={tone}>{label}</Tag></span>}>
      {stamp.why && <Callout kind="warning">{stamp.why}</Callout>}
      {children}
      <p className="setup-help">
        {stamp.version !== null ? `Version ${stamp.version}${stamp.set_by ? ` · set by ${stamp.set_by}` : ''}${stamp.set_at ? ` on ${formatDayTime(stamp.set_at)}` : ''}.` : 'Not set yet.'}
      </p>
    </Panel>
  );
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="fr-facts">
      {rows.map(([term, value]) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The accounting system's name as the read gives it (the connection), never written here. */
const booksName = (read: Read) => read.connection?.provider ?? 'the accounting system';

const notSet = (value: string | null | undefined) => value ?? <span className="fr-notset">{NOT_SET}</span>;

function useSave(caseId: string, done: Done) {
  const { busy, run } = useSetupWrite();
  const [notice, setNotice] = useState<Notice | null>(null);
  const send = async (body: FinanceRuleSave, text: string) => {
    setNotice(null);
    const result = await run(() => saveFinanceRule(caseId, body));
    if (!result) return false;
    if (!result.ok) {
      setNotice(failureNotice(result.error));
      return false;
    }
    done(result.value, text);
    return true;
  };
  return { busy, notice, send };
}

// --- Ledger sources ---------------------------------------------------------------------------------------------------------------------

const NEW_TREATMENT = 'new';

function LedgerSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const ledger = read.ledger;
  const live = read.connection;
  const books = booksName(read);
  const age = ledger.ages.find((a) => a.seconds === ledger.max_age_seconds)?.label;
  return (
    <Section stamp={ledger}>
      <p className="setup-help">The ledger checks compare what Chidi read from {books} with the postings of one {books} user, under one Finance treatment.</p>
      <Facts rows={[
        ['Provider', live ? `${live.provider}, read only` : 'No accounting system is connected'],
        ['Company', live ? `${live.company ?? 'The connected company'} · ${books} company ${live.realm}` : 'Connect it in Setup › Accounting connection'],
        [`The ${books} user whose postings are checked`, notSet(ledger.user)],
        ['The Finance treatment', notSet(ledger.treatment?.title || (ledger.treatment ? `Record ${ledger.treatment.id}` : null))],
        ['How long a confirmed check stays current', notSet(age)],
      ]} />
      {read.can_set && (live ? (
        <Disclosure summary="Change the ledger check rules" defaultOpen={ledger.status !== 'set'}>
          <LedgerForm caseId={caseId} read={read} done={done} />
        </Disclosure>
      ) : <Callout kind="warning">Connect the accounting system in Setup › Accounting connection first. The rules name the connected company.</Callout>)}
    </Section>
  );
}

function LedgerForm({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const ledger = read.ledger;
  const [user, setUser] = useState(ledger.user ?? '');
  const [treatment, setTreatment] = useState(ledger.treatment ? String(ledger.treatment.id) : '');
  const [text, setText] = useState('');
  const [age, setAge] = useState(ledger.max_age_seconds ? String(ledger.max_age_seconds) : '');
  const { busy, notice, send } = useSave(caseId, done);
  const books = booksName(read);
  const describing = treatment === NEW_TREATMENT;
  const options = [
    ...ledger.treatments.map((t) => ({ value: String(t.id), label: t.title || `Record ${t.id}`, hint: `Added by ${t.by ?? 'someone'}, ${formatDayTime(t.at)}` })),
    { value: NEW_TREATMENT, label: 'Describe a new treatment' },
  ];
  const reason = !user.trim() ? `Enter the ${books} user first.` : !treatment || (describing && !text.trim()) ? 'Choose or describe the Finance treatment first.'
    : !age ? 'Choose how long a check stays current first.' : undefined;
  const submit = () => void send({
    rule: 'ledger', version: ledger.version, user: user.trim(), treatment: describing ? null : Number(treatment),
    treatment_text: describing ? text.trim() : null, max_age_seconds: Number(age) as LedgerSave['max_age_seconds'],
  }, 'Ledger check rules saved.');
  return (
    <form className="fr-form" noValidate onSubmit={(e) => { e.preventDefault(); if (!reason) submit(); }}>
      {ledger.users.length > 0 ? (
        <Select label={`The ${books} user whose postings are checked`} placeholder="Not set" options={ledger.users.map((u) => ({ value: u, label: u }))} value={user || undefined} onChange={setUser} disabled={busy} />
      ) : (
        <TextField label={`The ${books} user whose postings are checked`} hint={`As ${books} names them (letters, digits and . _ : -). PSL decides this; Chidi never fills it in.`} value={user} maxLength={100} disabled={busy} onChange={(e) => setUser(e.target.value)} />
      )}
      <Select label="The Finance treatment" hint="The record of how Finance treats these postings." placeholder="Not set" options={options} value={treatment || undefined} onChange={setTreatment} disabled={busy} />
      {describing && <TextArea label="Describe the Finance treatment" hint="Saved as a Finance record on the organisation’s workspace, with your name and the time." value={text} limit={4000} disabled={busy} onChange={(e) => setText(e.target.value)} />}
      <Select label="How long a confirmed check stays current" placeholder="Not set" options={ledger.ages.map((a) => ({ value: String(a.seconds), label: a.label }))} value={age || undefined} onChange={setAge} disabled={busy} />
      {notice && <OutcomeNotice notice={notice} />}
      <div className="fr-actions"><Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save the ledger check rules</Button></div>
    </form>
  );
}

// --- Management accounts (account maps) -------------------------------------------------------------------------------------------------

type Row = { account: string; name: string; detail: string; line: string; unit: string; why: string | null };

const COMPANY = 'company';
/** One choice holds the treatment and the unit: '' not set, 'company', 'unit:{name}' or 'pool:{key}'. */
const unitChoice = (treatment: Treatment | null, unit: string | null, pool?: string | null) =>
  treatment === 'company' ? COMPANY : treatment === 'direct' && unit ? `unit:${unit}` : treatment === 'pool' && pool ? `pool:${pool}` : '';
const mapped = (row: Row) => !!row.line && !!row.unit;

function fromDraft(row: DraftRow): Row {
  const detail = [row.number, row.type].filter(Boolean).join(' · ');
  return { account: row.account, name: row.name, detail, line: row.line ?? '', unit: unitChoice(row.treatment, row.unit, row.pool), why: row.why };
}

function fromMaps(read: Read): Row[] {
  return read.maps.rows.map((m) => ({ account: m.account, name: m.name ?? m.account, detail: m.name ? m.account : '', line: m.line, unit: unitChoice(m.treatment, m.unit, m.pool), why: null }));
}

function toSave(row: Row) {
  const [kind, value] = row.unit === COMPANY ? ['company', null] : row.unit.startsWith('unit:') ? ['direct', row.unit.slice(5)] : row.unit.startsWith('pool:') ? ['pool', row.unit.slice(5)] : [null, null];
  return { account: row.account, line: row.line || null, treatment: (row.line ? kind : null) as Treatment | null, unit: kind === 'direct' ? value : null, pool: kind === 'pool' ? value : null };
}

function MapsSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const maps = read.maps;
  const label = (key: string) => maps.lines.find((l) => l.key === key)?.label ?? key;
  return (
    <Section stamp={maps}>
      <p className="setup-help">Which report line and business unit each {booksName(read)} account belongs to. The maps name one month at a time; use them again for the next month below.</p>
      <Facts rows={[
        ['Month', notSet(maps.period ? monthName(maps.period) : null)],
        ['Company', notSet(maps.company)],
        ['Accounts mapped', maps.rows.length ? `${maps.rows.length} of at most ${maps.max}` : notSet(null)],
      ]} />
      {maps.rows.length > 0 && (
        <Disclosure look="link" summary={`See the ${maps.rows.length} mapped accounts`} openSummary="Hide the mapped accounts">
          <Table caption="The account maps in force" className="fr-table" rows={maps.rows} rowKey={(r) => r.account} empty="No accounts are mapped."
            columns={[
              { key: 'account', header: 'ACCOUNT', cell: (r) => r.name ?? r.account },
              { key: 'line', header: 'REPORT LINE', cell: (r) => label(r.line) },
              { key: 'unit', header: 'BUSINESS UNIT', cell: (r) => (r.treatment === 'company' ? 'Whole company' : r.treatment === 'pool' ? `Shared: ${r.pool}` : r.unit) },
            ]} />
        </Disclosure>
      )}
      {read.can_set && <CarryForward caseId={caseId} read={read} done={done} />}
      {read.can_set && (
        <Disclosure summary="Change the account maps" defaultOpen={maps.status !== 'set'}>
          <MapsEditor caseId={caseId} read={read} done={done} />
        </Disclosure>
      )}
    </Section>
  );
}

function CarryForward({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const maps = read.maps;
  const [period, setPeriod] = useState(maps.carry_to[0] ?? '');
  const { busy, notice, send } = useSave(caseId, done);
  if (maps.status !== 'set' || !maps.period || maps.carry_to.length === 0) return null;
  const month = period ? monthName(period) : '';
  return (
    <div className="fr-carry">
      <Select label="Use the confirmed maps for" placeholder="Choose a month" options={maps.carry_to.map((p) => ({ value: p, label: monthName(p) }))} value={period || undefined} onChange={setPeriod} disabled={busy} />
      <Button kind="secondary" busy={busy} disabled={!period} reason={!period ? 'Choose a month first.' : undefined}
        onClick={() => void send({ rule: 'carry', version: maps.version, period }, `Account maps in use for ${month}.`)}>
        {period ? `Use these maps for ${month}` : 'Use these maps'}
      </Button>
      <p className="setup-help">Makes a new version of the maps, and of the income detail rules, for {month || 'that month'} from version {maps.version}. Nothing is entered again.</p>
      {notice && <OutcomeNotice notice={notice} />}
    </div>
  );
}

function MapsEditor({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const maps = read.maps;
  const [period, setPeriod] = useState(maps.period ?? maps.months[0] ?? '');
  const [rows, setRows] = useState<Row[]>(() => fromMaps(read));
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [bulk, setBulk] = useState('');
  const drafting = useSetupWrite();
  const [draftNotice, setDraftNotice] = useState<Notice | null>(null);
  const { busy, notice, send } = useSave(caseId, done);
  const months = [...new Set([...(maps.period ? [maps.period] : []), ...maps.months])];
  const unitOptions = [
    { value: '', label: 'Not set' },
    { value: COMPANY, label: 'Whole company' },
    ...maps.units.map((u) => ({ value: `unit:${u}`, label: u })),
    ...[...new Set(rows.filter((r) => r.unit.startsWith('pool:')).map((r) => r.unit))].map((v) => ({ value: v, label: `Shared: ${v.slice(5)}` })),
  ];
  const lineOptions = [{ value: '', label: 'Unmapped' }, ...maps.lines.map((l) => ({ value: l.key, label: l.label }))];
  const count = rows.filter(mapped).length;
  const edit = (account: string, patch: Partial<Row>) => setRows((current) => current.map((r) => (r.account === account ? { ...r, ...patch } : r)));

  const draft = async () => {
    setDraftNotice(null);
    const result = await drafting.run(() => draftMaps(caseId, period));
    if (!result) return;
    if (!result.ok) return setDraftNotice(failureNotice(result.error));
    setRows(result.value.rows.map(fromDraft));
    setOpen(new Set());
  };
  const reason = !period ? 'Choose the month first.' : count === 0 ? 'Map at least one account to a report line and a business unit.'
    : count > maps.max ? `At most ${maps.max} accounts can be mapped in one version.` : undefined;
  const why = (row: Row) => (
    row.why ? <Button kind="text" aria-expanded={open.has(row.account)} aria-label={`Why? ${row.name}`}
      onClick={() => setOpen((current) => { const next = new Set(current); if (next.has(row.account)) next.delete(row.account); else next.add(row.account); return next; })}>Why?</Button> : null
  );
  return (
    <div className="fr-form">
      <div className="fr-draftbar">
        {months.length > 0 ? (
          <Select label="Month" placeholder="Choose a month" options={months.map((p) => ({ value: p, label: monthName(p) }))} value={period || undefined} onChange={setPeriod} disabled={busy || drafting.busy} />
        ) : <p className="setup-help">{maps.period ? `Month: ${monthName(maps.period)}` : 'Chidi has not read the books for any month yet. Prepare a report on the monthly reports page first.'}</p>}
        <Button kind="secondary" busy={drafting.busy} busyLabel="Drafting…" onClick={() => void draft()}
          disabled={!maps.can_draft || !period} reason={!maps.can_draft ? 'Only the Finance Lead reads the books.' : !period ? 'Choose the month first.' : undefined}>
          Draft from {booksName(read)}
        </Button>
      </div>
      <p className="setup-help">Chidi proposes a line only where the account’s {booksName(read)} type (or its type and name) makes it clear, and a business unit only where the name names one. The rest stays unmapped for you to choose. Nothing is saved until you save.</p>
      {draftNotice && <OutcomeNotice notice={draftNotice} />}
      {rows.length > 0 && (
        <>
          <div className="fr-bulk">
            <Select label="Business unit for mapped rows without one" placeholder="Choose" options={unitOptions.filter((o) => o.value)} value={bulk || undefined} onChange={setBulk} disabled={busy} />
            <Button kind="secondary" disabled={!bulk || busy} reason={!bulk ? 'Choose a business unit first.' : undefined}
              onClick={() => setRows((current) => current.map((r) => (r.line && !r.unit ? { ...r, unit: bulk } : r)))}>Apply to those rows</Button>
          </div>
          <Table caption="Account maps to save" className="fr-table fr-edit" rows={rows} rowKey={(r) => r.account} empty="No accounts."
            expanded={(r) => (open.has(r.account) && r.why ? <p className="fr-why"><strong>Chidi · why this line.</strong> {r.why}</p> : null)}
            columns={[
              { key: 'account', header: 'ACCOUNT', cell: (r) => <span className="fr-account"><strong>{r.name}</strong>{r.detail && <small>{r.detail}</small>}{!mapped(r) && <Tag tone="waiting">Unmapped · Finance to choose</Tag>}</span> },
              { key: 'line', header: 'REPORT LINE', cell: (r) => <Select label={`Report line for ${r.name}`} hideLabel placeholder="Unmapped" options={lineOptions} value={r.line} onChange={(v) => edit(r.account, { line: v })} disabled={busy} /> },
              { key: 'unit', header: 'BUSINESS UNIT', cell: (r) => <Select label={`Business unit for ${r.name}`} hideLabel placeholder="Not set" options={unitOptions} value={r.unit} onChange={(v) => edit(r.account, { unit: v })} disabled={busy} /> },
              { key: 'why', header: 'Why?', hideHeader: true, cell: why },
            ]} />
        </>
      )}
      <p className="setup-help">{count} of {rows.length} accounts mapped (at most {maps.max} in one version). Unmapped accounts stay unmapped in the month’s mapping, and Finance confirms them there.</p>
      {notice && <OutcomeNotice notice={notice} />}
      <div className="fr-actions">
        <Button busy={busy} disabled={!!reason} reason={reason}
          onClick={() => void send({ rule: 'maps', version: maps.version, period, rows: rows.map(toSave) }, `Account maps for ${monthName(period)} saved.`)}>
          {period ? `Save the maps for ${monthName(period)}` : 'Save the maps'}
        </Button>
      </div>
    </div>
  );
}

// --- Income schedules -------------------------------------------------------------------------------------------------------------------

function IncomeSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const income = read.income;
  const [line, setLine] = useState(income.report_line ?? '');
  const { busy, notice, send } = useSave(caseId, done);
  const reason = income.lines.length === 0 ? 'Set the account maps first: the income detail explains one of their lines.' : !line ? 'Choose the report line first.' : undefined;
  return (
    <Section stamp={income}>
      <p className="setup-help">Which report line the month’s income detail explains. The month, company, currency and units follow the account maps and the books.</p>
      <Facts rows={[
        ['Month', notSet(income.period ? monthName(income.period) : null)],
        ['Company', notSet(read.maps.company)],
        ['Currency', `Naira (NGN), as ${booksName(read)} gives the books`],
        ['Units', `As ${booksName(read)} gives them: no conversion`],
        ['The report line the income detail explains', notSet(income.line_label)],
      ]} />
      {read.can_set && (
        <form className="fr-form fr-inline" noValidate onSubmit={(e) => { e.preventDefault(); if (!reason) void send({ rule: 'income', version: income.version, report_line: line }, 'Income detail rules saved.'); }}>
          <Select label="The report line the income detail explains" placeholder="Not set" options={income.lines.map((l) => ({ value: l.key, label: l.label }))} value={line || undefined} onChange={setLine} disabled={busy || income.lines.length === 0} />
          <Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save the income detail rules</Button>
          {notice && <OutcomeNotice notice={notice} />}
        </form>
      )}
    </Section>
  );
}

// --- The other Finance rules (short payments, invoice payment terms) --------------------------------------------------------------------

function OtherRules({ caseId }: { caseId: string }) {
  const { state, names } = useSetupRules(caseId);
  if (state.status !== 'ready') return null;
  const rows = inArea(state.data.items, 'finance');
  if (rows.length === 0) return null;
  return (
    <Panel headingLevel={2} className="fr-section" head={<span className="fr-head"><span>Other Finance rules</span></span>}>
      <Table caption="Other Finance rules and their current values" className="setup-deliverytable" rows={rows} rowKey={(row) => row.component} empty="No rules to show."
        columns={[
          { key: 'rule', header: 'RULE', cell: (row) => row.label },
          { key: 'value', header: 'VALUE', cell: (row) => <RuleValue item={row} names={names} /> },
          { key: 'version', header: 'VERSION', cell: (row) => <span className="setup-version">{versionLabel(row)}</span> },
        ]} />
    </Panel>
  );
}
