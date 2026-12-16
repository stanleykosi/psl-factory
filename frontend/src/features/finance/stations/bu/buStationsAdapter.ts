// 14 Dec 2026 (FL7 Business-unit report boards): the business-unit report's eight stations. The work read lists the panel `bu-stations`
// (GET /api/v1/work/{id}/bu-stations). Writes are described in model.ts and drawn by BuStations.
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { BuStations } from './BuStations';
import { buCommands, type Read } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Read> {
  if (!ctx) throw new Error('The BU report page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/bu-stations', { params: { path: { work_id: ctx.workId } } }));
}

export const buStationsAdapter: LineAdapter<Read> = {
  key: 'bu-stations',
  read,
  sections: () => [],
  commands: buCommands,
  Actions: BuStations,
};

registerLineAdapter(buStationsAdapter as LineAdapter);
