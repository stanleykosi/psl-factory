// F-122: the leadership report panel (GET /work/{id}/leadership-report), registered under the panel key `leadership-report`.
// Sections and writes are described in model.ts; the review and edit forms are LeadershipActions (the adapter's `Actions` slot).
// 10 Dec 2026 (L11 boards): the page is four stations (Period, Draft, Review, Publish), drawn by LeadershipActions.
// 3 Dec 2026: a monthly review whose reviewer cannot sign in is recorded by the PMO Lead (GET /work/{id}/staff-records).
import { readStaffRecords, stepCommands } from '@/features/staff-records/staffRecords';
import { registerLineAdapter, readPanel, type LineAdapter } from '@/features/workspace/adapter';

import { LeadershipActions } from './LeadershipActions';
import { leadershipCommands, type LeadershipReadback, type Report } from './model';

export const leadershipAdapter: LineAdapter<LeadershipReadback> = {
  key: 'leadership-report',
  read: async (ref, ctx) => {
    const [report, staff] = await Promise.all([readPanel<Report>(ref), ctx ? readStaffRecords(ctx.workId) : Promise.resolve(null)]);
    return { ...report, staff };
  },
  // the report's records sit behind the station pages' Reference link (LeadershipActions)
  sections: () => [],
  commands: (report, ctx) => [...leadershipCommands(report, ctx), ...stepCommands(ctx.workId, report.staff)],
  Actions: LeadershipActions,
};

registerLineAdapter(leadershipAdapter as LineAdapter);
