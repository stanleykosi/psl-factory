// 7 Dec 2026 (CON-SP-F): the two reads the receipts of the Estimates, Costing and Price stations are worked from, fetched only while one of those
// stations is on screen: the project's rates by role (GET /work/{id}/project-rates) and the proposal's figures (GET /work/{id}/proposal-discount:
// cost, breakdown, the three prices). Both are other panels' reads; a read that fails or is not shown to this reader is simply absent (unknown, never 0).
import { useEffect, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';

import type { DiscountRead } from './proposalDiscount';
import type { RatesRead } from './projectRates';
import type { SowRead } from './sow';

export type StationReads = { rates: RatesRead | null; figures: DiscountRead | null; sow: SowRead | null };

const NEEDS_RATES = new Set(['estimates', 'costing']);
const NEEDS_FIGURES = new Set(['costing', 'split', 'approvals']);
const NEEDS_SOW = new Set(['approvals', 'review']);

/** `read` is the panel's own latest readback: a new one (after a press, a poll, Try again) reads these again, even when the item's revision did not move. */
export function useStationReads(workId: number, read: unknown, station: string): StationReads {
  const [reads, setReads] = useState<StationReads>({ rates: null, figures: null, sow: null });
  // 12 Dec 2026 (production): a newer readback (a poll) must not throw away a read still in flight. On a slow server the panel
  // polls faster than /sow answers, so dropping on every new readback meant the SOW review never showed the SOW. Only a change
  // of work item discards late answers.
  const current = useRef(workId);
  current.current = workId;
  const rates = NEEDS_RATES.has(station);
  const figures = NEEDS_FIGURES.has(station);
  const sow = NEEDS_SOW.has(station);
  useEffect(() => {
    setReads({ rates: null, figures: null, sow: null });
  }, [workId]);
  useEffect(() => {
    const mine = () => current.current === workId;
    if (rates) {
      call(liveApi.GET('/api/v1/work/{work_id}/project-rates', { params: { path: { work_id: workId } } }))
        .then((r) => mine() && Array.isArray(r?.roles) && setReads((all) => ({ ...all, rates: r })))
        .catch(() => undefined);
    }
    if (figures) {
      call(liveApi.GET('/api/v1/work/{work_id}/proposal-discount', { params: { path: { work_id: workId } } }))
        .then((r) => mine() && r && typeof r.figures_visible === 'boolean' && setReads((all) => ({ ...all, figures: r })))
        .catch(() => undefined);
    }
    if (sow) {
      call(liveApi.GET('/api/v1/work/{work_id}/sow', { params: { path: { work_id: workId } } }))
        .then((r) => mine() && r && typeof r.can_record === 'boolean' && setReads((all) => ({ ...all, sow: r })))
        .catch(() => undefined);
    }
  }, [workId, read, rates, figures, sow]);
  return reads;
}
