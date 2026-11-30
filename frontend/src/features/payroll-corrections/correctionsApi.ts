// F-109: reads and the one sender of the payroll-corrections page, as the signed-in person. Nothing here checks a role: a 401,
// 403 or 404 from the server is what the page shows. Restricted values stay in memory; none is written to the address, title or storage.
import { call, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import { isPanelUrl, type CommandDescriptor } from '@/features/workspace/adapter';

import type { Awaiting, Handoff, HrDisclosure, HrList, SnapshotRows } from './types';

const MAX_HANDOFFS = 10;

export const readList = (caseId: string): Promise<HrList> => call(liveApi.GET('/api/v1/projects/{case_id}/hr-disclosures', { params: { path: { case_id: caseId } } }));

export const readDisclosure = (caseId: string, contractId: number): Promise<HrDisclosure> =>
  call(liveApi.GET('/api/v1/projects/{case_id}/hr-disclosures/{contract_id}', { params: { path: { case_id: caseId, contract_id: contractId } } }));

export const readRows = (caseId: string, snapshotId: number, page: number): Promise<SnapshotRows> =>
  call(liveApi.GET('/api/v1/projects/{case_id}/hr-disclosures/snapshots/{snapshot_id}/rows', { params: { path: { case_id: caseId, snapshot_id: snapshotId }, query: { page } } }));

export const readHandoff = (workId: number): Promise<Handoff> => call(liveApi.GET('/api/v1/work/{work_id}/department-handoff', { params: { path: { work_id: workId } } }));

/** The handoff as an item waiting for the named Finance reader, or null when its read carries no finance_acknowledgement. */
export function awaiting(h: Handoff): Awaiting | null {
  const ack = h.finance_acknowledgement;
  return ack ? { workId: h.work_id, title: h.title, snapshotId: ack.snapshot_id, revision: ack.revision, done: false } : null;
}

/** The project's handoffs (first page, a few), each read once; those with a finance_acknowledgement are awaiting. A handoff that cannot be read is left out. */
export async function readAwaiting(caseId: string): Promise<Awaiting[]> {
  const list = await call(liveApi.GET('/api/v1/projects/{case_id}/department-handoffs', { params: { path: { case_id: caseId } } }));
  const reads = await Promise.all(
    list.items.slice(0, MAX_HANDOFFS).map((item) =>
      readHandoff(item.work_id).then(
        (h) => awaiting(h),
        (e) => {
          if (e instanceof ApiError && e.kind === 'unauthenticated') throw e;
          return null;
        },
      ),
    ),
  );
  return reads.filter((a): a is Awaiting => a !== null);
}

/** POST the descriptor's body: one request, no retry. Resolves to the answer, throws ApiError (a stale session token is refreshed by `call`). */
export async function sendCommand(command: CommandDescriptor, inputs: Record<string, unknown>): Promise<unknown> {
  if (!isPanelUrl(command.url)) throw new ApiError(0, 'invalid', 'refused_before_sending', 'We couldn’t send that. Nothing was changed.');
  return call(liveApi.POST(command.url as never, { body: command.body(inputs) } as never));
}
