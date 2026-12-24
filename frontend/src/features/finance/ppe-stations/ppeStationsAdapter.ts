// 14 Dec 2026 (FL4 boards): the fixed asset line's one panel, `ppe-stations`. Its read also fetches the existing asset read (the review options,
// the evidence list, the dates form and the returned register's proof); when that one is refused for this reader the stations still draw.
import { ApiError } from '@/api/errors';
import type { LiveAssets } from '@/api/types';
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { PpeStations } from './PpeStations';
import { ppeCommands, type Readback } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The fixed asset page needs its work item.');
  const path = { work_id: ctx.workId };
  const [st, assets] = await Promise.all([
    call(liveApi.GET('/api/v1/work/{work_id}/ppe-stations', { params: { path } })),
    call(liveApi.GET('/api/v1/work/{work_id}/assets', { params: { path } })).catch((e: unknown) => {
      if (e instanceof ApiError && (['forbidden', 'not_found'].includes(e.kind) || e.status === 422)) return null;
      throw e;
    }),
  ]);
  return { st, assets: assets as LiveAssets | null };
}

export const ppeStationsAdapter: LineAdapter<Readback> = {
  key: 'ppe-stations',
  read,
  // the register and the schedule sit behind the station pages' Reference links (PpeStations)
  sections: () => [],
  commands: ppeCommands,
  Actions: PpeStations,
};

registerLineAdapter(ppeStationsAdapter as LineAdapter);
