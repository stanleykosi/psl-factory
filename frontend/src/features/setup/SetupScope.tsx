'use client';

// The company or workspace Setup is reading (F-74). The scopes are read once for all of Setup; a page then shows the company (or the
// workspace selector where a value is per project) above its own read, and the choice lives in the address.
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { createContext, Fragment, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';

import { ApiError } from '@/api/errors';
import { Callout, EmptyState, Select } from '@/components';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';

import { asApiError } from './read';
import { loadScopes, resolveCompany, resolveHome, resolveWorkspace, workspaceOptions, type ScopeData } from './scope';
import { useSetupRead } from './SetupFrame';

type ScopesState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; data: ScopeData };
type Store = { state: ScopesState; ensure: () => void; retry: () => void };
const ScopesContext = createContext<Store>({ state: { status: 'loading' }, ensure: () => {}, retry: () => {} });

/** Holds the one read of GET /setup/scopes for every Setup page; it starts only when a page asks for it. */
export function SetupScopeProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<ScopesState>({ status: 'loading' });
  const started = useRef(false);
  const run = useCallback(async () => {
    setState({ status: 'loading' });
    try {
      setState({ status: 'ready', data: await loadScopes() });
    } catch (error) {
      setState({ status: 'error', error: asApiError(error) });
    }
  }, []);
  const ensure = useCallback(() => {
    if (started.current) return;
    started.current = true;
    void run();
  }, [run]);
  return <ScopesContext.Provider value={{ state, ensure, retry: () => void run() }}>{children}</ScopesContext.Provider>;
}

export const NO_ACCESS = 'You don’t have access to this setup. Choose another.';
export const NO_SETTINGS = 'No company settings have been set up yet.';
export const NOTHING = 'Nothing to set up here yet.';

/** A workspace read answered 403 or 404: nothing else shows, and the selector above stays usable. */
export function NoAccessNote() {
  return <EmptyState title={NO_ACCESS}>{null}</EmptyState>;
}

export type SetupScope = { caseId: string; canConfigure: boolean; company?: string };

type Props = {
  /** Templates, Costing rule and Pre-sale decisions are the organisation's (5–6 Dec 2026): its home workspace holds them once, with no workspace to choose. */
  home?: boolean;
  children: (scope: SetupScope) => ReactNode;
};

export function ScopedPage({ home = false, children }: Props) {
  const { state, ensure, retry } = useContext(ScopesContext);
  const pathname = usePathname() ?? '/setup/rules';
  const router = useRouter();
  const params = useSearchParams();
  useEffect(ensure, [ensure]);
  useSetupRead(state.status);

  const data = state.status === 'ready' ? state.data : undefined;
  const company = data && !home ? resolveCompany(data, params.get('company')) : undefined;
  const move = (name: string, value: string, how: 'push' | 'replace') => {
    const next = new URLSearchParams(params.toString());
    next.set(name, value);
    router[how](`${pathname}?${next.toString()}`);
  };
  // No company (or one that is not the person's) in the address: the first company, written in place.
  const asked = params.get('company');
  const chosen = company?.company;
  const query = params.toString();
  useEffect(() => {
    if (chosen !== undefined && asked !== chosen) {
      const next = new URLSearchParams(query);
      next.set('company', chosen);
      router.replace(`${pathname}?${next.toString()}`);
    }
  }, [chosen, asked, query, pathname, router]);

  if (state.status === 'loading') return <LoadingState />;
  if (state.status === 'error') {
    if (state.error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
    return <WorkErrorCard message="We couldn’t load Setup. Your work is safe; nothing was changed." error={state.error} onRetry={retry} />;
  }
  const scopes = state.data;
  if (scopes.organisations.length === 0 && scopes.workspaces.length === 0) return <EmptyState title={NOTHING}>{null}</EmptyState>;

  const organisation = home ? resolveHome(scopes, params.get('company')) : undefined;
  if (organisation) {
    const companies = (scopes.homes ?? []).map((h) => h.organisation);
    // The home workspace's own name ('PSL · Organisation'), not the organisation's code ('psl'), when the scopes list it.
    const homeName = scopes.workspaces.find((w) => w.case_id === organisation.caseId)?.name ?? organisation.company;
    return (
      <>
        <div className="setup-scopebar">
          {companies.length > 1 ? (
            <Select
              label="Company"
              placeholder="Choose a company"
              options={companies.map((name) => ({ value: name, label: name }))}
              value={organisation.company}
              onChange={(name) => move('company', name, 'push')}
            />
          ) : (
            <p className="setup-scopebar__name">{homeName}</p>
          )}
        </div>
        <Fragment key={organisation.caseId}>{children({ caseId: organisation.caseId, canConfigure: false, company: organisation.company })}</Fragment>
      </>
    );
  }

  if (company) {
    return (
      <>
        <div className="setup-scopebar">
          {scopes.organisations.length > 1 ? (
            <Select
              label="Company"
              placeholder="Choose a company"
              options={scopes.organisations.map((name) => ({ value: name, label: name }))}
              value={company.company}
              onChange={(name) => move('company', name, 'push')}
            />
          ) : (
            <p className="setup-scopebar__name">{company.company}</p>
          )}
        </div>
        {scopes.limited && <Callout kind="info">Some company settings are not listed.</Callout>}
        {company.caseId === undefined ? (
          <EmptyState title={NO_SETTINGS}>{null}</EmptyState>
        ) : (
          <Fragment key={company.caseId}>{children({ caseId: company.caseId, canConfigure: company.canConfigure, company: company.company })}</Fragment>
        )}
      </>
    );
  }

  const workspace = resolveWorkspace(scopes, params.get('workspace'));
  return (
    <>
      <div className="setup-scopebar">
        {scopes.workspaces.length > 0 && (
          <Select
            label="Workspace"
            placeholder="Choose a workspace"
            options={workspaceOptions(scopes)}
            value={workspace.caseId}
            onChange={(caseId) => move('workspace', caseId, 'push')}
          />
        )}
      </div>
      {workspace.caseId === undefined ? <EmptyState title={NOTHING}>{null}</EmptyState> : <Fragment key={workspace.caseId}>{children({ caseId: workspace.caseId, canConfigure: workspace.canConfigure })}</Fragment>}
    </>
  );
}
