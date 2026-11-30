// F-110: the payroll run's reads and its start call. The reads are as the signed-in person; a 403 or 404 on the first read is one
// "unavailable" answer and no later read is made. The row read (`working-rows`) carries staff names and pay: only its three counts
// leave this file, the rows are dropped where they arrive. The one write path is useWorkCommand (the descriptors in payrollRunModel).
import type { paths } from '@/api/live-schema';
import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import { newIdempotencyKey } from '@/features/start-work/intake';

import type { InputRow, Ops, Readback, Recovery, Report, ReportRead } from './payrollRunModel';

type Inputs = paths['/api/v1/projects/{case_id}/payroll/requests/{request_id}/inputs']['get']['responses'][200]['content']['application/json'];
const MAX_INPUT_PAGES = 4;
const denied = (e: unknown) => e instanceof ApiError && (e.kind === 'forbidden' || e.kind === 'not_found');

/** total and held of one input, and nothing else of the response. */
async function inputCounts(caseId: string, id: number): Promise<InputRow['counts']> {
  try {
    const body: { total: number; held: number } = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/{kind}/{record_id}/working-rows', { params: { path: { case_id: caseId, kind: 'input', record_id: id }, query: { page: 1, status: 'all' } } }));
    return typeof body.total === 'number' && typeof body.held === 'number' ? { total: body.total, held: body.held } : null;
  } catch (e) {
    return denied(e) ? 'unavailable' : null;
  }
}

/** The request's period and reference, and the provider, version and status of each selected input (up to four pages). */
async function requestInputs(caseId: string, requestId: number, wanted: number[]) {
  const found = new Map<number, { provider: string; version: number; status: 'complete' | 'held' }>();
  let request: { period: string; reference: string } | null = null;
  let page: number | null = 1;
  for (let n = 0; page !== null && n < MAX_INPUT_PAGES; n += 1) {
    const body: Inputs = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/inputs', { params: { path: { case_id: caseId, request_id: requestId }, query: { page } } }));
    request = { period: body.request.period, reference: body.request.reference };
    for (const i of body.inputs) if (wanted.includes(i.id)) found.set(i.id, { provider: i.provider, version: i.version, status: i.status });
    page = wanted.every((id) => found.has(id)) ? null : body.next_page;
  }
  return { request, found };
}

async function readReport(caseId: string, publicationId: number): Promise<ReportRead> {
  try {
    return await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/reports/{publication_id}', { params: { path: { case_id: caseId, publication_id: publicationId } } }));
  } catch (e) {
    return denied(e) ? 'unavailable' : 'failed';
  }
}

/** The restart offer of a cancelled or follow-up run; none when the read fails (the button is then not drawn). */
async function readRestart(workId: number): Promise<Recovery['restart']> {
  try {
    const body: Recovery = await call(liveApi.GET('/api/v1/work/{work_id}/payroll-recovery', { params: { path: { work_id: workId } } }));
    return body.restart;
  } catch {
    return null;
  }
}

/** GET payroll-operations, then the blocks that hang on it. A denied first read is `unavailable`; any other failure is thrown. */
export async function readPayrollRun(workId: number, caseId: string, state?: string): Promise<Readback> {
  let ops: Ops;
  try {
    ops = await call(liveApi.GET('/api/v1/work/{work_id}/payroll-operations', { params: { path: { work_id: workId } } }));
  } catch (e) {
    if (denied(e)) return { kind: 'unavailable' };
    throw e;
  }
  const ids = ops.selected.input_ids;
  const [details, counts, report, restart] = await Promise.all([
    requestInputs(caseId, ops.request_id, ids).then(
      (r) => ({ ...r, failed: false }),
      () => ({ request: null, found: new Map(), failed: true }),
    ),
    Promise.all(ids.map((id) => inputCounts(caseId, id))),
    ops.publication_id === null ? Promise.resolve(null) : readReport(caseId, ops.publication_id),
    state === 'cancelled' || state === 'followup_needed' ? readRestart(workId) : Promise.resolve(null),
  ]);
  const inputs: InputRow[] = ids.map((id, i) => ({ id, provider: details.found.get(id)?.provider ?? null, version: details.found.get(id)?.version ?? null, status: details.found.get(id)?.status ?? null, counts: counts[i] }));
  return { kind: 'run', ops, request: details.request, inputs, inputsFailed: details.failed, report, restart };
}

/** The earlier receipt, read only for a run that was cancelled or needs follow-up. */
export async function readPayrollRecovery(workId: number): Promise<Readback> {
  try {
    const body: Recovery = await call(liveApi.GET('/api/v1/work/{work_id}/payroll-recovery', { params: { path: { work_id: workId } } }));
    return { kind: 'recovery', previous: body.previous_receipt, failed: false };
  } catch (e) {
    if (denied(e)) return { kind: 'unavailable' };
    return { kind: 'recovery', previous: null, failed: true };
  }
}

export type StartPayrollRun = { caseId: string; caseRevision: number; requestId: number; inputIds: [number, number]; hrSnapshotId: number | null; reference: string };

/** POST /work finance-payroll/v1: one request, a new idempotency key per attempt, no retry. Not drawn by any page yet (F-108's inputs board will). */
export async function startPayrollRun(a: StartPayrollRun): Promise<{ id: number }> {
  const body = {
    line: 'finance-payroll/v1' as const,
    case_id: a.caseId,
    case_revision: a.caseRevision,
    idempotency_key: newIdempotencyKey(),
    intake: { request_id: a.requestId, inputs: { input_ids: a.inputIds, hr_snapshot_id: a.hrSnapshotId } },
    reference: a.reference,
  };
  const data = await call(liveApi.POST('/api/v1/work', { params: csrfHeader, body: body as never }));
  const id = (data as { id?: unknown } | undefined)?.id;
  if (typeof id !== 'number') throw new ApiError(200, 'server', 'unexpected_response', 'Something went wrong.');
  return { id };
}

export type RequestChoice = { id: number; reference: string; period: string };
export type StartChoices = { inputs: { id: number; provider: string; version: number }[]; snapshots: { id: number; period: string }[] };

/** The requests the person may replace with (up to four pages); an empty list on a refusal. */
export async function readRequests(caseId: string): Promise<RequestChoice[]> {
  const out: RequestChoice[] = [];
  let page: number | null = 1;
  try {
    for (let n = 0; page !== null && n < MAX_INPUT_PAGES; n += 1) {
      const body: { items: RequestChoice[]; next_page: number | null } = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests', { params: { path: { case_id: caseId }, query: { page } } }));
      out.push(...body.items.map((i) => ({ id: i.id, reference: i.reference, period: i.period })));
      page = body.next_page;
    }
  } catch {
    return [];
  }
  return out;
}

/** The two inputs and the snapshots a request offers; none on a refusal. */
export async function readStartChoices(caseId: string, requestId: number): Promise<StartChoices> {
  try {
    const body = await call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/start-choices', { params: { path: { case_id: caseId, request_id: requestId } } }));
    return { inputs: body.inputs.map((i) => ({ id: i.id, provider: i.provider, version: i.version })), snapshots: body.hr_snapshots.map((h) => ({ id: h.id, period: h.period })) };
  } catch {
    return { inputs: [], snapshots: [] };
  }
}

export type { Report };
