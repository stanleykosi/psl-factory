'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { readAwaiting, readDisclosure, readList } from './correctionsApi';
import type { Awaiting, HrDisclosure, HrList } from './types';

export type CorrectionsState =
  | { status: 'loading' }
  | { status: 'error'; error: ApiError }
  | { status: 'ready'; list: HrList; readAt: Date; awaiting: Awaiting[]; refreshFailed: boolean };

const asApiError = (error: unknown) => (error instanceof ApiError ? error : networkError());

/** One read of the waiting list and of the handoffs per page open and after a press (no polling). A failed refresh keeps the last good data and says so. */
export function useCorrections(caseId: string) {
  const [state, setState] = useState<CorrectionsState>({ status: 'loading' });
  const seq = useRef(0);

  const read = useCallback(async () => {
    // the handoff read may fail alone: the page then simply has no Finance section; a sign-out still shows
    const [list, awaiting] = await Promise.all([
      readList(caseId),
      readAwaiting(caseId).catch((e) => {
        if (e instanceof ApiError && e.kind === 'unauthenticated') throw e;
        return [] as Awaiting[];
      }),
    ]);
    return { list, awaiting };
  }, [caseId]);

  const load = useCallback(async () => {
    const mine = ++seq.current;
    setState({ status: 'loading' });
    try {
      const body = await read();
      if (mine === seq.current) setState({ status: 'ready', ...body, readAt: new Date(), refreshFailed: false });
    } catch (error) {
      if (mine === seq.current) setState({ status: 'error', error: asApiError(error) });
    }
  }, [read]);

  useEffect(() => {
    // The effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  /** Re-reads after a press; resolves true when the read landed. */
  const reload = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const body = await read();
      if (mine === seq.current) setState({ status: 'ready', ...body, readAt: new Date(), refreshFailed: false });
      return true;
    } catch (error) {
      const e = asApiError(error);
      if (mine === seq.current) setState((prev) => (e.kind === 'unauthenticated' || prev.status !== 'ready' ? { status: 'error', error: e } : { ...prev, refreshFailed: true }));
      return false;
    }
  }, [read]);

  /** One awaiting item replaced by its own re-read (null removes it). */
  const replaceAwaiting = useCallback((workId: number, item: Awaiting | null) => {
    setState((prev) => (prev.status !== 'ready' ? prev : { ...prev, awaiting: prev.awaiting.flatMap((a) => (a.workId !== workId ? [a] : item ? [item] : [])) }));
  }, []);

  return { state, retry: load, reload, replaceAwaiting };
}

export type DisclosureState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; body: HrDisclosure };

/** The disclosure behind one opened correction. `reload` resolves to the new body, or null when the read failed (the old one stays). */
export function useDisclosure(caseId: string, contractId: number) {
  const [state, setState] = useState<DisclosureState>({ status: 'loading' });
  const seq = useRef(0);

  useEffect(() => {
    const mine = ++seq.current;
    readDisclosure(caseId, contractId).then(
      (body) => mine === seq.current && setState({ status: 'ready', body }),
      (error) => mine === seq.current && setState({ status: 'error', error: asApiError(error) }),
    );
  }, [caseId, contractId]);

  const reload = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const body = await readDisclosure(caseId, contractId);
      if (mine === seq.current) setState({ status: 'ready', body });
      return body;
    } catch {
      return null;
    }
  }, [caseId, contractId]);

  return { state, reload };
}
