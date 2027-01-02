'use client';

// /setup/rules/finance (design engineer, 18 Dec 2026): every Finance rule the Finance lines need, on the organisation's own workspace, in
// the hub's words: Ledger sources, Management accounts (the account maps), Income schedules, then the other Finance rules. Each says Set,
// Not set or PSL to confirm, its version and who set it. The Finance Lead (or an administrator) changes them here; everyone else reads them.
// Every value, every choice and every permission is the server's (apps/finance/books_rules.py); nothing here fills in a business value.
import { Suspense, useEffect, useState, type ReactNode } from 'react';

import { Button, Callout, Disclosure, formatDayTime, Panel, Segmented, Select, Table, Tag, TextArea, TextField, useGateOpen, usePagedRows, usePageSize, useToastWhen, type TagTone } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { RuleValue, versionLabel } from '../RulesView';
import { inArea } from '../rules';
import { ScopedPage } from '../SetupScope';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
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

/** The body of the Finance rules tab: the Setup frame around the tabs draws the gate, the title and the tab row. */
export function FinanceRulesPageView() {
  return (
    <Suspense>
      <ScopedPage home>{({ caseId }) => <Body caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function Body({ caseId }: { caseId: string }) {
  const { state, retry, set } = useRead(() => readFinanceRules(caseId));
  // Start reading Other Finance rules in parallel with Finance rules instead of waiting for Page to mount.
  const otherRules = useSetupRules(caseId);
  const [message, setMessage] = useState<string | null>(null);
  useToastWhen(message);
  useSetupPhoneBack('RULES');
  // a failed read closes the Setup frame too: title and tabs never sit over a read this person lost (INV-ACCESS)
  useSetupRead(state.status);
  const shown = useGateOpen() && state.status === 'ready';
  // A link from the monthly hub names the section (#ledger-sources): open on it once it is on screen, as a hidden page can't scroll.
  useEffect(() => {
    if (!shown || !window.location.hash) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: 'start' });
  }, [shown]);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the Finance rules" />;
  const done: Done = (read, text) => {
    set({ status: 'ready', data: read });
    setMessage(null);
    setMessage(text);
  };
  return <Page key={caseId} caseId={caseId} read={state.data} done={done} otherRules={otherRules} />;
}

function Page({ caseId, read, done, otherRules }: { caseId: string; read: Read; done: Done; otherRules: ReturnType<typeof useSetupRules> }) {
  return (
    <div className="setup-page fr-page">
      <p className="psl-hint setup-lead">
        Every value the Finance lines need before Chidi can start them from the books. Each is PSL’s decision; Chidi never guesses one. Saving makes a new version and keeps the earlier ones.
      </p>
      {read.set_note && <Callout kind="info">{read.set_note}</Callout>}
      <ReviewersSection key={JSON.stringify([read.reviewers.lead_user_ids, read.reviewers.rows])} caseId={caseId} read={read} done={done} />
      <LedgerSection caseId={caseId} read={read} done={done} />
      <MapsSection caseId={caseId} read={read} done={done} />
      <Draft editor={IncomeSection} version={r => r.income.version} caseId={caseId} read={read} done={done} />
      <PoolsSection caseId={caseId} read={read} done={done} />
      <OtherRules otherRules={otherRules} />
    </div>
  );
}

/** `typed`: the editor says it holds something entered and not saved yet. */
type EditorProps = { caseId: string; read: Read; done: Done; typed?: () => void };

// A write returns all sections. The editor that saved, and any editor with nothing
// entered, takes the new version. Entries not saved stay visible until explicitly reset.
function Draft({ editor: Editor, version, caseId, read, done }: EditorProps & {
  editor: React.ComponentType<EditorProps>; version: (read: Read) => number | null;
}) {
  const [origin, setOrigin] = useState(read);
  const [entered, setEntered] = useState(false);
  const newer = version(origin) !== version(read);
  if (newer && !entered) setOrigin(read);
  const changed = newer && entered;
  const load = (next: Read) => {
    setEntered(false);
    setOrigin(next);
  };
  const saved: Done = (next, message) => {
    load(next);
    done(next, message);
  };
  return <>
    {changed && <Callout kind="warning">
      This setting changed while you were editing. Check your draft against the latest values before saving.
      <Button kind="link" onClick={() => load(read)}>Discard this draft and load the latest values</Button>
    </Callout>}
    <fieldset disabled={changed} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      <Editor key={String(version(origin))} caseId={caseId} read={changed ? origin : read} done={saved} typed={() => setEntered(true)} />
    </fieldset>
  </>;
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

/** Who reviews each piece of Finance work. The Admin names the Finance Lead for every review with no rule in one press; rules in force are
 * never changed here. */
function ReviewersSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const who = read.reviewers;
  const missing = who.rows.filter((r) => !r.set).map((r) => r.key);
  const [confirming, setConfirming] = useState(false);
  const { busy, notice, send } = useSave(caseId, done);
  const lead = who.lead.join(', ');
  return (
    <Panel id={who.anchor} headingLevel={2} className="fr-section" bodyClassName="fr-body"
      head={<span className="fr-head"><span>{who.title}</span><Tag tone={missing.length ? 'neutral' : 'done'}>{missing.length ? 'Not set' : 'Set'}</Tag></span>}>
      <Facts rows={who.rows.map((r) => [r.label, r.set ? r.who.join(', ') : <span key={r.key} className="fr-notset">{r.who.length ? `${r.who.join(', ')} · Some reviews still need a reviewer` : 'No one is named'}</span>])} />
      {who.note && <p className="setup-help">{who.note}</p>}
      {who.can_set && !confirming && <Button onClick={() => setConfirming(true)}>Name the Finance Lead for all missing</Button>}
      {who.can_set && confirming && (
        <div className="fr-form fr-inline">
          <p className="setup-help">{lead} will review {missing.length === 1 ? 'this' : `these ${missing.length}`}, their own work included.</p>
          <Button busy={busy} onClick={() => void send({ rule: 'reviewers', missing, expected_lead_ids: who.lead_user_ids }, 'Reviewers set.')}>Confirm</Button>
          <Button kind="secondary" disabled={busy} onClick={() => setConfirming(false)}>Cancel</Button>
        </div>
      )}
      {notice && <OutcomeNotice notice={notice} />}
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
export const AGE_SUGGESTION = 'Our suggestion: one check covers a month. PSL can change it.';

function LedgerSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const ledger = read.ledger;
  const live = read.connection;
  const books = booksName(read);
  const age = ledger.ages.find((a) => a.seconds === ledger.max_age_seconds)?.label;
  return (
    <Section stamp={ledger}>
      <p className="setup-help">The ledger checks compare what Chidi read from {books} with its postings, under PSL’s Finance treatment. Only Finance posts in {books}, so every posting is checked. The treatment is chosen once and kept for every month.</p>
      <Facts rows={[
        ['Provider', live ? `${live.provider}, read only` : 'No accounting system is connected'],
        ['Postings checked', ledger.posted_by ?? notSet(null)],
        ['The Finance treatment', notSet(ledger.treatment?.title || (ledger.treatment ? `Record ${ledger.treatment.id}` : null))],
        ['How old a reading may be when you approve it', notSet(age)],
      ]} />
      {read.can_set && (live ? (
        <Disclosure lazy summary="Change the ledger check rules" defaultOpen={ledger.status !== 'set'}>
          <Draft editor={LedgerForm} version={r => r.ledger.version} caseId={caseId} read={read} done={done} />
        </Disclosure>
      ) : <Callout kind="warning">Connect the accounting system in Setup › Accounting connection first. The rules use the connected books.</Callout>)}
    </Section>
  );
}

function LedgerForm({ caseId, read, done, typed }: EditorProps) {
  const ledger = read.ledger;
  const [treatment, setTreatment] = useState(ledger.treatment ? String(ledger.treatment.id) : '');
  const [text, setText] = useState('');
  // Not set yet: the form starts on our suggestion (31 days), which is saved only when Finance saves.
  const [age, setAge] = useState(String(ledger.max_age_seconds ?? ledger.suggested_max_age_seconds));
  const { busy, notice, send } = useSave(caseId, done);
  const describing = treatment === NEW_TREATMENT;
  const options = [
    ...ledger.treatments.map((t) => ({ value: String(t.id), label: t.title || `Record ${t.id}`, hint: `Added by ${t.by ?? 'someone'}, ${formatDayTime(t.at)}` })),
    { value: NEW_TREATMENT, label: 'Describe a new treatment' },
  ];
  const reason = !treatment || (describing && !text.trim()) ? 'Choose or describe the Finance treatment first.'
    : !age ? 'Choose how old a reading may be first.' : undefined;
  const submit = () => void send({
    rule: 'ledger', version: ledger.version, treatment: describing ? null : Number(treatment),
    treatment_text: describing ? text.trim() : null, max_age_seconds: Number(age) as LedgerSave['max_age_seconds'],
  }, 'Ledger check rules saved.');
  return (
    <form className="fr-form" noValidate onSubmit={(e) => { e.preventDefault(); if (!reason) submit(); }}>
      <Select label="The Finance treatment" hint="PSL’s booking guide: how Finance books these postings. Chosen once, it is kept for every month." placeholder="Not set" options={options} value={treatment || undefined} onChange={(v) => { typed?.(); setTreatment(v); }} disabled={busy} />
      {describing && <TextArea label="Describe the Finance treatment" hint="Saved as a Finance record on the organisation’s workspace, with your name and the time." value={text} limit={4000} disabled={busy} onChange={(e) => { typed?.(); setText(e.target.value); }} />}
      <Select label="How old a reading may be when you approve it" placeholder="Not set" options={ledger.ages.map((a) => ({ value: String(a.seconds), label: a.label }))} value={age || undefined} onChange={(v) => { typed?.(); setAge(v); }} disabled={busy}
        hint={ledger.max_age_seconds === null && age === String(ledger.suggested_max_age_seconds) ? AGE_SUGGESTION : undefined} />
      {notice && <OutcomeNotice notice={notice} />}
      <div className="fr-actions"><Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save the ledger check rules</Button></div>
    </form>
  );
}

// --- Management accounts (account maps) -------------------------------------------------------------------------------------------------

/** `unit` is Finance's choice; `suggested` is Chidi's (same encoding), applied only when Finance accepts the suggestions. */
type Row = { account: string; name: string; detail: string; line: string; unit: string; suggested: string; why: string | null };
/** Whether a report line's accounts need a business unit (the server's: income and costs do; the balance sheet is company-wide). */
type NeedsUnit = (line: string) => boolean;

export const COMPANY_WIDE = 'Company-wide';
export const COMPANY_LEVEL = 'Company level';
const COMPANY = 'company';
/** One choice holds the treatment and the unit of an income or cost account: '' not set, 'unit:{name}', 'pool:{key}' or 'company' (the
 * company level, below unit profit). A balance-sheet account has none: its line makes it company-wide. */
const unitChoice = (treatment: Treatment | null | undefined, unit: string | null | undefined, pool?: string | null) =>
  treatment === 'company' ? COMPANY : treatment === 'direct' && unit ? `unit:${unit}` : treatment === 'pool' && pool ? `pool:${pool}` : '';
/** A balance-sheet row keeps no choice of its own, so a line changed later never carries one in. */
const choiceFor = (line: string, needs: NeedsUnit, choice: string) => (line && !needs(line) ? '' : choice);
const mapped = (row: Row, needs: NeedsUnit) => !!row.line && (!needs(row.line) || !!row.unit);
const waiting = (row: Row, needs: NeedsUnit) => !!row.line && needs(row.line) && !row.unit;
const accounts = (n: number) => `${n} income and cost account${n === 1 ? '' : 's'}`;

function fromDraft(row: DraftRow, needs: NeedsUnit): Row {
  const detail = [row.number, row.type].filter(Boolean).join(' · ');
  const line = row.line ?? '';
  return { account: row.account, name: row.name, detail, line, unit: choiceFor(line, needs, unitChoice(row.treatment, row.unit, row.pool)),
    suggested: row.suggestion ? unitChoice(row.suggestion.treatment, row.suggestion.unit, row.suggestion.pool) : '', why: row.why };
}

function fromMaps(read: Read, needs: NeedsUnit): Row[] {
  return read.maps.rows.map((m) => ({ account: m.account, name: m.name ?? m.account, detail: m.name ? m.account : '', line: m.line,
    unit: choiceFor(m.line, needs, unitChoice(m.treatment, m.unit, m.pool)), suggested: '', why: null }));
}

function toSave(row: Row, needs: NeedsUnit) {
  if (row.line && !needs(row.line)) return { account: row.account, line: row.line, treatment: 'company' as Treatment, unit: null, pool: null };
  const [kind, value] = row.unit === COMPANY ? ['company', null] : row.unit.startsWith('unit:') ? ['direct', row.unit.slice(5)]
    : row.unit.startsWith('pool:') ? ['pool', row.unit.slice(5)] : [null, null];
  return { account: row.account, line: row.line || null, treatment: (row.line ? kind : null) as Treatment | null, unit: kind === 'direct' ? value : null, pool: kind === 'pool' ? value : null };
}

/** A pool's name as Setup gives it ('Shared costs'), else its key. */
const poolName = (read: Read, key: string) => read.maps.pools.find((p) => p.key === key)?.label ?? `Shared: ${key}`;

const needsUnit = (read: Read): NeedsUnit => (line) => read.maps.lines.find((l) => l.key === line)?.needs_unit ?? true;

function MappedAccountsTable({ read }: { read: Read }) {
  const maps = read.maps;
  const label = (key: string) => maps.lines.find((l) => l.key === key)?.label ?? key;
  const needs = needsUnit(read);
  const [size, setSize] = usePageSize(20);
  const paged = usePagedRows({ items: maps.rows, next: false, busy: false, loadMore: () => {}, size, onSize: setSize });
  return (
    <Table caption="The account maps in force" className="fr-table" rows={paged.rows} rowKey={(r) => r.account} empty="No accounts are mapped."
      paging={maps.rows.length > 10 ? paged.paging : undefined}
      columns={[
        { key: 'account', header: 'ACCOUNT', cell: (r) => r.name ?? r.account },
        { key: 'line', header: 'REPORT LINE', cell: (r) => label(r.line) },
        { key: 'unit', header: 'BUSINESS UNIT', cell: (r) => (r.treatment === 'company' ? (needs(r.line) ? COMPANY_LEVEL : COMPANY_WIDE)
          : r.treatment === 'pool' && r.pool ? poolName(read, r.pool) : r.unit) },
      ]} />
  );
}

function MapsSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const maps = read.maps;
  return (
    <Section stamp={maps}>
      <p className="setup-help">Which report line each {booksName(read)} account belongs to, and the business unit, shared pool or company level of each income and cost account. Balance-sheet accounts (assets, liabilities, equity) are company-wide. The maps name one month at a time; use them again for the next month below.</p>
      <Facts rows={[
        ['Month', notSet(maps.period ? monthName(maps.period) : null)],
        ['Accounts mapped', maps.rows.length ? `${maps.rows.length} of at most ${maps.max}` : notSet(null)],
      ]} />
      {maps.rows.length > 0 && (
        <Disclosure lazy look="link" summary={`See the ${maps.rows.length} mapped accounts`} openSummary="Hide the mapped accounts">
          <MappedAccountsTable read={read} />
        </Disclosure>
      )}
      {read.can_set && <Draft editor={CarryForward} version={r => r.maps.version} caseId={caseId} read={read} done={done} />}
      <Draft editor={ReportChecks} version={r => r.maps.controls.version} caseId={caseId} read={read} done={done} />
      {read.can_set && (
        <Disclosure lazy summary="Change the account maps" defaultOpen={maps.status !== 'set'}>
          <Draft editor={MapsEditor} version={r => r.maps.version} caseId={caseId} read={read} done={done} />
        </Disclosure>
      )}
    </Section>
  );
}

/** PSL's check on the month's source total: whether one is required and how big a difference is allowed. Shown as not set until Finance enters it. */
function ReportChecks({ caseId, read, done, typed }: EditorProps) {
  const controls = read.maps.controls;
  const [required, setRequired] = useState<string>(controls.require_source_total === null ? '' : controls.require_source_total ? 'yes' : 'no');
  const [tolerance, setTolerance] = useState(controls.tolerance ?? '');
  const [buTolerance, setBuTolerance] = useState(controls.bu_tolerance ?? '');
  const { busy, notice, send } = useSave(caseId, done);
  const reason = read.maps.status === 'not_set' ? 'Set the account maps first: the checks belong to the maps’ month.' : !required ? 'Say whether a source total is required.' : tolerance.trim() === '' ? 'Enter the allowed difference.' : undefined;
  const isSet = controls.require_source_total !== null;
  return (
    <div className="fr-checks" id="report-checks">
      <h3 className="setup-subhead">Report checks on the source total</h3>
      <p className="setup-help">Whether the books must give a source total, and how big a difference between it and the books is allowed. The same for the business unit totals against the company total. The schedules and the reports stay held until PSL sets these.</p>
      <Facts rows={[
        ['A source total is required', isSet ? (controls.require_source_total ? 'Yes' : 'No') : notSet(null)],
        ['Allowed difference', notSet(controls.tolerance)],
        ['Allowed business unit difference', notSet(controls.bu_tolerance)],
      ]} />
      {read.can_set && (
        <form className="fr-form fr-inline" noValidate onSubmit={(e) => { e.preventDefault(); if (!reason) void send({ rule: 'controls', version: controls.version, require_source_total: required === 'yes', tolerance: tolerance.trim(), bu_tolerance: buTolerance.trim() || null }, 'Report checks saved.'); }}>
          <Segmented label="A source total is required" options={[{ value: 'yes', label: 'Yes' }, { value: 'no', label: 'No' }]} value={required || undefined} onChange={(v) => { typed?.(); setRequired(v); }} />
          <TextField label="Allowed difference" value={tolerance} onChange={(e) => { typed?.(); setTolerance(e.target.value); }} inputMode="decimal" disabled={busy} />
          <TextField label="Allowed business unit difference (optional)" value={buTolerance} onChange={(e) => { typed?.(); setBuTolerance(e.target.value); }} inputMode="decimal" disabled={busy} />
          <Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save the report checks</Button>
          {notice && <OutcomeNotice notice={notice} />}
        </form>
      )}
    </div>
  );
}

function CarryForward({ caseId, read, done, typed }: EditorProps) {
  const maps = read.maps;
  const [period, setPeriod] = useState(maps.carry_to[0] ?? '');
  const { busy, notice, send } = useSave(caseId, done);
  if (maps.status !== 'set' || !maps.period || maps.carry_to.length === 0) return null;
  const month = period ? monthName(period) : '';
  return (
    <div className="fr-carry">
      <Select label="Use the confirmed maps for" placeholder="Choose a month" options={maps.carry_to.map((p) => ({ value: p, label: monthName(p) }))} value={period || undefined} onChange={(v) => { typed?.(); setPeriod(v); }} disabled={busy} />
      <Button kind="secondary" busy={busy} disabled={!period} reason={!period ? 'Choose a month first.' : undefined}
        onClick={() => void send({ rule: 'carry', version: maps.version, period }, `Account maps in use for ${month}.`)}>
        {period ? `Use these maps for ${month}` : 'Use these maps'}
      </Button>
      <p className="setup-help">Makes a new version of the maps, and of the income detail rules, for {month || 'that month'} from version {maps.version}. Nothing is entered again.</p>
      {notice && <OutcomeNotice notice={notice} />}
    </div>
  );
}

function MapsEditor({ caseId, read, done, typed }: EditorProps) {
  const maps = read.maps;
  const needs = needsUnit(read);
  // The latest month Chidi has read from the books (the server lists them newest first), else the month of the maps in force.
  const [period, setPeriod] = useState(maps.months[0] ?? maps.period ?? '');
  const [rows, setRows] = useState<Row[]>(() => fromMaps(read, needs));
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [bulk, setBulk] = useState('');
  const [size, setSize] = usePageSize(20);
  const paged = usePagedRows({ items: rows, next: false, busy: false, loadMore: () => {}, resetKey: period, size, onSize: setSize });
  const drafting = useSetupWrite();
  const [draftNotice, setDraftNotice] = useState<Notice | null>(null);
  const { busy, notice, send } = useSave(caseId, done);
  const months = [...new Set([...maps.months, ...(maps.period ? [maps.period] : [])])];
  const unitOptions = [
    { value: '', label: 'Not set' },
    ...maps.units.map((u) => ({ value: `unit:${u}`, label: u })),
    ...[...new Set([...maps.pools.map((p) => `pool:${p.key}`), ...rows.flatMap((r) => [r.unit, r.suggested]).filter((v) => v.startsWith('pool:'))])]
      .map((v) => ({ value: v, label: poolName(read, v.slice(5)) })),
    { value: COMPANY, label: COMPANY_LEVEL },
  ];
  const lineOptions = [{ value: '', label: 'Unmapped' }, ...maps.lines.map((l) => ({ value: l.key, label: l.label }))];
  const count = rows.filter((r) => mapped(r, needs)).length;
  const unset = rows.filter((r) => waiting(r, needs)).length;
  const pending = rows.filter((r) => waiting(r, needs) && r.suggested).length;
  const change = (next: (current: Row[]) => Row[]) => { typed?.(); setRows(next); };
  const fillUnits = (value: string) => change((current) => current.map((r) => (waiting(r, needs) ? { ...r, unit: value } : r)));
  // Fills only the rows Chidi has a clear suggestion for and Finance has not chosen yet; nothing is saved until Finance saves.
  const accept = () => change((current) => current.map((r) => (waiting(r, needs) && r.suggested ? { ...r, unit: r.suggested } : r)));
  const edit = (account: string, patch: Partial<Row>) => change((current) => current.map((r) => (r.account === account ? { ...r, ...patch } : r)));

  const draft = async () => {
    setDraftNotice(null);
    const result = await drafting.run(() => draftMaps(caseId, period));
    if (!result) return;
    if (!result.ok) return setDraftNotice(failureNotice(result.error));
    change(() => result.value.rows.map((r) => fromDraft(r, needs)));
    setOpen(new Set());
  };
  const reason = !period ? 'Choose the month first.'
    : unset > 0 ? `Choose a business unit, a shared pool or Company level for ${accounts(unset)}, or leave ${unset === 1 ? 'it' : 'them'} unmapped.`
    : count === 0 ? 'Map at least one account to a report line.'
    : count > maps.max ? `At most ${maps.max} accounts can be mapped in one version.` : undefined;
  const why = (row: Row) => (
    row.why ? <Button kind="text" aria-expanded={open.has(row.account)} aria-label={`Why? ${row.name}`}
      onClick={() => setOpen((current) => { const next = new Set(current); if (next.has(row.account)) next.delete(row.account); else next.add(row.account); return next; })}>Why?</Button> : null
  );
  return (
    <div className="fr-form">
      <div className="fr-draftbar">
        {months.length > 0 ? (
          <Select label="Month" placeholder="Choose a month" options={months.map((p) => ({ value: p, label: monthName(p) }))} value={period || undefined} onChange={(v) => { typed?.(); setPeriod(v); }} disabled={busy || drafting.busy} />
        ) : <p className="setup-help">{maps.period ? `Month: ${monthName(maps.period)}` : 'Chidi has not read the books for any month yet. Prepare a report on the monthly reports page first.'}</p>}
        <Button kind="secondary" busy={drafting.busy} busyLabel="Drafting…" onClick={() => void draft()}
          disabled={!maps.can_draft || !period} reason={!maps.can_draft ? 'Only the Finance Lead reads the books.' : !period ? 'Choose the month first.' : undefined}>
          Draft from {booksName(read)}
        </Button>
      </div>
      <p className="setup-help">Chidi proposes a line only where the account’s {booksName(read)} type (or its type and name) makes it clear. Balance-sheet accounts are company-wide: they have no business unit. For income and costs Chidi suggests a unit only where the account’s name clearly says it, a shared pool for expenses and staff costs that name none, and Company level for other income and tax. How a shared pool is split is PSL to confirm. Nothing is applied until you accept the suggestions, and nothing is saved until you save.</p>
      {draftNotice && <OutcomeNotice notice={draftNotice} />}
      {rows.length > 0 && (
        <>
          {unset > 0 && (pending > 0 ? (
            <div className="fr-bulk">
              <p className="setup-help"><strong>Chidi · suggested.</strong> A business unit, shared pool or company level for {accounts(pending)}, from PSL’s Notes and account names (an engineering proposal). {unset > pending ? `The other ${accounts(unset - pending)} ${unset - pending === 1 ? 'is' : 'are'} yours to choose. ` : ''}You can still change any row.</p>
              <Button kind="secondary" disabled={busy} onClick={accept}>Accept Chidi’s suggestions</Button>
            </div>
          ) : (
            <div className="fr-bulk">
              <Select label="Business unit for income and cost rows without one" placeholder="Choose" options={unitOptions.filter((o) => o.value)} value={bulk || undefined} onChange={setBulk} disabled={busy} />
              <Button kind="secondary" disabled={!bulk || busy} reason={!bulk ? 'Choose a business unit first.' : undefined} onClick={() => fillUnits(bulk)}>Apply to those rows</Button>
            </div>
          ))}
          <Table caption="Account maps to save" className="fr-table fr-edit" rows={paged.rows} rowKey={(r) => r.account} empty="No accounts."
            paging={rows.length > 10 ? paged.paging : undefined}
            expanded={(r) => (open.has(r.account) && r.why ? <p className="fr-why"><strong>Chidi · why this line.</strong> {r.why}</p> : null)}
            columns={[
              { key: 'account', header: 'ACCOUNT', cell: (r) => <span className="fr-account"><strong>{r.name}</strong>{r.detail && <small>{r.detail}</small>}{!mapped(r, needs) && <Tag tone="waiting">Unmapped · Finance to choose</Tag>}</span> },
              { key: 'line', header: 'REPORT LINE', cell: (r) => <Select label={`Report line for ${r.name}`} hideLabel placeholder="Unmapped" options={lineOptions} value={r.line} onChange={(v) => edit(r.account, { line: v })} disabled={busy} /> },
              { key: 'unit', header: 'BUSINESS UNIT', cell: (r) => (r.line && !needs(r.line) ? <span className="fr-companywide">{COMPANY_WIDE}</span>
                : <Select label={`Business unit for ${r.name}`} hideLabel placeholder="Not set" options={unitOptions} value={r.unit} onChange={(v) => edit(r.account, { unit: v })} disabled={busy} />) },
              { key: 'why', header: 'Why?', hideHeader: true, cell: why },
            ]} />
        </>
      )}
      <p className="setup-help">{count} of {rows.length} accounts mapped (at most {maps.max} in one version). Unmapped accounts stay unmapped in the month’s mapping, and Finance confirms them there.</p>
      {notice && <OutcomeNotice notice={notice} />}
      <div className="fr-actions">
        <Button busy={busy} disabled={!!reason} reason={reason}
          onClick={() => void send({ rule: 'maps', version: maps.version, period, rows: rows.map((r) => toSave(r, needs)) }, `Account maps for ${monthName(period)} saved.`)}>
          {period ? `Save the maps for ${monthName(period)}` : 'Save the maps'}
        </Button>
      </div>
    </div>
  );
}

// --- Income schedules -------------------------------------------------------------------------------------------------------------------

function IncomeSection({ caseId, read, done, typed }: EditorProps) {
  const income = read.income;
  const [line, setLine] = useState(income.report_line ?? '');
  const { busy, notice, send } = useSave(caseId, done);
  const reason = income.lines.length === 0 ? 'Set the account maps first: the income detail explains one of their lines.' : !line ? 'Choose the report line first.' : undefined;
  return (
    <Section stamp={income}>
      <p className="setup-help">Which report line the month’s income detail explains. The month, currency and units follow the account maps and the books.</p>
      <Facts rows={[
        ['Month', notSet(income.period ? monthName(income.period) : null)],
        ['Currency', `Naira (NGN), as ${booksName(read)} gives the books`],
        ['Units', `As ${booksName(read)} gives them: no conversion`],
        ['The report line the income detail explains', notSet(income.line_label)],
      ]} />
      {read.can_set && (
        <form className="fr-form fr-inline" noValidate onSubmit={(e) => { e.preventDefault(); if (!reason) void send({ rule: 'income', version: income.version, report_line: line }, 'Income detail rules saved.'); }}>
          <Select label="The report line the income detail explains" placeholder="Not set" options={income.lines.map((l) => ({ value: l.key, label: l.label }))} value={line || undefined} onChange={(v) => { typed?.(); setLine(v); }} disabled={busy || income.lines.length === 0} />
          <Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save the income detail rules</Button>
          {notice && <OutcomeNotice notice={notice} />}
        </form>
      )}
    </Section>
  );
}

// --- Business unit splits ---------------------------------------------------------------------------------------------------------------

type StaffMethod = NonNullable<Read['pools']['staff_method']>;

function PoolsSection({ caseId, read, done }: { caseId: string; read: Read; done: Done }) {
  const pools = read.pools;
  const hasWeights = pools.shared_weights.length > 0 && pools.shared_weights.every((w) => w.weight !== null);
  const summary = hasWeights ? pools.shared_weights.map((w) => `${w.unit} ${w.weight}%`).join(' · ') : null;
  return (
    <Section stamp={pools}>
      <p className="setup-help">How shared company costs are divided across PSL’s business units in the Business Unit report. Shared Services and Operating Expenses use fixed percentages; Other Staff Cost can switch between each unit’s share of direct salaries or headcount.</p>
      <Facts rows={[
        ['Covers up to', notSet(pools.period ? monthName(pools.period) : null)],
        ['Shared Services & OPEX split', notSet(summary)],
        ['Other Staff Cost split', notSet(pools.staff_method_label)],
      ]} />
      {read.can_set && (
        <Disclosure lazy summary="Change the business unit splits" defaultOpen={pools.status !== 'set'}>
          <Draft editor={PoolsForm} version={r => r.pools.version} caseId={caseId} read={read} done={done} />
        </Disclosure>
      )}
    </Section>
  );
}

function PoolsForm({ caseId, read, done, typed }: EditorProps) {
  const pools = read.pools;
  const [weights, setWeights] = useState<Record<string, string>>(() =>
    Object.fromEntries(pools.shared_weights.map((w) => [w.unit, w.weight ?? ''])),
  );
  const [staffMethod, setStaffMethod] = useState<StaffMethod | undefined>(pools.staff_method ?? undefined);
  const { busy, notice, send } = useSave(caseId, done);

  const units = pools.shared_weights.map((w) => w.unit);
  const parsed = units.map((u) => {
    const raw = (weights[u] ?? '').trim();
    const num = raw === '' ? Number.NaN : Number(raw);
    return { unit: u, raw, valid: raw !== '' && Number.isFinite(num) && num >= 0 && num <= 100, num };
  });
  const allValid = parsed.length > 0 && parsed.every((p) => p.valid);
  const total = allValid ? Math.round(parsed.reduce((acc, p) => acc + p.num, 0) * 10000) / 10000 : null;
  const reason = !read.maps.period ? 'Set the account maps first: the business unit splits follow the account maps month.'
    : units.length === 0 ? 'Add business units in Setup › Business units first.'
    : !allValid ? 'Enter a percentage between 0 and 100 for every business unit.'
    : total !== 100 ? `Shared Services & OPEX percentages must total 100% (currently ${total}%).`
    : !staffMethod ? 'Choose Salary % or Headcount % for Other Staff Cost.' : undefined;

  return (
    <form className="fr-form" noValidate onSubmit={(e) => {
      e.preventDefault();
      if (reason || !staffMethod) return;
      void send({
        rule: 'pools',
        version: pools.version,
        shared_weights: parsed.map((p) => ({ unit: p.unit, weight: p.raw })),
        staff_method: staffMethod,
      }, 'Business unit splits saved.');
    }}>
      <div className="fr-weights">
        {units.map((u) => (
          <TextField key={u} label={`${u} (%)`} value={weights[u] ?? ''} onChange={(e) => { typed?.(); setWeights((prev) => ({ ...prev, [u]: e.target.value })); }}
            inputMode="decimal" placeholder="0" disabled={busy} />
        ))}
      </div>
      <p className="setup-help">
        {total !== null ? `Shared Services & OPEX total: ${total}%${total === 100 ? '.' : ' (must total 100%).'}` : 'Enter a percentage for each unit so they total 100%.'}
      </p>
      <div className="fr-switch">
        <span id="fr-staff-method-label" className="setup-help"><strong>Other Staff Cost split method</strong></span>
        <Segmented<StaffMethod>
          labelledBy="fr-staff-method-label"
          options={pools.staff_methods.map((m) => ({ value: m.key as StaffMethod, label: m.label }))}
          value={staffMethod}
          onChange={(v) => { typed?.(); setStaffMethod(v); }}
        />
        <p className="setup-help">
          {staffMethod === 'headcount_weighted'
            ? 'Splits Other Staff Cost by each business unit’s share of staff headcount (uses HR’s active staff snapshot).'
            : 'Splits Other Staff Cost by each business unit’s share of direct salaries (matches Victoria’s April Excel sheet).'}
        </p>
      </div>
      {notice && <OutcomeNotice notice={notice} />}
      <div className="fr-actions">
        <Button type="submit" busy={busy} disabled={!!reason} reason={reason}>Save business unit splits</Button>
      </div>
    </form>
  );
}

// --- The other Finance rules (short payments, invoice payment terms) --------------------------------------------------------------------

function OtherRules({ otherRules }: { otherRules: ReturnType<typeof useSetupRules> }) {
  const { state, names } = otherRules;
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
