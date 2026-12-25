'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { expectResponse, nonempty, revision } from '@/api/validate';
import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { LiveWorkItem } from '@/api/types';
import { POLL_MS } from '../useWorkItem';

import { needsPolling } from './model';

const ACCESS_LOST = new Set<ApiError['kind']>(['unauthenticated', 'forbidden', 'not_found']);

export type VerifyItem = (item: LiveWorkItem) => Promise<boolean>;

export type LiveWorkItemState =
  | { status: 'loading' }
  | { status: 'error'; error: ApiError }
  | { status: 'ready'; item: LiveWorkItem; loadedAt: Date; refreshFailed: boolean };

/** GET /work/{id}. Re-read every 5 s while the item is being watched or processing and the tab is visible; otherwise one read.
 *  A failed poll keeps the last good item; lost access replaces it and stops polling. */
export function useLiveWorkItem(id: number) {
  const [state, setState] = useState<LiveWorkItemState>({ status: 'loading' });

  const generation = useRef(0);
  const active = useRef<AbortController | null>(null);
  const denied = useRef(false);
  const checking = useRef(0);   // reloads still checking their panel: a poll would supersede them, and a save would read as unverified
  const invalidate = useCallback(() => {
    generation.current++;
    active.current?.abort();
    active.current = null;
  }, []);
  const lose = useCallback((error: ApiError) => {
    denied.current = true;
    invalidate();
    setState({ status: 'error', error });
  }, [invalidate]);

  // Initial reads, retries, polls and post-write reloads share one lifetime.
  const read = useCallback(async (initial: boolean, verify?: VerifyItem): Promise<LiveWorkItem | null> => {
    if (denied.current && !initial) return null;
    invalidate();
    const ticket = generation.current;
    const request = new AbortController();
    active.current = request;
    if (initial) {
      denied.current = false;
      setState({ status: 'loading' });
    }
    try {
      const item = await call(liveApi.GET('/api/v1/work/{work_id}', {
        params: { path: { work_id: id } }, signal: request.signal,
      }));
      if (ticket !== generation.current) return null;
      expectResponse(item.id === id && nonempty(item.case_id) && nonempty(item.state) &&
        (item.revision === null || revision(item.revision)) && (item.case_revision === null || revision(item.case_revision)) &&
        Array.isArray(item.actions) && Array.isArray(item.panels) && item.panels.every(p => nonempty(p?.key) && nonempty(p.url)));
      // Start verification on this exact response before publishing it. The mounted panel joins the same read.
      const verified = typeof verify === 'function' ? verify(item) : undefined;
      active.current = null;
      setState({ status: 'ready', item, loadedAt: new Date(), refreshFailed: false });
      if (verified) {
        checking.current++;
        try {
          if (!(await verified)) return null;
        } finally {
          checking.current--;
        }
      }
      return ticket === generation.current ? item : null;
    } catch (caught) {
      if (ticket !== generation.current) return null;
      const error = caught instanceof ApiError ? caught : networkError();
      if (ACCESS_LOST.has(error.kind)) lose(error);
      else {
        generation.current++;
        active.current = null;
        setState((s) => !initial && s.status === 'ready' ? { ...s, refreshFailed: true } : { status: 'error', error });
      }
      return null;
    }
  }, [id, invalidate, lose]);

  const load = useCallback(() => read(true), [read]);
  const reload = useCallback((verify?: VerifyItem) => read(false, verify), [read]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    return () => {
      denied.current = true;
      invalidate();
    };
  }, [load, invalidate]);

  const polling = state.status === 'ready' && needsPolling(state.item);

  useEffect(() => {
    if (!polling) return;
    let watching = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const schedule = () => {
      clearTimeout(timer);
      timer = document.visibilityState === 'visible' ? setTimeout(() => void poll(), POLL_MS) : undefined;
    };
    const poll = async () => {
      if (!watching || denied.current) return;
      // a read in flight (a save's own re-read) is left to finish
      if (!active.current && !checking.current) await reload();
      if (watching) schedule();
    };

    schedule();
    document.addEventListener('visibilitychange', schedule);
    return () => {
      watching = false;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', schedule);
    };
  }, [polling, reload]);

  return { state, retry: load, reload, lose };
}
