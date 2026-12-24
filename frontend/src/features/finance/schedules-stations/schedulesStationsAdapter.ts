// 14 Dec 2026 (FL5 boards): the schedules line's panel `schedules-stations`. It also reads the existing schedule read for the review's evidence and
// verdicts; when that is refused for this reader the stations still draw.
import { call, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { SchedulesStations } from './SchedulesStations';
import { scheduleStationCommands, type Readback } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The schedules page needs its work item.');
  const path = { work_id: ctx.workId };
  const [st, schedule] = await Promise.all([
    call(liveApi.GET('/api/v1/work/{work_id}/schedules-stations', { params: { path } })),
    call(liveApi.GET('/api/v1/work/{work_id}/finance-schedule', { params: { path } })).catch((e: unknown) => {
      if (e instanceof ApiError && (['forbidden', 'not_found'].includes(e.kind) || e.status === 422)) return null;
      throw e;
    }),
  ]);
  return { st, schedule };
}

export const schedulesStationsAdapter: LineAdapter<Readback> = {
  key: 'schedules-stations',
  read,
  sections: () => [],
  commands: scheduleStationCommands,
  Actions: SchedulesStations,
};

registerLineAdapter(schedulesStationsAdapter as LineAdapter);
