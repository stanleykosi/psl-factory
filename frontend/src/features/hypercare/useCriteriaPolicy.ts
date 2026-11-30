'use client';

// F-115B: the policy-configuration read for the hypercare criteria (GET /setup/{case}/policy-configurations?component=...), which
// says which review step this viewer may take next. It follows next_page up to four pages. A read sends nothing.
import { useCallback, useEffect, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';
import type { paths } from '@/api/live-schema';

type Page = paths['/api/v1/setup/{case_id}/policy-configurations']['get']['responses'][200]['content']['application/json'];
export type PolicyItem = Page['items'][number];
export type PolicyRead = { caseRevision: number; items: PolicyItem[] };
export const COMPONENT = 'D11.hypercare_criteria_ref';
export const MAX_PAGES = 4;

export async function readPolicy(caseId: string): Promise<PolicyRead> {
  const items: PolicyItem[] = [];
  let caseRevision = 0;
  let page: number | null = 1;
  for (let n = 0; page !== null && n < MAX_PAGES; n++) {
    const got: Page = await call(liveApi.GET('/api/v1/setup/{case_id}/policy-configurations', { params: { path: { case_id: caseId }, query: { component: COMPONENT, page } } }));
    caseRevision = got.case_revision;
    items.push(...got.items);
    page = got.next_page;
  }
  return { caseRevision, items };
}

/** The draft or validated version waiting for a review step: the newest one that is newer than the active criteria. */
export function pendingItem(items: PolicyItem[]): PolicyItem | null {
  const active = items.findIndex((i) => i.state === 'active');
  const newer = active === -1 ? items : items.slice(0, active);
  return newer.find((i) => i.state === 'draft' || i.state === 'validated') ?? null;
}

/** The step this viewer may take on an item, or null. Revoking is never offered here. */
export const nextStep = (item: PolicyItem | null): 'validated' | 'active' | null => {
  const step = item?.actions[0];
  return step === 'validated' || step === 'active' ? step : null;
};

export type PolicyState = { status: 'idle' | 'loading' | 'failed' } | ({ status: 'ready' } & PolicyRead);

/** Reads once when `enabled`; `refresh` reads again and resolves to the read, or null when it failed. */
export function useCriteriaPolicy(caseId: string, enabled: boolean) {
  const [state, setState] = useState<PolicyState>({ status: enabled ? 'loading' : 'idle' });
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  const refresh = useCallback(async (): Promise<PolicyRead | null> => {
    try {
      const got = await readPolicy(caseId);
      if (live.current) setState({ status: 'ready', ...got });
      return got;
    } catch {
      if (live.current) setState({ status: 'failed' });
      return null;
    }
  }, [caseId]);
  useEffect(() => {
    let stale = false;
    const load = async () => {
      try {
        const got = await readPolicy(caseId);
        if (!stale) setState({ status: 'ready', ...got });
      } catch {
        if (!stale) setState({ status: 'failed' });
      }
    };
    if (enabled) void load();
    return () => {
      stale = true;
    };
  }, [enabled, caseId]);
  return { state, refresh };
}
