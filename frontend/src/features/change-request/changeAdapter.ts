// F-112: the change request on the live work item (SCR-31, part 1). Registered on the `change` panel: its read fetches the change itself
// and, as an extra, the project's ordinary-changes list for the reference and module (a failure of that read leaves them out; nothing is
// guessed). Writes are described in changeModel.ts and followSections.ts (F-112B) and drawn by ChangeActions.
import { call, liveApi } from '@/api/client';
import { readStaffRecords } from '@/features/staff-records/staffRecords';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { ChangeActions } from './ChangeActions';
import { changeCommands, changeSections, type Readback } from './changeModel';
import { followCommands, followSections } from './followSections';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number; caseId: string }): Promise<Readback> {
  if (!ctx) throw new Error('The change page needs its work item.');
  const [change, register, staff] = await Promise.all([
    call(liveApi.GET('/api/v1/work/{work_id}/change', { params: { path: { work_id: ctx.workId } } })),
    call(liveApi.GET('/api/v1/projects/{case_id}/ordinary-changes', { params: { path: { case_id: ctx.caseId } } })).catch(() => null),
    readStaffRecords(ctx.workId),
  ]);
  return { change, register, staff };
}

/** Part 1's sections with the follow-through sections (notice to closure) placed before "Next". */
const sections = (rb: Readback) => {
  const all = changeSections(rb);
  const next = all.findIndex((s) => s.key === 'next');
  return [...all.slice(0, next), ...followSections(rb), ...all.slice(next)];
};

export const changeAdapter: LineAdapter<Readback> = {
  key: 'change',
  read,
  sections,
  commands: (rb, ctx) => [...changeCommands(rb, ctx), ...followCommands(rb, ctx)],
  Actions: ChangeActions,
};

registerLineAdapter(changeAdapter as LineAdapter);
