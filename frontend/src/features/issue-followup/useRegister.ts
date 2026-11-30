'use client';

// F-111B: the issue register read (owners, proofs, case revision) that the owner and update forms need. It is asked only when a form
// that needs it is on the page (Set an owner: when it is opened), and again after every re-read of the issue, so the revision it
// hands back is never older than the page. A failed read leaves the forms held with a reason; it is never retried by itself.
import { useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';

import type { Register } from './issueFollowupCommands';

type State = { data: Register | null; at: unknown; failed: boolean };

/** `at` is the readback the answer belongs to; `fresh` is true only when the answer was read after it. */
export function useRegister(caseId: string, enabled: boolean, at: unknown) {
  const [state, setState] = useState<State>({ data: null, at: null, failed: false });
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    call(liveApi.GET('/api/v1/projects/{case_id}/issues', { params: { path: { case_id: caseId } } }))
      .then((data) => active && setState({ data, at, failed: false }))
      .catch(() => active && setState((s) => ({ ...s, at, failed: true })));
    return () => {
      active = false;
    };
  }, [caseId, enabled, at]);
  const fresh = state.at === at;
  return { data: state.data, fresh, loading: enabled && !fresh, failed: enabled && fresh && state.failed };
}
