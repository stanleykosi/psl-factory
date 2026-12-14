// 14 Dec 2026 (FL6 Payroll costs boards): the payroll line's seven stations. The work read lists the panel `payroll-stations`, whose url is
// GET /api/v1/work/{id}/payroll-stations. Writes are described in model.ts and drawn by PayrollStations.
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { PayrollStations } from './PayrollStations';
import { payrollCommands, type Read } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Read> {
  if (!ctx) throw new Error('The payroll page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/payroll-stations', { params: { path: { work_id: ctx.workId } } }));
}

export const payrollStationsAdapter: LineAdapter<Read> = {
  key: 'payroll-stations',
  read,
  // the run's records sit behind the station pages' Reference links
  sections: () => [],
  commands: payrollCommands,
  Actions: PayrollStations,
};

registerLineAdapter(payrollStationsAdapter as LineAdapter);
