// F-122: the leadership report panel (GET /work/{id}/leadership-report), registered under the panel key `leadership-report`.
// Sections and writes are described in model.ts; the review and edit forms are LeadershipActions (the adapter's `Actions` slot).
import { registerLineAdapter, readPanel, type LineAdapter } from '@/features/workspace/adapter';

import { LeadershipActions } from './LeadershipActions';
import { leadershipCommands, leadershipSections, type Report } from './model';

export const leadershipAdapter: LineAdapter<Report> = {
  key: 'leadership-report',
  read: (ref) => readPanel<Report>(ref),
  sections: (report, ctx) => leadershipSections(report, ctx),
  commands: (report, ctx) => leadershipCommands(report, ctx),
  Actions: LeadershipActions,
};

registerLineAdapter(leadershipAdapter as LineAdapter);
