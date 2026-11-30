'use client';

// How a Setup write is sent and how its failure is told. One request per press, never retried here: a lost answer locks the control
// until the page has been read again. Success is said only from that re-read.
import { useCallback, useRef, useState } from 'react';

import type { ApiError } from '@/api/errors';

import type { Notice } from './Notice';
import { asApiError } from './read';

export const LOST = 'We couldn’t confirm that this happened. Check the page before trying again.';
export const FORBIDDEN = 'You can’t do this.';
export const FILE_REFUSED = 'That file can’t be used. Choose a PDF within the size limit.';
export const CHANGED = 'This changed since you opened it.';

/** The answer was lost or the server failed: the write may or may not have happened. */
export const isUncertain = (error: ApiError) => error.kind === 'network' || error.kind === 'server';

/** The words for a refused or failed write. 403 never shows the server's reason; 409 and 422 show the server's own message. */
export function failureNotice(error: ApiError): Notice {
  if (isUncertain(error)) return { tone: 'warning', text: LOST };
  if (error.kind === 'forbidden') return { tone: 'problem', text: FORBIDDEN };
  if (error.kind === 'too_large' || error.kind === 'unsupported') return { tone: 'problem', text: FILE_REFUSED };
  return { tone: 'problem', text: error.message };
}

export type WriteResult<T> = { ok: true; value: T } | { ok: false; error: ApiError };

/** One write at a time, guarded synchronously so a double press sends once; answers null when one is already running. */
export function useSetupWrite() {
  const writing = useRef(false);
  const [busy, setBusy] = useState(false);
  const run = useCallback(async <T,>(send: () => Promise<T>): Promise<WriteResult<T> | null> => {
    if (writing.current) return null;
    writing.current = true;
    setBusy(true);
    try {
      return { ok: true, value: await send() };
    } catch (error) {
      return { ok: false, error: asApiError(error) };
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }, []);
  return { busy, run };
}
