'use client';

// The templates of one workspace: the first page, then "Show more" pages appended in order from the cursor the read returned. A refresh
// (after a replacement) re-reads the first page and drops the later ones.
import { useCallback, useState } from 'react';

import { ApiError } from '@/api/errors';

import { readTemplates, type TemplateItem, type TemplatesRead } from './api';
import { asApiError, useRead } from './read';
import type { PagedState } from './SetupFrame';

type More = { items: TemplateItem[]; cursor: string | null | undefined; status: 'idle' | 'loading' | 'failed' };
const NONE: More = { items: [], cursor: undefined, status: 'idle' };

export function useTemplates(caseId: string) {
  const first = useRead(() => readTemplates(caseId));
  const [more, setMore] = useState<More>(NONE);
  const { state, retry: retryFirst, refresh: refreshFirst, set } = first;

  const retry = useCallback(async () => {
    setMore(NONE);
    await retryFirst();
  }, [retryFirst]);
  const refresh = useCallback(async (): Promise<TemplatesRead | ApiError> => {
    const read = await refreshFirst();
    if (!(read instanceof ApiError)) setMore(NONE);
    return read;
  }, [refreshFirst]);

  const page = state.status === 'ready' ? state.data : undefined;
  const cursor = more.cursor === undefined ? page?.cursor : more.cursor;
  const loadMore = useCallback(async () => {
    if (!cursor || more.status === 'loading') return;
    setMore((m) => ({ ...m, status: 'loading' }));
    try {
      const next = await readTemplates(caseId, cursor);
      setMore((m) => ({ items: [...m.items, ...next.items], cursor: next.cursor, status: 'idle' }));
    } catch (error) {
      const failure = asApiError(error);
      if (failure.kind === 'unauthenticated') set({ status: 'error', error: failure });
      else setMore((m) => ({ ...m, status: 'failed' }));
    }
  }, [caseId, cursor, more.status, set]);

  const paged: PagedState<TemplateItem> = page
    ? { status: 'ready', items: [...page.items, ...more.items], nextCursor: cursor ?? undefined, more: more.status }
    : { status: state.status === 'error' ? 'error' : 'loading' };
  return { state, paged, page, retry, refresh, loadMore };
}
