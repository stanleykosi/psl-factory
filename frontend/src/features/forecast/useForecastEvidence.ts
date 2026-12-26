'use client';

// Only optional review evidence comes from public history. Actual and match choices belong to the forecast read.
import { useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';

import { evidenceChoices, type EvidenceChoice } from './forecastCommands';

export type ForecastEvidence = { status: 'loading' } | { status: 'failed' } | { status: 'ready'; choices: EvidenceChoice[] };

export function useForecastEvidence(workId: number, enabled: boolean, readback: unknown): ForecastEvidence {
  const [state, setState] = useState<ForecastEvidence>({ status: 'loading' });
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    call(liveApi.GET('/api/v1/work/{work_id}/history', { params: { path: { work_id: workId }, query: { kind: 'evidence' } } }))
      .then((page) => active && setState({ status: 'ready', choices: evidenceChoices(page.items) }))
      .catch(() => active && setState({ status: 'failed' }));
    return () => {
      active = false;
    };
  }, [workId, enabled, readback]);
  return state;
}
