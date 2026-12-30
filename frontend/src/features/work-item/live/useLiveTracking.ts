'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { expectResponse } from '@/api/validate';
import type { LiveTracking } from '@/api/types';

export type LiveTrackingState = { tracking: LiveTracking | null; error: ApiError | null };
const empty: LiveTrackingState = { tracking: null, error: null };
/** A tracking read still unanswered after this long no longer holds back the next one. */
const STUCK_MS = 60_000;

export function useLiveTracking(id: number, url: string | null, readAt: Date | null, onAccessLost: (error: ApiError) => void, revision?: number | null, caseId?: string) {
  const identity = url && readAt ? JSON.stringify([id, url, caseId, revision]) : null;
  const [state, setState] = useState({ identity, ...empty });
  if (state.identity !== identity) setState({ identity, ...empty });
  // The read still on its way: a poll of the same record lets it finish and is read once after it.
  const request = useRef<{ controller: AbortController; identity: string; since: number; again: boolean } | null>(null);
  const load = useCallback(async () => {
    if (!identity) return;
    const current = request.current;
    if (current?.identity === identity && Date.now() - current.since < STUCK_MS) {
      current.again = true;
      return;
    }
    current?.controller.abort();
    const controller = new AbortController();
    const own = { controller, identity, since: 0, again: false };
    request.current = own;
    do {
      own.since = Date.now();
      own.again = false;
      try {
        const tracking = await call(liveApi.GET('/api/v1/work/{work_id}/tracking', {
          params: { path: { work_id: id } }, signal: controller.signal, cache: 'no-store',
        }));
        if (controller.signal.aborted) return;
        expectResponse(tracking.work_id === id);
        setState({ identity, tracking, error: null });
      } catch (caught) {
        if (controller.signal.aborted) return;
        const error = caught instanceof ApiError ? caught : networkError();
        if ([401, 403, 404].includes(error.status)) {
          request.current = null;
          onAccessLost(error);
          return;
        }
        setState(s => s.identity === identity ? { ...s, error } : s);
      }
    } while (own.again);
    if (request.current === own) request.current = null;
  }, [id, identity, onAccessLost]);

  // A read belongs to its identity: another record, or leaving the page, drops it.
  useEffect(() => () => {
    request.current?.controller.abort();
    request.current = null;
  }, [load]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, readAt]);

  return { ...(identity && state.identity === identity ? state : empty), retry: load };
}
