// Line 8: the minutes line (pmo-minutes/v1). The work read lists one panel, `minutes`, whose url is GET /api/v1/work/{id}/minutes.
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { MinutesActions } from './MinutesActions';
import { minutesCommands, type Readback } from './minutesModel';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The minutes page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/minutes', { params: { path: { work_id: ctx.workId } } }));
}

export const minutesAdapter: LineAdapter<Readback> = {
  key: 'minutes',
  read,
  // the minutes' records sit behind the station pages' Reference link (MinutesActions)
  sections: () => [],
  commands: minutesCommands,
  Actions: MinutesActions,
};

registerLineAdapter(minutesAdapter as LineAdapter);
