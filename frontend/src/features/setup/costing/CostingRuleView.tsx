'use client';

// /setup/costing-rule (SETUP-costing-f-desktop and -phone, CON-SP-RULE, 7 Dec 2026): one costing rule for all of PSL in the
// Live receipt layout. On the left a daily rate per role, the margins and the contingency, saved as a new draft when a value
// changes (which clears Finance's approval); on the right the sample check the server works out with the costing calculator,
// then Finance's approval, which also puts the draft in use (design engineer decision 7 Dec 2026, PSL to confirm). Every amount,
// who may do what and every refusal is the server's; the page never calculates a cost. Station chrome: Overview | History and
// the More menu. 7 Dec 2026 (concept B, SETUP-costing-upload-concepts): an authorised person checks an Excel workbook in a side
// panel against the rates in use, then uses it; the page says which file is in use and marks the rates that upload changed.
import { Suspense, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

import { Button, Callout, Drawer, formatDayTime, MenuButton, Tabs, Tag, TextField, useIsPhone, useToast, VisuallyHidden } from '@/components';
import { useMoneyInput } from '@/features/costing/moneyInput';
import { safeHref } from '@/features/work-item/live/model';
import { SampleLabel } from '@/shell/SampleLabel';
import { useMe } from '@/shell/AppShell';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { failureNotice, isUncertain, useSetupWrite } from '../writes';
import { checkCostingWorkbook, readCostingRule, sendCommand, uploadCostingWorkbook, type Confirmation, type CostingRuleRead, type WorkbookCheck } from './api';
import { cardFrom, draftFrom, fractionToPercent, groupRate, naira, ruleStatus, sameCard, type Draft } from './model';

import './costing.css';

export function CostingRulePageView() {
  return (
    <Suspense>
      <div className="crule-scope">
        <ScopedPage home>{({ caseId }) => <CostingBody caseId={caseId} />}</ScopedPage>
      </div>
    </Suspense>
  );
}

function CostingBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readCostingRule(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the costing rule" />;
  return <RulePage caseId={caseId} read={state.data} refresh={refresh} />;
}

type View = 'overview' | 'history';

function RulePage({ caseId, read, refresh }: { caseId: string; read: CostingRuleRead; refresh: () => Promise<unknown> }) {
  const phone = useIsPhone();
  const me = useMe();
  const [view, setView] = useState<View>('overview');
  const status = ruleStatus(read);
  const editor = useEditor(caseId, read, refresh);
  const upload = useWorkbookUpload(caseId, read, refresh);
  const inUseFile = read.workbook && read.rule?.state === 'in_use' ? read.workbook : null;
  // the rates the file in use changed, with what each was before; only while the page shows that file's rates
  const changed = new Map(inUseFile?.changes?.rates.map(({ key, previous_rate }) => [key, previous_rate]));
  const tabs = <Tabs label="Costing rule views" className="crule-tabs" selected={view} onSelect={setView} panelId="crule-view" tabs={[{ key: 'overview', label: 'Overview' }, { key: 'history', label: 'History' }]} />;
  const more = <MoreMenu />;
  const role = me.positions[0]?.name;
  return (
    <div className="crule-page">
      <header className="crule-head">
        {phone ? (
          <div className="crule-head__phone">
            <div>
              <h2 className="crule-title">Costing rule</h2>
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
              <h2 className="crule-title">Costing rule</h2>
              <p className="crule-sub">One rule for the whole organisation. Estimates, costing and the price split read from it. {status.sentence}</p>
            </div>
            <div className="crule-head__side">
              {upload.button}
              <SampleLabel />
              <Tag tone={status.tone}>{status.tag}</Tag>
              {tabs}
              {more}
            </div>
          </>
        )}
        {phone && <div className="crule-head__tabs">{tabs}</div>}
        {phone && upload.button}
      </header>
      {read.workbook && <InUseLine workbook={read.workbook} />}
      {upload.notice && <OutcomeNotice notice={upload.notice} />}
      {upload.drawer}
      <div id="crule-view" role="tabpanel" aria-label={view === 'overview' ? 'Overview' : 'History'}>
        {view === 'history' ? (
          <History read={read} />
        ) : phone ? (
          <div className="crule-phone">
            <SampleCheckView read={read} />
            {inUseFile ? <InUseNote filename={inUseFile.filename} /> : <People read={read} />}
            <Rates read={read} editor={editor} changed={changed} phone />
            <Margins editor={editor} />
            {!inUseFile && <Actions caseId={caseId} read={read} refresh={refresh} phone />}
          </div>
        ) : (
          <div className="crule-cols">
            <section aria-label="Rates, margins and contingency" className="crule-rule">
              <div className="crule-bar">
                <strong className="crule-bar__title">Costing rule · for all of PSL</strong>
                <Tag tone={status.panelTone}>{status.panel}</Tag>
              </div>
              <div className="crule-rule__body">
                <Rates read={read} editor={editor} changed={changed} />
                <Margins editor={editor} />
              </div>
            </section>
            <aside aria-label="Sample check and confirmations" className="crule-aside">
              <SampleCheckView read={read} />
              <div className="crule-aside__gap" />
              <div className="crule-confirm">
                {inUseFile ? <InUseNote filename={inUseFile.filename} /> : (
                  <>
                    <People read={read} />
                    <Actions caseId={caseId} read={read} refresh={refresh} />
                  </>
                )}
              </div>
            </aside>
          </div>
        )}
      </div>
    </div>
  );
}

// -- the Excel workbook: check it beside the rates in use, then use it ---------------------------------------------------------

const WORKBOOK_MAX_BYTES = 5 * 1024 * 1024;
const CHOOSE_WORKBOOK = 'Choose PSL’s Excel costing workbook (.xlsx, up to 5 MiB).';

/** A figure in naira without the symbol ("60,000"): the column heads say ₦. */
const figure = (value: string | null | undefined) => (value === null || value === undefined ? '—' : naira(value).replace('₦', ''));
const percent = (fraction: string | null | undefined) => (fraction === null || fraction === undefined ? '—' : `${fractionToPercent(fraction)}%`);

/** "7 Dec 2026, 14:20" in Lagos time. */
function uploadedAt(value: string): string {
  const parts = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Africa/Lagos' }).formatToParts(new Date(value));
  const at = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return `${at('day')} ${at('month')} ${at('year')}, ${at('hour')}:${at('minute')}`;
}

/**
 * "Upload workbook": choosing a file reads it on the server (nothing is stored), then a side panel lays it beside the rates in use.
 * "Use these rates" sends the same file with the revision this page was read at, and the rates go straight into use. Success is
 * said only by the page read again: the green line under the header.
 */
function useWorkbookUpload(caseId: string, read: CostingRuleRead, refresh: () => Promise<unknown>) {
  const input = useRef<HTMLInputElement>(null);
  const [checked, setChecked] = useState<{ file: File; check: WorkbookCheck } | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [problem, setProblem] = useState<Notice | null>(null);
  const [stale, setStale] = useState(false);
  const checking = useSetupWrite();
  const using = useSetupWrite();

  async function choose(file: File | undefined) {
    if (!file) return;
    setNotice(null);
    if (!/\.xlsx$/i.test(file.name) || file.size > WORKBOOK_MAX_BYTES) {
      setNotice({ tone: 'problem', text: CHOOSE_WORKBOOK });
      return;
    }
    const result = await checking.run(() => checkCostingWorkbook(caseId, file));
    if (!result) return;
    if (!result.ok) {
      setNotice(result.error.kind === 'too_large' || result.error.kind === 'unsupported' ? { tone: 'problem', text: CHOOSE_WORKBOOK } : failureNotice(result.error));
      return;
    }
    setProblem(null);
    setStale(false);
    setChecked({ file, check: result.value });
  }

  async function applyRates() {
    if (!checked) return;
    const result = await using.run(() => uploadCostingWorkbook(caseId, read.revision, checked.file));
    if (!result) return;
    if (!result.ok) {
      if (result.error.kind === 'stale') {
        setStale(true);
        setProblem({ tone: 'problem', text: `${result.error.message} The page now shows the latest. Cancel, then choose the file again.` });
        await refresh();
      } else if (isUncertain(result.error)) {
        setChecked(null);
        setNotice(failureNotice(result.error));
        await refresh();
      } else {
        setProblem(failureNotice(result.error));
      }
      return;
    }
    setChecked(null);
    await refresh();
    if (result.value.projects_waiting) setNotice({ tone: 'warning', text: 'The workbook is in use. Some projects need their costing setup refreshed.' });
  }

  const button = read.can_upload_workbook ? (
    <>
      {/* eslint-disable-next-line no-restricted-syntax -- the board's header button opens the chooser; the shared FileUpload draws a drop zone, not a button */}
      <input ref={input} type="file" hidden accept=".xlsx" aria-label="Costing workbook" onChange={(e) => { void choose(e.target.files?.[0]); e.target.value = ''; }} />
      <Button kind="secondary" icon="upload" busy={checking.busy} busyLabel="Checking…" onClick={() => input.current?.click()}>
        Upload workbook
      </Button>
    </>
  ) : null;

  const drawer = checked && (
    <Drawer
      title="Check the workbook"
      subline={`${checked.file.name} · rates for ${checked.check.period}`}
      onClose={() => setChecked(null)}
      className="crule-check"
      footer={
        <div className="crule-check__foot">
          <p className="crule-hint">These rates go straight into use. No second confirmation. We record you and this exact file.</p>
          <div className="crule-check__buttons">
            <Button kind="secondary" onClick={() => setChecked(null)}>Cancel</Button>
            <Button kind="primary" busy={using.busy} disabled={stale} onClick={() => void applyRates()}>Use these rates</Button>
          </div>
        </div>
      }
    >
      {problem && <Callout kind={problem.tone}>{problem.text}</Callout>}
      <WorkbookCheckView check={checked.check} />
    </Drawer>
  );
  return { button, drawer, notice };
}

function WorkbookCheckView({ check }: { check: WorkbookCheck }) {
  const inFile = check.roles.filter((role) => role.daily_rate !== null).length;
  const sentence = [
    check.rates_changed === 0 ? 'No daily rate changes.' : `${check.rates_changed} of ${inFile} daily rates change.`,
    check.assumptions_same
      ? `Margins, contingency${check.now_working_days === null ? '' : ' and working days'} are the same.`
      : 'Margins, contingency or working days change too: see below.',
  ].join(' ');
  const days = (value: number | null) => (value === null ? 'Not recorded' : String(value));
  return (
    <div className="crule-check__body">
      <p className="crule-check__summary">{sentence}</p>
      {/* eslint-disable-next-line no-restricted-syntax -- the board's two-column compare: row headers and a changed-row tint, which the shared Table has no place for */}
      <table className="crule-check__table">
        <caption><VisuallyHidden>Daily rates now and in the workbook</VisuallyHidden></caption>
        <thead>
          <tr><th scope="col">Role</th><th scope="col" className="crule-check__num">Now (₦)</th><th scope="col" className="crule-check__num">Workbook (₦)</th></tr>
        </thead>
        <tbody>
          {check.roles.map((role) => (
            <tr key={role.key} className={role.changed ? 'crule-check__changed' : undefined}>
              <th scope="row">{role.name}</th>
              <td className="crule-check__num">{role.now_rate === null ? 'New' : figure(role.now_rate)}</td>
              <td className="crule-check__num">{role.daily_rate === null ? 'Not in workbook' : figure(role.daily_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {/* eslint-disable-next-line no-restricted-syntax -- the same compare for the margins and working days */}
      <table className="crule-check__table">
        <caption><VisuallyHidden>Margins and working days now and in the workbook</VisuallyHidden></caption>
        <thead>
          <tr><th scope="col">Margins and working days</th><th scope="col" className="crule-check__num">Now</th><th scope="col" className="crule-check__num">Workbook</th></tr>
        </thead>
        <tbody>
          <tr className={check.now_working_days !== null && check.now_working_days !== check.working_days ? 'crule-check__changed' : undefined}>
            <th scope="row">Working days per month</th><td className="crule-check__num">{days(check.now_working_days)}</td><td className="crule-check__num">{check.working_days}</td>
          </tr>
          {check.margins.map((m) => (
            <tr key={m.key} className={m.now !== null && Number(m.now) !== Number(m.workbook) ? 'crule-check__changed' : undefined}>
              <th scope="row">{m.key === 'contingency' ? 'Contingency' : `${m.key === 'floor' ? 'Floor' : m.key === 'baseline' ? 'Baseline' : 'Standard'} margin`}</th>
              <td className="crule-check__num">{percent(m.now)}</td><td className="crule-check__num">{percent(m.workbook)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The green line under the header: which file is in use, who uploaded it and when, and what that upload changed. */
function InUseLine({ workbook }: { workbook: NonNullable<CostingRuleRead['workbook']> }) {
  const { changes } = workbook;
  const n = changes?.rates.length ?? 0;
  return (
    <div className="crule-inuse">
      <span>
        <strong>✓ In use from {workbook.filename}</strong> · uploaded by {workbook.uploaded_by} · {uploadedAt(workbook.uploaded_at)}
      </span>
      <span className="crule-inuse__side">
        {changes && <span>{n} {n === 1 ? 'rate' : 'rates'} changed · {changes.assumptions_same ? 'margins and contingency the same' : 'margins or contingency changed too'}</span>}
        {safeHref(workbook.download_url) && <a href={safeHref(workbook.download_url)!}>Download file</a>}
      </span>
    </div>
  );
}

/** Where the people and buttons were, while the rates on the page are an uploaded workbook's. */
function InUseNote({ filename }: { filename: string }) {
  return (
    <div className="crule-people">
      <span className="crule-label">IN USE FOR PSL</span>
      <span className="crule-done">✓ {filename}</span>
      <span className="crule-hint">No draft waiting. Editing any rate starts a draft; Finance approves it before it replaces this version.</span>
    </div>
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
      toast.show('Saved as a new draft. Finance has to approve it again.');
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

function Rates({ read, editor, changed, phone = false }: { read: CostingRuleRead; editor: Editor; changed: Map<string, string | null>; phone?: boolean }) {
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
    <div className={changed.size ? 'crule-rates crule-rates--marked' : 'crule-rates'}>
      {phone && (
        <div className="crule-rates__intro">
          <span>
            <strong>Daily rates.</strong> Edit, add or remove roles.
          </span>
        </div>
      )}
      <div className="crule-rates__head">
        <span className="crule-label">ROLE</span>
        {changed.size > 0 && <span />}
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
          marked={changed.size > 0}
          was={changed.has(r.key) ? { previous: changed.get(r.key) ?? null } : undefined}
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

function RateRow({ role, readOnly, described, focus, marked, was, onName, onRate, onRateBlur, onCommit, onRemove, canRemove }: {
  role: Draft['roles'][number];
  readOnly: boolean;
  described?: string;
  focus: boolean;
  /** The page is marking the rates a workbook changed: every row keeps a cell for the marker, so the rates stay in line. */
  marked: boolean;
  was?: { previous: string | null };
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
      {marked && (
        <span className="crule-was">
          {was && <Tag tone="agent">{was.previous === null ? 'New' : 'Changed'}</Tag>}
          {was?.previous != null && <s className="crule-was__old"><VisuallyHidden>Was </VisuallyHidden>{groupRate(was.previous)}</s>}
        </span>
      )}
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
      <p className="crule-margins__note">All amounts are in naira (₦). Changing any value clears Finance’s approval.</p>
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

/** Finance's approval, the only one (7 Dec 2026): who gave it and when, or who it waits for. */
function PersonLine({ c }: { c: Confirmation }) {
  return (
    <>
      <span className="crule-label">FINANCE · APPROVES</span>
      {c.status === 'confirmed' ? (
        <span className="crule-done">
          ✓ Approved by {c.by} · {c.at ? formatDayTime(c.at) : ''}
        </span>
      ) : (
        <span className="crule-wait">
          <strong>{c.people.length ? c.people.join(', ') : 'Finance'}</strong> · waiting for approval
        </span>
      )}
    </>
  );
}

/**
 * Finance's one button approves the draft and puts it in use (design engineer decision 7 Dec 2026, PSL to confirm): "Confirm and
 * approve" when Finance saved the draft too, "Approve and use" when someone else did. Everyone else sees who it waits for and no
 * button. An approved draft that is not yet in use keeps "Use for PSL" for the approver or Administration.
 */
function Actions({ caseId, read, refresh, phone = false }: { caseId: string; read: CostingRuleRead; refresh: () => Promise<unknown>; phone?: boolean }) {
  const { busy, run } = useSetupWrite();
  const [notice, setNotice] = useState<Notice | null>(null);
  const toast = useToast();
  const noteId = useId();
  const rule = read.rule;
  const approval = read.confirmations[0];
  const label = approval?.status === 'confirmed' ? 'Use for PSL' : rule?.saved_by_you ? 'Confirm and approve' : 'Approve and use';
  const send = async () => {
    if (!rule) return;
    setNotice(null);
    const result = await run(() => sendCommand(caseId, { action: 'use', revision: read.revision, rule_id: rule.id }));
    if (!result) return;
    if (!result.ok) {
      setNotice(failureNotice(result.error));
      return;
    }
    const { projects = [], rollout_error } = result.value;
    const refused = projects.filter(project => project.status === 'refused').length;
    const missing = projects.filter(project => project.status === 'needs_values').length;
    const next = await refresh();
    if (rollout_error || refused || missing) {
      const details = [rollout_error, refused && `${refused} refused`, missing && `${missing} need values`].filter(Boolean);
      toast.show(`Costing rule saved. Check the project rollout. ${details.join(' / ')}`, { kind: 'problem' });
      return;
    }
    // said only once the re-read shows it
    if (next && typeof next === 'object' && 'rule' in next) toast.show('PSL now uses this costing rule.');
  };
  return (
    <div className={phone ? 'crule-actions crule-actions--phone' : 'crule-actions'}>
      {read.can.use ? (
        <Button kind="primary" size="lg" block className="crule-use" busy={busy} aria-describedby={noteId} onClick={() => void send()}>
          {label}
        </Button>
      ) : (
        <strong>{read.use_reason ?? 'Waiting for Finance to approve.'}</strong>
      )}
      <span id={noteId} className="crule-hint crule-actions__note">
        The version in use keeps applying until then. {phone ? 'Records who approved and when.' : 'Records who approved it and the time. Nothing to upload.'}
      </span>
      {notice && <OutcomeNotice notice={notice} />}
    </div>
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
