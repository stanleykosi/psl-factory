'use client';

// One read for a Setup view: loading, ready or the error, with Retry and a quiet re-read that keeps what is shown unless access was lost.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

export const asApiError = (error: unknown) => (error instanceof ApiError ? error : networkError());
/** 403 and 404 look the same to the person: the workspace is not theirs (INV-ACCESS). */
export const noAccess = (error: ApiError) => error.kind === 'forbidden' || error.kind === 'not_found';
const ACCESS_LOST = new Set<ApiError['kind']>(['unauthenticated', 'forbidden', 'not_found']);

export type ReadState<T> = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; data: T };

export function useRead<T>(load: () => Promise<T>, initial?: T) {
  const [state, setState] = useState<ReadState<T>>(() => (initial !== undefined ? { status: 'ready', data: initial } : { status: 'loading' }));
  const loader = useRef(load);
  const seeded = useRef(initial !== undefined);
  useEffect(() => {
    loader.current = load;
  });

  const retry = useCallback(async () => {
    setState({ status: 'loading' });
    try {
      setState({ status: 'ready', data: await loader.current() });
    } catch (error) {
      setState({ status: 'error', error: asApiError(error) });
    }
  }, []);

  useEffect(() => {
    if (seeded.current) {
      seeded.current = false;
      return;
    }
    // One read per opened view; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void retry();
  }, [retry]);

  /** Re-reads. A failed read keeps what is on screen unless access was lost; it answers the data or the error. */
  const refresh = useCallback(async (): Promise<T | ApiError> => {
    try {
      const data = await loader.current();
      setState({ status: 'ready', data });
      return data;
    } catch (error) {
      const apiError = asApiError(error);
      if (ACCESS_LOST.has(apiError.kind)) setState({ status: 'error', error: apiError });
      return apiError;
    }
  }, []);

  return { state, retry, refresh, set: setState };
}
