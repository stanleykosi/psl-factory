'use client';

// The Setup frame (SCR-13-desktop-rules): SETUP eyebrow, title and the eight-tab bar, plus the pieces every Setup
// view shares (the destination gate, the read states, the phone bar's back link). Tabs are route links with
// aria-current (Assumption A-7); badges show only the counts the API sends.
import { usePathname, useSearchParams } from 'next/navigation';
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

import { EmptyState, PageGate, PageTitle, Tabs, usePagedRows, type PageSize } from '@/components';
import type { Me } from '@/api/types';
import { useMe, usePhoneBack } from '@/shell/AppShell';
import { hasDestination, visibleDestinations } from '@/shell/destinations';
import { NotOpenState } from '@/shell/FrameStates';

import './setup.css';

export type SetupTab = 'roles' | 'rules' | 'finance-rules' | 'costing-rule' | 'pre-sale' | 'delegation' | 'who-does-what' | 'payroll-visibility' | 'staff' | 'templates' | 'execution-settings' | 'your-team' | 'accounting-connection' | 'business-units';

export const SETUP_TABS: readonly { key: SetupTab; label: string; href: string }[] = [
  { key: 'roles', label: 'Roles', href: '/setup/roles' },
  { key: 'accounting-connection', label: 'Accounting connection', href: '/setup/accounting-connection' },
  // 15 Dec 2026: PSL Group's business units, fixed and set by an administrator (SaaS is connected to the PM line).
  { key: 'business-units', label: 'Business units', href: '/setup/business-units' },
  { key: 'rules', label: 'Rules', href: '/setup/rules' },
  // 29 Dec 2026: the page messages send people to ('Setup › Finance rules').
  { key: 'finance-rules', label: 'Finance rules', href: '/setup/rules/finance' },
  { key: 'costing-rule', label: 'Costing rule', href: '/setup/costing-rule' },
  // 4 Dec 2026: who assigns received bids and who records bid outcomes, set once for the organisation.
  { key: 'pre-sale', label: 'Pre-sale decisions', href: '/setup/pre-sale' },
  { key: 'delegation', label: 'Delegation', href: '/setup/delegation' },
  { key: 'who-does-what', label: 'Who does what', href: '/setup/who-does-what' },
  { key: 'payroll-visibility', label: 'Payroll visibility', href: '/setup/payroll-visibility' },
  { key: 'staff', label: 'Staff accounts', href: '/setup/staff' },
  { key: 'templates', label: 'Templates', href: '/setup/templates' },
  // 6 Dec 2026: what every line's agent work runs on, organisation-wide (read only for now).
  { key: 'execution-settings', label: 'Execution settings', href: '/setup/execution-settings' },
  // 5 Dec 2026: the one tab a team lead who is not an administrator sees (their own team's members and invitations).
  { key: 'your-team', label: 'Your team', href: '/setup/your-team' },
];

/** Tabs a team lead who is not an administrator may open: the server still refuses any edit the lead has no authority for. */
const LEAD_TABS: readonly SetupTab[] = ['your-team', 'accounting-connection', 'rules', 'who-does-what', 'costing-rule', 'pre-sale'];

/** The tabs for this person: an administrator sees the eight; a team lead without that role sees their own team and the read tabs, and Finance rules
 * when they are the Finance Lead. Another lead who follows a link to that page (`current`) still sees which page it is. */
export function tabsFor(me: Pick<Me, 'positions'>, current?: SetupTab): readonly (typeof SETUP_TABS)[number][] {
  const admin = me.positions.some((p) => p.role === 'admin');
  const lead = me.positions.some((p) => p.mode === 'lead');
  if (admin || !lead) return SETUP_TABS.filter((t) => t.key !== 'your-team');
  const finance = current === 'finance-rules' || me.positions.some((p) => p.role === 'finance-lead' && p.mode === 'lead');
  return SETUP_TABS.filter((t) => LEAD_TABS.includes(t.key) || (finance && t.key === 'finance-rules'));
}

/** "?company=…" or "?workspace=…" as the address holds them, so a tab link keeps the choice (F-74); empty when neither is there. */
export function useKeptQuery(): string {
  const params = useSearchParams();
  const kept = new URLSearchParams();
  for (const name of ['company', 'workspace']) {
    const value = params.get(name);
    if (value) kept.set(name, value);
  }
  const text = kept.toString();
  return text ? `?${text}` : '';
}

export function SetupFrame({ current, rolesMissing, notSet, query = '', tabs = SETUP_TABS }: { current: SetupTab; rolesMissing?: number; notSet?: number; query?: string; tabs?: readonly (typeof SETUP_TABS)[number][] }) {
  const badges: Partial<Record<SetupTab, number | undefined>> = { roles: rolesMissing, rules: notSet };
  return (
    <>
      <p className="psl-crumb setup-eyebrow">SETUP</p>
      <PageTitle size={34}>Roles, rules and delegation</PageTitle>
      <Tabs label="Setup" tabs={tabs.map((tab) => ({ ...tab, href: `${tab.href}${query}`, count: badges[tab.key] }))} selected={current} className="setup-tabs" />
    </>
  );
}

/** What a Setup tab's page reports about its own read; the frame around the tabs follows it (INV-ACCESS). */
type SetupRead = { status: 'loading' | 'ready' | 'error'; counts?: { rolesMissing?: number; notSet?: number } };
const SetupReadContext = createContext<(read: SetupRead) => void>(() => {});

/** Tabs without a screen yet draw the frame on a phone too, as their page does; the other tabs draw it on desktop only. */
const PHONE_FRAME: SetupTab[] = ['roles', 'business-units', 'costing-rule', 'pre-sale', 'payroll-visibility', 'staff', 'your-team', 'accounting-connection', 'finance-rules'];

/**
 * The layout of the Setup tabs: the frame stays across a tab change and only the tab's body loads. The frame shows only
 * once a Setup read has allowed it, and goes when a later read fails or loses access; a tab count not read yet is blank.
 */
export function SetupLayoutFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? '';
  const query = useKeptQuery();
  const me = useMe();
  // the longest matching address: the Rules tab's own path is the start of the Finance rules one
  const tab = SETUP_TABS.filter((t) => pathname === t.href || pathname.startsWith(`${t.href}/`)).sort((a, b) => b.href.length - a.href.length)[0]?.key ?? 'rules';
  const tabs = tabsFor(me, tab);
  const [frame, setFrame] = useState<{ open: boolean; rolesMissing?: number; notSet?: number }>({ open: false });
  const report = useCallback((read: SetupRead) => {
    setFrame((prev) => {
      if (read.status === 'error') return prev.open || prev.rolesMissing !== undefined || prev.notSet !== undefined ? { open: false } : prev;
      if (read.status === 'loading') return prev;
      const next = { open: true, ...(read.counts ?? { rolesMissing: prev.rolesMissing, notSet: prev.notSet }) };
      return prev.open && prev.rolesMissing === next.rolesMissing && prev.notSet === next.notSet ? prev : next;
    });
  }, []);
  return (
    <SetupGate>
      {/* one skeleton per tab: the tab's reads hold it, then the frame and the tab's body draw together */}
      <PageGate key={tab}>
        <SetupReadContext.Provider value={report}>
          {frame.open && (
            <div className={PHONE_FRAME.includes(tab) ? 'setup-page setup-frame' : 'setup-page setup-frame setup-frame--desktop'}>
              <SetupFrame current={tab} rolesMissing={frame.rolesMissing} notSet={frame.notSet} query={query} tabs={tabs} />
            </div>
          )}
          {children}
        </SetupReadContext.Provider>
      </PageGate>
    </SetupGate>
  );
}

/** A Setup tab's page tells the frame how its read stands (before the first paint, so the frame never flashes in or out). */
export function useSetupRead(status: SetupRead['status'], counts?: SetupRead['counts']) {
  const report = useContext(SetupReadContext);
  const { rolesMissing, notSet } = counts ?? {};
  const hasCounts = counts !== undefined;
  useLayoutEffect(() => report({ status, counts: hasCounts ? { rolesMissing, notSet } : undefined }), [report, status, hasCounts, rolesMissing, notSet]);
}

/** The setup destination gate: without it nothing below renders and no Setup call is made. */
export function SetupGate({ children }: { children: ReactNode }) {
  const me = useMe();
  if (!hasDestination(me, 'setup')) return <NotOpenState first={visibleDestinations(me.destinations)[0]} />;
  return <>{children}</>;
}

/** "← Setup" in the phone bar, to Setup rules until a phone Setup home is drawn (D-68(c)), with the board's mono note. */
export function useSetupPhoneBack(note?: string) {
  usePhoneBack({ label: 'Setup', href: `/setup/rules${useKeptQuery()}`, note });
}

export function RulesEmpty() {
  return <EmptyState title="No rules to show.">Rules your role may read will appear here.</EmptyState>;
}

/** What the paging window reads of a list state; rules, templates and delegations all fit it. */
export type PagedState<T> = { status: 'loading' | 'error' } | { status: 'ready'; items: T[]; nextCursor?: string; more: 'idle' | 'loading' | 'failed' };

/** The paging window over a setup list (10 rows first, grown in place by the footer) and what to say beside it. */
export function useSetupPaging<T>(state: PagedState<T>, loadMore: (limit: PageSize) => Promise<void>, noun = 'rules') {
  const ready = state.status === 'ready' ? state : undefined;
  const [pressed, setPressed] = useState(false);
  const { rows, paging } = usePagedRows({
    items: ready?.items ?? [],
    next: Boolean(ready?.nextCursor),
    busy: ready?.more === 'loading',
    failed: ready?.more === 'failed',
    loadMore: (limit) => void loadMore(limit),
  });
  const total = ready?.items.length ?? 0;
  return {
    items: rows,
    paging: { ...paging, onMore: () => { setPressed(true); paging.onMore(); } },
    notes: { failed: ready?.more === 'failed', last: Boolean(ready) && !paging.hasMore, pressed, total, noun },
  };
}

type Notes = ReturnType<typeof useSetupPaging>['notes'];

/** A failed page keeps the loaded rows and says so; after the last Show more the end of the list takes focus. */
export function PagingNotes({ notes }: { notes: Notes }) {
  const end = useRef<HTMLSpanElement>(null);
  const done = notes.pressed && notes.last;
  // The last Show more unmounts its own button, which would drop focus to the page top; the end of the list takes it (QA-3-1).
  useEffect(() => {
    if (done) end.current?.focus();
  }, [done]);
  return (
    <>
      {done && (
        <span ref={end} tabIndex={-1} className="cmp-sr">
          All {notes.total} {notes.noun} are shown.
        </span>
      )}
    </>
  );
}
