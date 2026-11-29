// F-107: the BU totals line (finance-bu/v1, SCR-57 part 1). The work read lists one panel, `business-units`. This adapter reads it,
// and (unless the reader is a recipient) the project's intake options once per load; a failed intake read only hides the reference
// words. A 403 or 404 on the panel read gives the one "unavailable" note. Writes are described in model.ts, drawn by BusinessUnitActions.
import { call, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { BusinessUnitActions } from './BusinessUnitActions';
import { businessUnitCommands, businessUnitSections, type Intake, type Readback } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number; caseId: string }): Promise<Readback> {
  if (!ctx) throw new Error('The BU totals page needs its work item.');
  let bu;
  try {
    bu = await call(liveApi.GET('/api/v1/work/{work_id}/business-units', { params: { path: { work_id: ctx.workId } } }));
  } catch (error) {
    if (error instanceof ApiError && (error.kind === 'forbidden' || error.kind === 'not_found')) return { unavailable: true, bu: null, intake: null };
    throw error;
  }
  if (bu.recipient_only) return { unavailable: false, bu, intake: null };
  let intake: Intake | null = null;
  try {
    intake = await call(liveApi.GET('/api/v1/projects/{case_id}/business-unit-intake', { params: { path: { case_id: ctx.caseId } } }));
  } catch {
    intake = null;
  }
  return { unavailable: false, bu, intake };
}

export const businessUnitsAdapter: LineAdapter<Readback> = {
  key: 'business-units',
  read,
  sections: businessUnitSections,
  commands: businessUnitCommands,
  Actions: BusinessUnitActions,
};

registerLineAdapter(businessUnitsAdapter as LineAdapter);
