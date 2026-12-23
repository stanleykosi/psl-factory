'use client';

// On a shared browser the cookie may have changed in a different tab. Keep
// private pages and portalled dialogs hidden until a current session is known.
import { useEffect, useLayoutEffect, useState } from 'react';
import { createPortal } from 'react-dom';

import { call, liveApi, sessionEpoch } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { Me } from '@/api/types';

type Check = 'checking' | 'waiting' | null;

export function SessionCheck({ accept, denied }: {
  accept: (fresh: Me) => void;
  denied: (reason: ApiError) => void;
}) {
  const [check, setCheck] = useState<Check>(null);
  const [attempt, setAttempt] = useState(0);

  useLayoutEffect(() => {
    document.body.classList.toggle('shell-check-session', check !== null);
    return () => document.body.classList.remove('shell-check-session');
  }, [check]);

  useEffect(() => {
    let active: AbortController | undefined;
    let timer: ReturnType<typeof setTimeout>;
    function cancel() {
      clearTimeout(timer);
      active?.abort();
      active = undefined;
    }
    function verify() {
      cancel();
      // beforeprint can run in the same task, before React commits the portal.
      document.body.classList.add('shell-check-session');
      setCheck('checking');
      if (document.visibilityState === 'hidden') return;
      const read = new AbortController();
      const ticket = sessionEpoch();
      active = read;
      timer = setTimeout(() => {
        cancel();
        setCheck('waiting');
      }, 15_000);
      void call(liveApi.GET('/api/v1/me', { signal: read.signal, cache: 'no-store' }), false)
        .then((fresh) => {
          if (read.signal.aborted) return;
          clearTimeout(timer);
          if (ticket !== sessionEpoch()) { setCheck(null); return; }
          accept(fresh);
          setCheck(null);
        })
        .catch((error: unknown) => {
          if (read.signal.aborted) return;
          clearTimeout(timer);
          if (ticket !== sessionEpoch()) { setCheck(null); return; }
          if (error instanceof ApiError && (error.kind === 'unauthenticated' || error.kind === 'forbidden' || error.kind === 'not_found' || error.code === 'invalid_response')) {
            denied(error);
            setCheck(null);
          } else {
            // A failed connection leaves the draft mounted and private.
            setCheck('waiting');
          }
        });
    }
    function restored(event: PageTransitionEvent) {
      if (event.persisted) verify();
    }
    document.addEventListener('visibilitychange', verify);
    window.addEventListener('pageshow', restored);
    if (attempt > 0) verify();
    return () => {
      cancel();
      document.removeEventListener('visibilitychange', verify);
      window.removeEventListener('pageshow', restored);
    };
  }, [accept, denied, attempt]);

  if (!check) return null;
  return createPortal(
    <div role="status" className="shell-session-check">
      {check === 'checking' ? 'Checking your session…' : (
        <>
          <p>I couldn’t confirm your session. Your work is hidden until we reconnect.</p>
          <button type="button" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        </>
      )}
    </div>,
    document.body,
  );
}
