'use client';

// F-108: the two hooks the payroll pages share. `useLoad` holds one read in component state only: nothing is written to a cache or to
// storage, and the answer goes with the component. `usePayrollWrites` is the one sender: one write at a time, a press sends once, a
// lost answer or 5xx locks that scope until the page is reloaded (the write may have happened), and a definite answer gives the next
// press a new key. Success is said only from the re-read the caller supplies.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';
import { newIdempotencyKey } from '@/features/start-work/intake';
import { useScopedWriteLock } from '@/features/workspace/useWriteLock';

import { failureOf, TEXT } from './model';

export type Load<T> = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; data: T };
export const asError = (error: unknown): ApiError => (error instanceof ApiError ? error : networkError());

export function transient(error: unknown): boolean {
  return error instanceof ApiError && (error.kind === 'network' || error.status === 429 || error.status >= 500);
}

export function accessLost(error: ApiError): boolean {
  return [401, 403, 404].includes(error.status);
}

/** A later read or access loss invalidates every earlier answer, including after unmount. */
export function useLoad<T>(read: () => Promise<T>, onDenied?: (error: ApiError) => void) {
  const [state, setState] = useState<Load<T>>({ status: 'loading' });
  const [pending, setPending] = useState(false);
  const generation = useRef(0);
  const fail = useCallback((error: ApiError) => {
    generation.current++;
    setPending(false);
    setState({ status: 'error', error });
    if (accessLost(error)) onDenied?.(error);
  }, [onDenied]);

  const reload = useCallback(async (keep = true): Promise<T | null> => {
    const ticket = ++generation.current;
    setPending(true);
    if (!keep) setState({ status: 'loading' });
    try {
      const data = await read();
      if (ticket !== generation.current) return null;
      setState({ status: 'ready', data });
      setPending(false);
      return data;
    } catch (error) {
      if (ticket !== generation.current) return null;
      if (keep && transient(error)) {
        setPending(false);
        setState((now) => now.status === 'ready' ? now : { status: 'error', error: asError(error) });
      } else fail(asError(error));
      return null;
    }
  }, [read, fail]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reload(false);
    return () => { generation.current++; };
  }, [reload]);

  return { state, reload: useCallback(() => reload(), [reload]), pending, fail,
    signedOut: state.status === 'error' && state.error.status === 401 };
}

export type Notice = { scope: string; kind: 'success' | 'error'; text: string; fields: Record<string, string> };
/** How a press ended: 'sent' accepted, 'refused' answered and did not happen, 'unknown' it may have happened, 'skipped' nothing was sent. */
export type Outcome = 'sent' | 'refused' | 'unknown' | 'skipped';

export function usePayrollWrites(scope: string, reload: () => Promise<unknown | null>, onDenied?: (error: ApiError) => void) {
  const lock = useScopedWriteLock(`payroll:${scope}`);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const keys = useRef(new Map<string, string>());

  /** Sends `send` once. `confirm` runs after the re-read and returns the words of success, or null when the change is not seen. */
  async function run<T>(token: string, send: (key: string) => Promise<T>, confirm: (result: T, fresh: unknown) => string | null): Promise<{ outcome: Outcome; result?: T }> {
    if (lock.locked.has(token) || !lock.begin(token)) return { outcome: 'skipped' };
    setNotice(null);
    try {
      let key = keys.current.get(token);
      if (!key) {
        key = newIdempotencyKey();
        keys.current.set(token, key);
      }
      let result: T;
      try {
        result = await send(key);
      } catch (caught) {
        const error = asError(caught);
        if (accessLost(error)) onDenied?.(error);
        const failure = failureOf(error);
        if (failure.kind === 'signed_out') {
          setSignedOut(true);
          return { outcome: 'refused' };
        }
        if (failure.kind === 'uncertain') {
          // it may have happened: the key stays and the press is closed until the page is reloaded
          lock.lock(token);
          setNotice({ scope: token, kind: 'error', text: failure.text, fields: {} });
          await reload();
          return { outcome: 'unknown' };
        }
        keys.current.delete(token);
        setNotice({ scope: token, kind: 'error', text: failure.text, fields: failure.fields });
        if (failure.kind === 'changed' || failure.kind === 'invalid') await reload();
        return { outcome: 'refused' };
      }
      keys.current.delete(token);
      const fresh = await reload();
      if (fresh === null) setNotice({ scope: token, kind: 'error', text: TEXT.unreadable, fields: {} });
      else {
        const done = confirm(result, fresh);
        setNotice({ scope: token, kind: done ? 'success' : 'error', text: done ?? 'Sent, but it isn’t on the page yet. Check the page before trying again.', fields: {} });
      }
      return { outcome: 'sent', result };
    } finally {
      lock.end();
    }
  }

  return { run, notice, pending: lock.pending, locked: lock.locked, signedOut, clear: () => setNotice(null) };
}
