// 14 Dec 2026 (FL8 boards): the cash forecast line's panel `forecast-stations`. It also reads the existing forecast read (review roles, disclosure,
// actuals, jobs); when that is refused for this reader the stations still draw.
import { call, liveApi } from '@/api/client';
import { expectResponse } from '@/api/validate';
import { ApiError } from '@/api/errors';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { ForecastStations } from './ForecastStations';
import { forecastStationCommands, matchingRevisions, validForecastRead, type Readback } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The forecast page needs its work item.');
  const path = { work_id: ctx.workId };
  const load = () => Promise.all([
    call(liveApi.GET('/api/v1/work/{work_id}/forecast-stations', { params: { path } })),
    call(liveApi.GET('/api/v1/work/{work_id}/forecast', { params: { path } })).catch((e: unknown) => {
      if (e instanceof ApiError && ['forbidden', 'not_found', 'conflict', 'invalid'].includes(e.kind)) return null;
      throw e;
    }),
  ]);
  // Reload both sides of a torn read. Never splice either response into a newer pair.
  for (let attempt = 0; attempt < 3; attempt++) {
    const [st, forecast] = await load();
    const pair = { st, forecast };
    if (!matchingRevisions(pair)) continue;
    expectResponse(validForecastRead(pair));
    return pair;
  }
  throw new Error('The forecast changed while loading. Reload before making a decision.');
}

export const forecastStationsAdapter: LineAdapter<Readback> = {
  key: 'forecast-stations',
  read,
  sections: () => [],
  commands: forecastStationCommands,
  Actions: ForecastStations,
};

registerLineAdapter(forecastStationsAdapter as LineAdapter);
