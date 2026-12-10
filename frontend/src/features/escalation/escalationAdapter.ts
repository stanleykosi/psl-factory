// F-121: the escalation line (pmo-escalation/v1, SCR-51). The work read lists one panel, `escalation`, whose url is
// GET /api/v1/work/{id}/escalation. Writes are described in escalationModel.ts and drawn by EscalationActions.
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { EscalationActions } from './EscalationActions';
import { escalationCommands, type Readback } from './escalationModel';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The escalation page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/escalation', { params: { path: { work_id: ctx.workId } } }));
}

export const escalationAdapter: LineAdapter<Readback> = {
  key: 'escalation',
  read,
  // the escalation's records sit behind the station pages' Reference link (EscalationActions)
  sections: () => [],
  commands: escalationCommands,
  Actions: EscalationActions,
};

registerLineAdapter(escalationAdapter as LineAdapter);
