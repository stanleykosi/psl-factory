'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { expectResponse } from '@/api/validate';
import type { LiveTracking } from '@/api/types';

export type LiveTrackingState = { tracking: LiveTracking | null; error: ApiError | null };
const empty: LiveTrackingState = { tracking: null, error: null };

export function useLiveTracking(id: number, url: string | null, readAt: Date | null, onAccessLost: (error: ApiError) => void, revision?: number | null, caseId?: string) {
  const identity = url && readAt ? JSON.stringify([id, url, caseId, revision]) : null;
  const [state, setState] = useState({ identity, ...empty });
  if (state.identity !== identity) setState({ identity, ...empty });
  const request = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    if (!identity) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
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
      if ([401, 403, 404].includes(error.status)) onAccessLost(error);
      else setState(s => s.identity === identity ? { ...s, error } : s);
    }
  }, [id, identity, onAccessLost]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    return () => request.current?.abort();
  }, [load, readAt]);

  return { ...(identity && state.identity === identity ? state : empty), retry: load };
}
