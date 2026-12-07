'use client';

// /setup/costing-rule (SETUP-costing-f-desktop and -phone, CON-SP-RULE, 7 Dec 2026): one costing rule for all of PSL in the
// Live receipt layout. On the left a daily rate per role, the margins and the contingency, saved as a new draft when a value
// changes (which clears both confirmations); on the right the sample check the server works out with the costing calculator,
// then the PMO Lead's and Finance's confirmations and Use for PSL. Every amount, who may do what and every refusal is the
// server's; the page never calculates a cost. Station chrome: Overview | History and the More menu.
import { Suspense, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

import { Button, formatDayTime, MenuButton, PageGate, Tabs, Tag, TextField, useIsPhone, useToast } from '@/components';
import { useMoneyInput } from '@/features/costing/moneyInput';
import { SampleLabel } from '@/shell/SampleLabel';
import { useMe } from '@/shell/AppShell';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { SetupGate, useKeptQuery, useSetupPhoneBack } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { failureNotice, useSetupWrite } from '../writes';
import { readCostingRule, sendCommand, uploadCostingWorkbook, type Confirmation, type CostingRuleRead } from './api';
import { cardFrom, draftFrom, fractionToPercent, groupRate, naira, ruleStatus, sameCard, type Draft } from './model';

import './costing.css';

export function CostingRulePageView() {
  return (
    <SetupGate>
      <PageGate key="costing-rule">
        <Suspense>
          <div className="crule-scope">
            <ScopedPage home>{({ caseId }) => <CostingBody caseId={caseId} />}</ScopedPage>
          </div>
        </Suspense>
      </PageGate>
    </SetupGate>
  );
}

function CostingBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readCostingRule(caseId));
  useSetupPhoneBack();
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the costing rule" />;
  return <RulePage caseId={caseId} read={state.data} refresh={refresh} />;
}

type View = 'overview' | 'history';

function RulePage({ caseId, read, refresh }: { caseId: string; read: CostingRuleRead; refresh: () => Promise<unknown> }) {
  const phone = useIsPhone();
  const me = useMe();
  const query = useKeptQuery();
  const [view, setView] = useState<View>('overview');
  const status = ruleStatus(read);
  const editor = useEditor(caseId, read, refresh);
  const tabs = <Tabs label="Costing rule views" className="crule-tabs" selected={view} onSelect={setView} panelId="crule-view" tabs={[{ key: 'overview', label: 'Overview' }, { key: 'history', label: 'History' }]} />;
  const more = <MoreMenu />;
  const role = me.positions[0]?.name;
  return (
    <div className="crule-page">
      <header className="crule-head">
        {phone ? (
          <div className="crule-head__phone">
            <div>
              <h1 className="crule-title">Costing rule</h1>
              <p className="crule-sub">
                For all of PSL · {status.phone} · {me.name}
                {role ? ` · ${role}` : ''} <SampleLabel />
              </p>
            </div>
            {more}
          </div>
        ) : (
          <>
            <div className="crule-head__text">
              <p className="psl-crumb crule-crumb">
                <a href={`/setup/rules${query}`}>SETUP</a> › COSTING RULE · FOR ALL OF PSL
              </p>
              <h1 className="crule-title">Costing rule</h1>
              <p className="crule-sub">One rule for the whole organisation. Estimates, costing and the price split read from it. {status.sentence}</p>
            </div>
            <div className="crule-head__side">
              <SampleLabel />
              <Tag tone={status.tone}>{status.tag}</Tag>
              {tabs}
              {more}
            </div>
          </>
        )}
        {phone && <div className="crule-head__tabs">{tabs}</div>}
      </header>
      <div id="crule-view" role="tabpanel" aria-label={view === 'overview' ? 'Overview' : 'History'}>
        {view === 'history' ? (
          <History read={read} />
        ) : read.workbook || read.can_upload_workbook ? (
          <div className="crule-cols">
            <WorkbookCard caseId={caseId} read={read} refresh={refresh} />
            <aside className="crule-aside"><SampleCheckView read={read} /></aside>
          </div>
        ) : phone ? (
          <div className="crule-phone">
            <SampleCheckView read={read} />
            <People read={read} />
            <Rates read={read} editor={editor} phone />
            <Margins editor={editor} />
            <Actions caseId={caseId} read={read} refresh={refresh} phone />
          </div>
        ) : (
          <div className="crule-cols">
            <section aria-label="Rates, margins and contingency" className="crule-rule">
              <div className="crule-bar">
                <strong className="crule-bar__title">Costing rule · for all of PSL</strong>
                <Tag tone={status.panelTone}>{status.panel}</Tag>
              </div>
              <div className="crule-rule__body">
                <Rates read={read} editor={editor} />
                <Margins editor={editor} />
              </div>
            </section>
            <aside aria-label="Sample check and confirmations" className="crule-aside">
              <SampleCheckView read={read} />
              <div className="crule-aside__gap" />
              <div className="crule-confirm">
                <People read={read} />
                <Actions caseId={caseId} read={read} refresh={refresh} />
              </div>
            </aside>
          </div>
        )}
      </div>
    </div>
  );
}

function WorkbookCard({ caseId, read, refresh }: {
  caseId: string; read: CostingRuleRead; refresh: () => Promise<unknown>;
}) {
  const { workbook, card } = read;
  const form = useRef<HTMLFormElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const monthly = new Map(workbook?.monthly_rates.map(({ key, monthly_rate }) => [key, monthly_rate]));

  async function upload() {
    if (!file) return;
    setNotice(null);
    const result = await run(() => uploadCostingWorkbook(caseId, read.revision, file));
    if (!result) return;
    if (!result.ok) {
      const failure = failureNotice(result.error);
      setNotice(result.error.kind === 'too_large' || result.error.kind === 'unsupported'
        ? { tone: 'problem', text: 'Choose PSL’s Excel costing workbook (up to 5 MiB).' } : failure);
      await refresh();
      return;
    }
    form.current?.reset();
    setFile(null);
    await refresh();
    setNotice(result.value.projects_waiting
      ? { tone: 'warning', text: 'The workbook is in use. Some projects need their costing setup refreshed.' }
      : { tone: 'success', text: 'The uploaded workbook is in use.' });
  }

  return (
    <section className="crule-rule" aria-label="Official costing workbook">
      <div className="crule-bar"><h2 className="crule-bar__title">Official costing workbook</h2></div>
      <div className="crule-rule__body crule-workbook">
        {workbook && <p>{workbook.working_days} working days per month. Rates from {workbook.period}.</p>}
        {workbook && <a href={workbook.download_url}>Download {workbook.filename}</a>}
        {read.can_upload_workbook && (
          <form ref={form} className="crule-workbook__form" onSubmit={(event) => { event.preventDefault(); void upload(); }}>
            <label htmlFor="official-costing-file">{workbook ? 'Replacement workbook' : 'Costing workbook'}</label>
            <input id="official-costing-file" type="file" accept=".xlsx" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
            <Button type="submit" kind="primary" busy={busy} disabled={!file || busy}>Upload and use</Button>
          </form>
        )}
        {notice && <OutcomeNotice notice={notice} />}
        {workbook && card && (
          <>
            <div className="crule-workbook__table">
              <table aria-label="Official role rates">
                <thead><tr><th scope="col">Role</th><th scope="col">Monthly rate</th><th scope="col">Daily rate</th></tr></thead>
                <tbody>{card.roles.map((role) => (
                  <tr key={role.key}><th scope="row">{role.name}</th><td>{naira(monthly.get(role.key))}</td><td>{naira(role.daily_rate)}</td></tr>
                ))}</tbody>
              </table>
            </div>
            <dl className="crule-workbook__assumptions">
              <div><dt>Standard margin</dt><dd>{fractionToPercent(card.margins.standard)}%</dd></div>
              <div><dt>Baseline margin</dt><dd>{fractionToPercent(card.margins.baseline)}%</dd></div>
              <div><dt>Minimum margin</dt><dd>{fractionToPercent(card.margins.floor)}%</dd></div>
              <div><dt>Contingency</dt><dd>{fractionToPercent(card.contingency?.rate ?? read.default_contingency.rate)}% of resource cost</dd></div>
            </dl>
          </>
        )}
      </div>
    </section>
  );
}

/** Pause, Resume and Cancel as on every station; the rule is set up, not worked, so each says why it does not apply. */
function MoreMenu() {
  const why = 'The costing rule is set up, not a piece of work: there is nothing to pause or cancel. Change a value to make a new draft.';
  return (
    <MenuButton
      label="More actions"
      icon="more"
      iconOnly
      align="end"
      items={[
        { key: 'pause', label: 'Pause this work', disabledReason: why },
        { key: 'resume', label: 'Resume', disabledReason: why },
        { key: 'cancel', label: 'Cancel this work', disabledReason: why, danger: true },
      ]}
    />
  );
}

// -- editing: every change is saved as a new draft by the server -----------------------------------------------------------

type Editor = {
  draft: Draft;
  can: boolean;
  busy: boolean;
  notice: Notice | null;
  wait: string | null;
  set: (change: (d: Draft) => Draft) => void;
  /** Saves the draft (or `next`) when it differs from the saved card: on leaving a field, Enter, removing a role. */
  commit: (next?: Draft) => void;
  /** The new role row that takes focus once drawn. */
  focusKey: string | null;
  setFocus: (key: string | null) => void;
  /** The visible line that says why the values are read-only, for every field's aria-describedby. */
  reasonId: string;
};

function useEditor(caseId: string, read: CostingRuleRead, refresh: () => Promise<unknown>): Editor {
  const defaults = read.default_contingency;
  const [draft, setDraft] = useState<Draft>(() => draftFrom(read.card, defaults.rate));
  const [notice, setNotice] = useState<Notice | null>(null);
  const [wait, setWait] = useState<string | null>(null);
  const [focusKey, setFocus] = useState<string | null>(null);
  const { busy, run } = useSetupWrite();
  const toast = useToast();
  const reasonId = useId();
  const latest = useRef(draft);
  useEffect(() => {
    latest.current = draft;
  });

  // A new saved version: the draft follows the server's card (fields are read-only while a save runs, so nothing typed is lost).
  const savedId = read.rule?.id ?? null;
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setDraft(draftFrom(read.card, defaults.rate));
    // only a new saved version resets the draft
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedId]);

  const commit = (next?: Draft) => {
    if (next) setDraft(next);
    if (!read.can.edit || busy) return;
    const built = cardFrom(next ?? latest.current, read.card, defaults.base);
    if ('wait' in built) {
      setWait(built.wait);
      return;
    }
    setWait(null);
    if (sameCard(built.card, read.card)) return;
    setNotice(null);
    void run(() => sendCommand(caseId, { action: 'save', revision: read.revision, card: built.card, predecessor_id: read.rule?.id ?? null })).then(async (result) => {
      if (!result) return;
      if (!result.ok) {
        setNotice(failureNotice(result.error));
        return;
      }
      await refresh();
      toast.show('Saved as a new draft. Both confirmations are needed again.');
    });
  };

  return { draft, can: read.can.edit, busy, notice, wait, set: (change) => setDraft(change), commit, focusKey, setFocus, reasonId };
}

function onEnter(commit: () => void) {
  return (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      commit();
    }
  };
}

function Rates({ read, editor, phone = false }: { read: CostingRuleRead; editor: Editor; phone?: boolean }) {
  const { draft, can, reasonId } = editor;
  const readOnly = !can || editor.busy;
  const add = () => {
    const key = `new-${draft.roles.length}-${Date.now()}`;
    editor.set((d) => ({ ...d, roles: [...d.roles, { key, name: '', rate: '', fresh: true }] }));
    editor.setFocus(key);
  };
  const remove = (key: string) => {
    const next = { ...draft, roles: draft.roles.filter((r) => r.key !== key) };
    editor.commit(next);
  };
  const described = can ? undefined : reasonId;
  return (
    <div className="crule-rates">
      {phone && (
        <div className="crule-rates__intro">
          <span>
            <strong>Daily rates.</strong> Edit, add or remove roles.
          </span>
        </div>
      )}
      <div className="crule-rates__head">
        <span className="crule-label">ROLE</span>
        <span className="crule-label">DAILY RATE (₦)</span>
        <span />
      </div>
      {draft.roles.map((r) => (
        <RateRow
          key={r.key}
          role={r}
          readOnly={readOnly}
          described={described}
          focus={editor.focusKey === r.key}
          onName={(name) => editor.set((d) => ({ ...d, roles: d.roles.map((x) => (x.key === r.key ? { ...x, name } : x)) }))}
          onRate={(rate) => editor.set((d) => ({ ...d, roles: d.roles.map((x) => (x.key === r.key ? { ...x, rate } : x)) }))}
          onRateBlur={() => {
            editor.set((d) => ({ ...d, roles: d.roles.map((x) => (x.key === r.key ? { ...x, rate: groupRate(x.rate) } : x)) }));
            editor.commit();
          }}
          onCommit={() => editor.commit()}
          onRemove={() => remove(r.key)}
          canRemove={can && !editor.busy && draft.roles.length > 1}
        />
      ))}
      <div className="crule-rates__foot">
        <Button kind="bare" className="crule-add" onClick={add} disabled={readOnly} aria-describedby={described}>
          + Add a role
        </Button>
        <span className="crule-hint">Estimates only offer roles on this list.</span>
      </div>
      {editor.wait && <p className="crule-hint crule-rates__wait">{editor.wait}</p>}
      {editor.notice && (
        <div className="crule-rates__notice">
          <OutcomeNotice notice={{ ...editor.notice, text: `Not saved. ${editor.notice.text}` }} />
        </div>
      )}
      {!can && (
        <p id={reasonId} className="crule-hint crule-rates__wait">
          {read.edit_reason}
        </p>
      )}
    </div>
  );
}

function RateRow({ role, readOnly, described, focus, onName, onRate, onRateBlur, onCommit, onRemove, canRemove }: {
  role: Draft['roles'][number];
  readOnly: boolean;
  described?: string;
  focus: boolean;
  onName: (v: string) => void;
  onRate: (v: string) => void;
  onRateBlur: () => void;
  onCommit: () => void;
  onRemove: () => void;
  canRemove: boolean;
}) {
  const name = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (focus) name.current?.focus();
  }, [focus]);
  const label = role.name.trim() || 'the new role';
  // 7 Dec 2026: the daily rate groups thousands as it is typed (100,000) with the caret kept; the draft sends it without the commas
  const money = useMoneyInput(role.rate, onRate);
  return (
    <div className="crule-row">
      <TextField ref={name} label="Role name" fieldClassName="crule-field" className="crule-input" value={role.name} readOnly={readOnly} aria-describedby={described} onChange={(e) => onName(e.target.value)} onBlur={onCommit} onKeyDown={onEnter(onCommit)} />
      <TextField label={`Daily rate for ${label}`} fieldClassName="crule-field" className="crule-input crule-input--num" {...money} readOnly={readOnly} aria-describedby={described} onBlur={onRateBlur} onKeyDown={onEnter(onRateBlur)} />
      <Button kind="bare" className="crule-remove" aria-label={`Remove ${label}`} disabled={!canRemove} aria-describedby={described} onClick={onRemove}>
        ×
      </Button>
    </div>
  );
}

const MARGIN_ROWS = [
  { key: 'standard', title: 'Standard', hint: 'Normal price target', label: 'Standard margin' },
  { key: 'baseline', title: 'Baseline', hint: 'Lowest the PM may offer alone', label: 'Baseline margin' },
  { key: 'floor', title: 'Floor', hint: 'Below this is not offered', label: 'Floor margin' },
  { key: 'contingency', title: 'Contingency', hint: 'of team cost', label: 'Contingency percent' },
] as const;

function Margins({ editor }: { editor: Editor }) {
  const readOnly = !editor.can || editor.busy;
  return (
    <div className="crule-margins">
      <div className="crule-margins__head">
        <span className="crule-label">MARGINS AND CONTINGENCY</span>
      </div>
      {MARGIN_ROWS.map((m) => (
        <div key={m.key} className="crule-margin">
          <span className="crule-margin__words">
            <strong>{m.title}</strong>
            <span className="crule-hint">{m.hint}</span>
          </span>
          <span className="crule-margin__value">
            <TextField
              label={m.label}
              fieldClassName="crule-field"
              className="crule-input crule-input--num crule-input--pct"
              inputMode="numeric"
              value={editor.draft[m.key]}
              readOnly={readOnly}
              aria-describedby={editor.can ? undefined : editor.reasonId}
              onChange={(e) => editor.set((d) => ({ ...d, [m.key]: e.target.value }))}
              onBlur={() => editor.commit()}
              onKeyDown={onEnter(() => editor.commit())}
            />
            <span className="crule-mono">%</span>
          </span>
        </div>
      ))}
      <p className="crule-margins__note">All amounts are in naira (₦). Changing any value clears both confirmations.</p>
    </div>
  );
}

// -- the sample check, confirmations and Use for PSL -------------------------------------------------------------------------

function SampleCheckView({ read }: { read: CostingRuleRead }) {
  const s = read.sample;
  const title = s ? s.lines.map((l) => `${l.name} ${l.days} days`).join(' + ').toUpperCase() : 'NO RULE YET';
  const pct = (fraction: string | null) => (fraction === null ? 'Unknown' : `${fractionToPercent(fraction)}%`);
  return (
    <section className="crule-sample" aria-label="Sample check">
      <div className="crule-sample__bar">SAMPLE CHECK · UPDATES AS YOU CHANGE</div>
      <div className="crule-sample__body">
        <div className="crule-sample__title">
          <span className="crule-label">{title}</span>
        </div>
        {s ? (
          <>
            {s.lines.map((l) => (
              <Line key={l.key} label={`${l.name} · ${l.days} days × ${naira(l.daily_rate)}`} value={naira(l.cost)} />
            ))}
            <Line label="Team cost" value={naira(s.team_cost)} />
            <Line label={`Contingency · ${pct(s.contingency_rate)} of team cost`} value={naira(s.contingency)} />
            <Line label={<strong>Total cost</strong>} value={naira(s.total_cost)} total />
            <div className="crule-prices">
              {s.prices.map((p) => (
                <span key={p.key} className="crule-price">
                  <span className="crule-price__label">
                    {p.key === 'standard' ? 'Standard' : p.key === 'baseline' ? 'Baseline' : 'Floor'} {fractionToPercent(p.margin)}%
                  </span>
                  <span className="crule-price__value">{naira(p.value)}</span>
                </span>
              ))}
            </div>
            <p className="crule-hint crule-sample__note">Price = total cost × (1 + margin). Works itself out from the values on the left; nothing to type.</p>
          </>
        ) : (
          <p className="crule-hint crule-sample__note">The sample check works itself out once the daily rates are entered.</p>
        )}
      </div>
    </section>
  );
}

function Line({ label, value, total = false }: { label: ReactNode; value: string; total?: boolean }) {
  return (
    <div className={total ? 'crule-line crule-line--total' : 'crule-line'}>
      <span>{label}</span>
      <span className="crule-line__value">{value}</span>
    </div>
  );
}

function People({ read }: { read: CostingRuleRead }) {
  if (read.confirmations.length === 0) return null;
  return (
    <div className="crule-people">
      {read.confirmations.map((c) => (
        <PersonLine key={c.key} c={c} />
      ))}
    </div>
  );
}

function PersonLine({ c }: { c: Confirmation }) {
  const head = c.key === 'pmo_lead' ? 'RULE OWNER · PMO LEAD' : 'FINANCE';
  return (
    <>
      <span className="crule-label">{head}</span>
      {c.status === 'confirmed' ? (
        <span className="crule-done">
          ✓ Confirmed by {c.by} · {c.at ? formatDayTime(c.at) : ''}
        </span>
      ) : (
        <span className="crule-wait">
          <strong>{c.people.length ? c.people.join(', ') : c.key === 'pmo_lead' ? 'The PMO Lead' : 'Finance'}</strong> · waiting for confirmation
        </span>
      )}
    </>
  );
}

function Actions({ caseId, read, refresh, phone = false }: { caseId: string; read: CostingRuleRead; refresh: () => Promise<unknown>; phone?: boolean }) {
  const { busy, run } = useSetupWrite();
  const [notice, setNotice] = useState<Notice | null>(null);
  const toast = useToast();
  const useId_ = useId();
  const mine = read.confirmations.filter((c) => c.yours && c.status !== 'confirmed');
  const rule = read.rule;
  const send = async (body: Parameters<typeof sendCommand>[1], done: string) => {
    setNotice(null);
    const result = await run(() => sendCommand(caseId, body));
    if (!result) return;
    if (!result.ok) {
      setNotice(failureNotice(result.error));
      return;
    }
    const next = await refresh();
    // said only once the re-read shows it
    if (next && typeof next === 'object' && 'rule' in next) toast.show(done);
  };
  const useReason = read.use_reason;
  return (
    <div className={phone ? 'crule-actions crule-actions--phone' : 'crule-actions'}>
      {rule &&
        mine.map((c) => (
          <ConfirmButton key={c.key} c={c} busy={busy} onConfirm={() => void send({ action: 'confirm', revision: read.revision, rule_id: rule.id, as: c.key }, c.key === 'pmo_lead' ? 'You confirmed the rule as PMO Lead.' : 'You confirmed the sample check as Finance.')} />
        ))}
      <Button
        kind="primary"
        size="lg"
        block
        className="crule-use"
        disabled={!read.can.use}
        busy={busy && read.can.use}
        aria-describedby={useId_}
        onClick={() => rule && void send({ action: 'use', revision: read.revision, rule_id: rule.id }, 'PSL now uses this costing rule.')}
      >
        Use for PSL
      </Button>
      <span id={useId_} className="crule-hint crule-actions__note">
        {useReason ?? 'Ready to use for PSL.'} {phone ? 'Nothing to upload.' : 'Records each confirmer and the time. Nothing to upload.'}
      </span>
      {notice && <OutcomeNotice notice={notice} />}
    </div>
  );
}

function ConfirmButton({ c, busy, onConfirm }: { c: Confirmation; busy: boolean; onConfirm: () => void }) {
  const id = useId();
  return (
    <>
      <Button kind="primary" block disabled={!c.can} busy={busy && c.can} aria-describedby={c.can ? undefined : id} onClick={onConfirm}>
        {c.key === 'pmo_lead' ? 'Confirm as PMO Lead' : 'Confirm as Finance'}
      </Button>
      {!c.can && c.reason && (
        <span id={id} className="crule-hint">
          {c.reason}
        </span>
      )}
    </>
  );
}

function History({ read }: { read: CostingRuleRead }) {
  if (read.history.length === 0) return <p className="crule-hint">Nothing has happened to the costing rule yet.</p>;
  return (
    <ol className="crule-history" aria-label="History, newest first">
      {read.history.map((h, i) => (
        <li key={i} className="crule-history__row">
          <strong>{h.text}</strong>
          <span className="crule-hint">
            {h.by} · {formatDayTime(h.at)}
          </span>
        </li>
      ))}
    </ol>
  );
}
