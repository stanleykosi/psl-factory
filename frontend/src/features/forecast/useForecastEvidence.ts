'use client';

// F-103B: the evidence the work already holds (GET /work/{id}/history?kind=evidence, rows that carry an evidence id), read for the verdict,
// the record-actual and the match forms. It reads on mount and when a new forecast read lands, never on a timer; nothing is chosen for the person.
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
