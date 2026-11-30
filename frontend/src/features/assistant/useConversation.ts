'use client';

// GET /assistant/conversations/{id}, read again while any message is queued or running: 3 s for the first 5 reads, then
// 10 s, for at most 5 minutes (then "Still working" with a Reload). The timer waits while the tab is hidden and a read
// follows when it is visible again; it stops when nothing is working, on unmount and on a 401, 403 or 404. A failed poll
// keeps the last good data. Opening or reloading only reads: nothing here writes.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { fetchConversation } from './api';
import { isWorking } from './model';
import type { Conversation } from './types';

export const FAST_MS = 3000;
export const SLOW_MS = 10000;
export const FAST_READS = 5;
export const GIVE_UP_MS = 5 * 60 * 1000;

export type ConversationState =
  | { status: 'loading' }
  | { status: 'ready'; data: Conversation; refreshFailed: boolean }
  | { status: 'missing' }
  | { status: 'restricted' }
  | { status: 'signed_out' }
  | { status: 'error'; error: ApiError };

export function useConversation(id: string, onSettled?: () => void) {
  const [state, setState] = useState<ConversationState>({ status: 'loading' });
  const [gaveUp, setGaveUp] = useState(false);
  const data = useRef<Conversation | null>(null);
  const reading = useRef(false);
  const settled = useRef(onSettled);
  // When this run of polling began and how many polls it has made.
  const run = useRef<{ since: number; reads: number } | null>(null);
  useEffect(() => {
    settled.current = onSettled;
  });

  /** Reads once; answers the conversation read, or nothing when a read is already running or this one failed. */
  const read = useCallback(async (): Promise<Conversation | undefined> => {
    if (reading.current) return undefined;
    reading.current = true;
    try {
      const next = await fetchConversation(id);
      const was = data.current ? isWorking(data.current.messages) : false;
      data.current = next;
      setState({ status: 'ready', data: next, refreshFailed: false });
      if (was && !isWorking(next.messages)) settled.current?.();
      return next;
    } catch (thrown) {
      const error = thrown instanceof ApiError ? thrown : networkError();
      if (error.kind === 'unauthenticated') setState({ status: 'signed_out' });
      else if (error.kind === 'not_found') setState({ status: 'missing' });
      else if (error.kind === 'forbidden') setState({ status: 'restricted' });
      else if (data.current) setState({ status: 'ready', data: data.current, refreshFailed: true });
      else setState({ status: 'error', error });
      return undefined;
    } finally {
      reading.current = false;
    }
  }, [id]);

  useEffect(() => {
    // One read per opening; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void read();
  }, [read]);

  const working = state.status === 'ready' && isWorking(state.data.messages) && !gaveUp;
  useEffect(() => {
    if (!working) {
      run.current = null;
      return undefined;
    }
    run.current ??= { since: Date.now(), reads: 0 };
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const schedule = () => {
      if (stopped) return;
      const current = run.current!;
      if (Date.now() - current.since >= GIVE_UP_MS) {
        setGaveUp(true);
        return;
      }
      timer = setTimeout(async () => {
        if (document.visibilityState !== 'hidden') {
          current.reads += 1;
          await read();
        }
        schedule();
      }, current.reads < FAST_READS ? FAST_MS : SLOW_MS);
    };
    schedule();
    const onVisible = () => {
      if (document.visibilityState === 'visible') void read();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [working, read]);

  /** The person's Reload: one read, and polling starts afresh if the answer is still being made. */
  const reload = useCallback(async () => {
    setGaveUp(false);
    run.current = null;
    return read();
  }, [read]);

  const retry = useCallback(() => {
    setState({ status: 'loading' });
    void reload();
  }, [reload]);

  return { state, reload, retry, gaveUp: gaveUp && state.status === 'ready' && isWorking(state.data.messages) };
}
