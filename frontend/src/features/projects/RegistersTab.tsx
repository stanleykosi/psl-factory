'use client';

// SCR-11 Registers on the live sectioned project tab: Issues, Changes, Emergencies and RFPs, each with the count the server
// sends (`total`), a search and "Show more". The register and the search live in the URL; the page never does.
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Button, Link, ListToolbar, PriorityTag, Table, Tabs, Tag, useIsPhone, type Column } from '@/components';
import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';

import { ImportIssueWorkbookDrawer } from './ImportIssueWorkbookDrawer';
import { IssueWorkbookCard } from './IssueWorkbookCard';
import { MoreFooter } from './MoreFooter';
import { PANEL_ID } from './ProjectTabs';
import { RecordIssueDrawer } from './RecordIssueDrawer';
import { ageText, availableRegisters, knownPriority, NO_OWNER, parseSectionView, registerCountText, sectionSearch, selectedRegister, type RegisterId, type SectionItem, type SectionView } from './sectionsModel';
import { AsOf, NONE, TabEmpty, TabNoAccess, tabStateView } from './TabParts';
import { useFocusAfterMore } from './useFocusAfterMore';
import { useProjectSections } from './useProjectSections';

function Severity({ value }: { value: string | null }) {
  const priority = knownPriority(value);
  if (priority) return <PriorityTag priority={priority} />;
  return value ? <Tag tone="neutral">{value}</Tag> : NONE;
}

/** The owner as sent. A null owner is "Owner needed" on Issues (in signal ink) and not applicable ("—") on the other registers. */
function Owner({ value, issues }: { value: string | null; issues: boolean }) {
  const owner = value ?? (issues ? NO_OWNER : null);
  if (owner === null) return NONE;
  return owner === NO_OWNER ? <span className="ptabs__noowner">{owner}</span> : <>{owner}</>;
}

const rowKey = (row: SectionItem) => `${row.api_url ?? ''}|${row.record_id}`;

const dayOf = (at: string | null) => (at ? new Date(at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—');

/** 8 Dec 2026, Request a change: one row per change: its number, whether it adds or changes a module, who asked, when, the station it is at and its work. */
const changeColumns: Column<SectionItem>[] = [
  { key: 'reference', header: 'CHANGE', mono: true, cell: (row) => row.title },
  { key: 'what', header: 'WHAT', cell: (row) => row.detail ?? NONE },
  { key: 'by', header: 'LOGGED BY', cell: (row) => row.owner ?? NONE },
  { key: 'date', header: 'DATE', cell: (row) => dayOf(row.at) },
  { key: 'state', header: 'STAGE', cell: (row) => row.state },
  { key: 'work', header: 'WORK', cell: (row) => (row.work_id ? <Link href={`/work/${row.work_id}`}>Open the work</Link> : NONE) },
];

const columnsOf = (issues: boolean): Column<SectionItem>[] => [
  { key: 'reference', header: 'ISSUE', mono: true, cell: (row) => row.title },
  { key: 'what', header: 'WHAT', cell: (row) => row.detail ?? NONE },
  { key: 'severity', header: 'SEVERITY', cell: (row) => <Severity value={row.severity} /> },
  { key: 'owner', header: 'OWNER', cell: (row) => <Owner value={row.owner} issues={issues} /> },
  { key: 'state', header: 'STATE', cell: (row) => row.state },
  ...(issues ? [{ key: 'follow_up', header: 'FOLLOW-UP', cell: (row: SectionItem) => row.follow_up ?? NONE }] : []),
  { key: 'age', header: 'AGE', num: true, cell: (row) => ageText(row.age_days) },
];

/** SCR-11 phone: reference and severity, the WHAT text (else the reference), then "state · owner · age" without a part that reads "—". */
function RegisterCards({ rows, issues, changes }: { rows: SectionItem[]; issues: boolean; changes: boolean }) {
  return (
    <div role="list" className="ptabs__cards">
      {rows.map((row) => {
        const owner = row.owner ?? (issues ? NO_OWNER : null);
        const age = ageText(row.age_days);
        if (changes)
          return (
            <div key={rowKey(row)} role="listitem" className="ptabs__card">
              <span className="ptabs__cardhead">
                <span className="psl-mono ptabs__ref">{row.title}</span>
                <Tag tone="neutral">{row.state}</Tag>
              </span>
              <span className="ptabs__cardtitle">{row.detail ?? row.title}</span>
              <span className="ptabs__cardhint">{[row.owner ? `Asked by ${row.owner}` : null, row.at ? dayOf(row.at) : null].filter(Boolean).join(' · ')}</span>
              {row.work_id && <Link href={`/work/${row.work_id}`}>Open the work</Link>}
            </div>
          );
        return (
          <div key={rowKey(row)} role="listitem" className="ptabs__card">
            <span className="ptabs__cardhead">
              <span className="psl-mono ptabs__ref">{row.title}</span>
              <Severity value={row.severity} />
            </span>
            <span className="ptabs__cardtitle">{row.detail ?? row.title}</span>
            <span className="ptabs__cardhint">{[row.state, owner, age === '—' ? null : age].filter(Boolean).join(' · ')}</span>
            {issues && row.follow_up && <span className="ptabs__cardhint">{row.follow_up}</span>}
          </div>
        );
      })}
    </div>
  );
}

export function RegistersTab({ caseId, base }: { caseId: string; base: string }) {
  const phone = useIsPhone();
  const router = useRouter();
  const params = useSearchParams();
  const view = useMemo(() => parseSectionView(new URLSearchParams(params?.toString() ?? ''), 'registers'), [params]);
  const path = `${base}/registers`;
  const { state, more, showMore, retry } = useProjectSections(caseId, 'registers', view.q);
  const rowsRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef(view);
  useEffect(() => {
    viewRef.current = view;
  });

  const ready = state.status === 'ready' ? state : undefined;
  const available = useMemo(() => availableRegisters(ready?.sections ?? []), [ready]);
  const selected = selectedRegister(available, view.register);
  const section = ready && selected ? ready.sections.find((s) => s.key === selected.key) : undefined;
  const rows = section?.items ?? [];
  useFocusAfterMore(rowsRef, rows.length);

  // F-137: "Record an issue" opens the drawer; focus returns to the button when it closes.
  const [recording, setRecording] = useState(false);
  const recordRef = useRef<HTMLButtonElement>(null);
  const closeRecord = useCallback(() => {
    setRecording(false);
    requestAnimationFrame(() => recordRef.current?.focus());
  }, []);
  const [importing, setImporting] = useState(false);
  const closeImport = useCallback(() => {
    setImporting(false);
    requestAnimationFrame(() => recordRef.current?.focus());
  }, []);
  // 8 Dec 2026: a change is requested from Start work, with this project's change line open; focus returns to the button when it closes.
  const [requesting, setRequesting] = useState(false);
  const requestRef = useRef<HTMLButtonElement>(null);
  const closeRequest = useCallback(() => {
    setRequesting(false);
    requestAnimationFrame(() => requestRef.current?.focus());
  }, []);

  const navigate = useCallback((next: Partial<SectionView>) => router.replace(`${path}${sectionSearch({ ...viewRef.current, ...next })}`, { scroll: false }), [router, path]);

  // Search: the box keeps what the person typed; the URL takes the settled search (SearchField's pause).
  const [text, setText] = useState(view.q ?? '');
  const [syncedQ, setSyncedQ] = useState(view.q);
  if (view.q !== syncedQ) {
    setSyncedQ(view.q);
    if ((text.trim() || undefined) !== view.q) setText(view.q ?? '');
  }
  const applySearch = (value: string) => {
    const q = value.trim() || undefined;
    if (q !== viewRef.current.q) navigate({ q });
  };
  const clearSearch = () => {
    setText('');
    navigate({ q: undefined });
  };

  const word = selected?.word ?? 'issues';
  let body = tabStateView(state, { retry, signInPath: `${path}${sectionSearch(view)}` });
  if (ready) {
    const issues = selected?.id === 'issues';
    if (!selected || !section) body = <TabNoAccess />;
    else if (rows.length === 0)
      body = view.q ? (
        <TabEmpty
          action={
            <Button kind="secondary" onClick={clearSearch}>
              Clear search
            </Button>
          }
        >
          No {word} match &ldquo;{view.q}&rdquo;.
        </TabEmpty>
      ) : selected?.id === 'changes' ? (
        <TabEmpty
          action={
            <Button kind="secondary" onClick={() => setRequesting(true)}>
              Request a change
            </Button>
          }
        >
          No changes on this project yet.
        </TabEmpty>
      ) : (
        <TabEmpty>No {word} on this project yet.</TabEmpty>
      );
    else
      body = (
        <>
          <div ref={rowsRef} className="ptabs__rows">
            {phone ? <RegisterCards rows={rows} issues={issues} changes={selected.id === 'changes'} /> : <Table className="ptabs__table" tableClassName="ptabs__registers-table" caption={selected.label} columns={selected.id === 'changes' ? changeColumns : columnsOf(issues)} rows={rows} rowKey={rowKey} empty="" />}
          </div>
          <MoreFooter hasMore={section.has_more} busy={more === 'loading'} failed={more === 'error'} onMore={showMore} />
          <AsOf value={ready.asOf} />
          {issues && <p className="ptabs__note">Severity is set by the PM. Closing an issue needs QA and the PM; there is no separate approval.</p>}
        </>
      );
  }

  const countOf = (key: string) => ready?.sections.find((s) => s.key === key)?.total;
  const tabs = available.map((r) => ({ key: r.id as RegisterId, label: r.label, href: `${path}${sectionSearch({ register: r.id, q: view.q })}`, count: countOf(r.key) }));
  return (
    <>
      {selected && tabs.length > 0 && <Tabs label="Register" className="ptabs__registers" strip={phone} tabs={tabs} selected={selected.id} panelId={PANEL_ID} />}
      {selected?.id === 'issues' && <IssueWorkbookCard caseId={caseId} reloadList={retry} onUpload={() => setImporting(true)} />}
      {selected?.id === 'issues' && (
        <div className="ptabs__record">
          <Button ref={recordRef} kind="secondary" size={phone ? 'lg' : 'sm'} icon="plus" onClick={() => setRecording(true)}>
            Log an issue
          </Button>
        </div>
      )}
      {selected?.id === 'changes' && (rows.length > 0 || view.q) && (
        <div className="ptabs__record">
          <Button ref={requestRef} kind="secondary" size={phone ? 'lg' : 'sm'} icon="plus" onClick={() => setRequesting(true)}>
            Request a change
          </Button>
        </div>
      )}
      {requesting && <StartWorkDrawer prefill={{ line_key: 'pmo-change/v1', intake: {} }} caseId={caseId} onClose={closeRequest} />}
      {recording && <RecordIssueDrawer caseId={caseId} reloadList={retry} onClose={closeRecord} pathname={`${path}${sectionSearch(view)}`} />}
      {importing && <ImportIssueWorkbookDrawer caseId={caseId} reloadList={retry} onClose={closeImport} pathname={`${path}${sectionSearch(view)}`} />}
      <div role="search">
        <ListToolbar
          className="ptabs__toolbar"
          search={{ label: 'Search', placeholder: phone ? `Search ${word}` : `Search ${word} by title or reference`, value: text, onChange: setText, onSearch: applySearch }}
          resultText={selected && section ? registerCountText(selected, section.total) : ''}
        />
      </div>
      {body}
    </>
  );
}
