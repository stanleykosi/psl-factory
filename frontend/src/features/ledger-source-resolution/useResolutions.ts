'use client';

// F-104B: the resolutions read: once on mount and after every write (the caller asks), never by a timer. A failed read keeps the
// last good data out of sight: the block says so with Try again and part 1's panel is not touched.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { readResolutions } from './resolutionApi';
import type { Resolutions } from './resolutionModel';

export type ReadState = { status: 'loading' } | { status: 'ready'; data: Resolutions } | { status: 'error'; error: ApiError };

export function useResolutions(caseId: string) {
  const [state, setState] = useState<ReadState>({ status: 'loading' });
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  /** Reads again; resolves to the data, or null when the read failed. */
  const load = useCallback(async (): Promise<Resolutions | null> => {
    try {
      const data = await readResolutions(caseId);
      if (alive.current) setState({ status: 'ready', data });
      return data;
    } catch (caught) {
      if (alive.current) setState({ status: 'error', error: caught instanceof ApiError ? caught : networkError() });
      return null;
    }
  }, [caseId]);
  // the first read, on mount
  useEffect(() => {
    let active = true;
    readResolutions(caseId)
      .then((data) => active && setState({ status: 'ready', data }))
      .catch((caught) => active && setState({ status: 'error', error: caught instanceof ApiError ? caught : networkError() }));
    return () => {
      active = false;
    };
  }, [caseId]);
  return { state, load };
}
