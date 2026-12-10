// F-69: the emergency change line (pmo-emergency/v1, SCR-50). The work read lists one panel, `emergency`, whose url is
// GET /api/v1/work/{id}/emergency. Once an outcome exists the retrospective and report boards also read the outcome's follow-up
// changes; a 403 or 404 on that read hides the list and nothing else. Writes are described in emergencyModel.ts and drawn by EmergencyActions.
import { call, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { EmergencyActions } from './EmergencyActions';
import { emergencyCommands, type FollowupRead, type Readback } from './emergencyModel';

const LISTED = new Set(['retrospective', 'report', 'complete']);

async function read(_ref: { key: string; url: string }, ctx?: { workId: number; caseId: string }): Promise<Readback> {
  if (!ctx) throw new Error('The emergency page needs its work item.');
  const emergency = await call(
    liveApi.GET('/api/v1/work/{work_id}/emergency', {
      params: { path: { work_id: ctx.workId } },
    }),
  );
  let followups: FollowupRead = { kind: 'none' };
  if (emergency.outcome_id !== null && LISTED.has(emergency.stage)) {
    try {
      const data = await call(
        liveApi.GET('/api/v1/projects/{case_id}/emergency-outcomes/{outcome_id}/followups', {
          params: {
            path: { case_id: ctx.caseId, outcome_id: emergency.outcome_id },
          },
        }),
      );
      followups = { kind: 'ok', data };
    } catch (error) {
      followups = error instanceof ApiError && (error.kind === 'forbidden' || error.kind === 'not_found') ? { kind: 'hidden' } : { kind: 'failed' };
    }
  }
  return { emergency, followups };
}

export const emergencyAdapter: LineAdapter<Readback> = {
  key: 'emergency',
  read,
  // the records sit behind the station page's Reference link (EmergencyActions)
  sections: () => [],
  commands: emergencyCommands,
  Actions: EmergencyActions,
};

registerLineAdapter(emergencyAdapter as LineAdapter);
