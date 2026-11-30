'use client';

// GET /assistant/conversations: the person's conversations, newest first, at most 25, no paging and no total. `refresh`
// re-reads (after a send, or when a working conversation ends). A body without an `items` array is a load error, never "none".
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { fetchConversations } from './api';
import type { ConversationRow } from './types';

export type ListState =
  | { status: 'loading' }
  | { status: 'ready'; items: ConversationRow[]; asOf: string }
  | { status: 'signed_out' }
  | { status: 'error'; error: ApiError };

export function useConversationList() {
  const [state, setState] = useState<ListState>({ status: 'loading' });
  const seq = useRef(0);

  const refresh = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const page = await fetchConversations();
      if (mine !== seq.current) return;
      if (!Array.isArray(page?.items)) throw networkError();
      setState({ status: 'ready', items: page.items, asOf: page.as_of });
    } catch (thrown) {
      if (mine !== seq.current) return;
      const error = thrown instanceof ApiError ? thrown : networkError();
      // A failed refresh keeps the rows already shown.
      setState((current) => (error.kind === 'unauthenticated' ? { status: 'signed_out' } : current.status === 'ready' ? current : { status: 'error', error }));
    }
  }, []);

  useEffect(() => {
    // One read when the page opens; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
  }, [refresh]);

  const retry = useCallback(() => {
    setState({ status: 'loading' });
    void refresh();
  }, [refresh]);

  return { state, refresh, retry };
}
