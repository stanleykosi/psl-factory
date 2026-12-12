// 7 Dec 2026 (CON-SP-F): the two reads the receipts of the Estimates, Costing and Price stations are worked from, fetched only while one of those
// stations is on screen: the project's rates by role (GET /work/{id}/project-rates) and the proposal's figures (GET /work/{id}/proposal-discount:
// cost, breakdown, the three prices). Both are other panels' reads; a read that fails or is not shown to this reader is simply absent (unknown, never 0).
import { useEffect, useState } from 'react';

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
  // 12 Dec 2026 (production): a newer readback (a poll) must not throw away a read still in flight. On a slow server the panel
  // polls faster than /sow answers, so dropping on every new readback meant the SOW review never showed the SOW. Each answer is
  // kept with the work item it was read for, and only this item's answers are shown.
  const [held, setHeld] = useState<StationReads & { workId: number | null }>({ workId: null, rates: null, figures: null, sow: null });
  const rates = NEEDS_RATES.has(station);
  const figures = NEEDS_FIGURES.has(station);
  const sow = NEEDS_SOW.has(station);
  useEffect(() => {
    const keep = (part: Partial<StationReads>) =>
      setHeld((all) => (all.workId === workId ? { ...all, ...part } : { workId, rates: null, figures: null, sow: null, ...part }));
    if (rates) {
      call(liveApi.GET('/api/v1/work/{work_id}/project-rates', { params: { path: { work_id: workId } } }))
        .then((r) => Array.isArray(r?.roles) && keep({ rates: r }))
        .catch(() => undefined);
    }
    if (figures) {
      call(liveApi.GET('/api/v1/work/{work_id}/proposal-discount', { params: { path: { work_id: workId } } }))
        .then((r) => r && typeof r.figures_visible === 'boolean' && keep({ figures: r }))
        .catch(() => undefined);
    }
    if (sow) {
      call(liveApi.GET('/api/v1/work/{work_id}/sow', { params: { path: { work_id: workId } } }))
        .then((r) => r && typeof r.can_record === 'boolean' && keep({ sow: r }))
        .catch(() => undefined);
    }
  }, [workId, read, rates, figures, sow]);
  return held.workId === workId ? { rates: held.rates, figures: held.figures, sow: held.sow } : { rates: null, figures: null, sow: null };
}
