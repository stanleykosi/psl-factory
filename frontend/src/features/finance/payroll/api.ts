// F-108: the payroll pages' reads and writes on the live API. A read is as the signed-in person; the answer is returned to the page that
// asked and kept nowhere else (no query cache, no storage). The row reads ask for no caching. A staff name or amount is never put in
// a path or query; a row's key travels in a request body only. No call here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { PayrollCreateBody } from '@/api/types';

import type { StartBody } from './model';

const NO_STORE = { cache: 'no-store' } as const;
const path = (caseId: string) => ({ case_id: caseId });

export const readRequests = (caseId: string) => call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests', { params: { path: path(caseId), query: { page: 1 } }, ...NO_STORE }));

export const createRequest = (caseId: string, body: PayrollCreateBody) => call(liveApi.POST('/api/v1/projects/{case_id}/payroll/requests', { params: { path: path(caseId), ...csrfHeader }, body }));

export const readInputs = (caseId: string, requestId: number) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/inputs', { params: { path: { ...path(caseId), request_id: requestId }, query: { page: 1 } }, ...NO_STORE }));

/** POST multipart. The browser sets the Content-Type with its boundary; nothing here sets it. */
export const uploadInput = (caseId: string, requestId: number, form: FormData) =>
  call(
    liveApi.POST('/api/v1/projects/{case_id}/payroll/requests/{request_id}/inputs', {
      params: { path: { ...path(caseId), request_id: requestId }, ...csrfHeader },
      body: { revision: 0, provider: '', operation_key: '', file: '' },
      bodySerializer: () => form,
    }),
  );

export const readStartChoices = (caseId: string, requestId: number) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/start-choices', { params: { path: { ...path(caseId), request_id: requestId } }, ...NO_STORE }));

/** The blank template, saved as a file. Its bytes are never rendered, logged or kept past the download. */
export async function downloadTemplate(caseId: string, requestId: number, provider: string, format: 'json' | 'csv' | 'xlsx'): Promise<void> {
  const blob = await call(
    liveApi.GET('/api/v1/projects/{case_id}/payroll/requests/{request_id}/template', {
      params: { path: { ...path(caseId), request_id: requestId }, query: { provider, format } },
      parseAs: 'blob',
      ...NO_STORE,
    }),
  );
  const url = URL.createObjectURL(blob as unknown as Blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${provider.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-template.${format}`;
  link.click();
  URL.revokeObjectURL(url);
}

/** Rows of an input or a run: held ones only, or all. Staff names and pay: the caller keeps them in component state and nowhere else. */
export const readRows = (caseId: string, kind: 'input' | 'run', recordId: number, status: 'all' | 'held', page = 1) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/payroll/{kind}/{record_id}/working-rows', { params: { path: { ...path(caseId), kind, record_id: recordId }, query: { status, page } }, ...NO_STORE }));

export const readOperations = (workId: number, runId?: number) => call(liveApi.GET('/api/v1/work/{work_id}/payroll-operations', { params: { path: { work_id: workId }, query: { run_id: runId } }, ...NO_STORE }));

/** POST /work finance-payroll/v1. The contract answers `work_id`. */
export async function startRun(body: StartBody): Promise<{ workId: number }> {
  const made = await call(liveApi.POST('/api/v1/work', { params: csrfHeader, body: body as never }));
  const id = (made as { work_id?: unknown } | undefined)?.work_id;
  if (typeof id !== 'number') throw new ApiError(200, 'server', 'unexpected_response', 'Something went wrong.');
  return { workId: id };
}

export const readReport = (caseId: string, publicationId: number) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/payroll/reports/{publication_id}', { params: { path: { ...path(caseId), publication_id: publicationId } }, ...NO_STORE }));

export const acknowledgeReport = (caseId: string, publicationId: number, revision: number) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/payroll/reports/{publication_id}', { params: { path: { ...path(caseId), publication_id: publicationId }, ...csrfHeader }, body: { revision } }));

export const readQuestions = (caseId: string, reportId: number) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/payroll/questions', { params: { path: path(caseId), query: { report: reportId, page: 1 } }, ...NO_STORE }));

export const askQuestion = (caseId: string, revision: number, reportId: number, topic: 'report_coverage' | 'business_unit_basis' | 'staff_source_review', key: string) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/payroll/questions', { params: { path: path(caseId), ...csrfHeader }, body: { revision, report_id: reportId, topic, operation_key: key } }));

type Reply = 'staff_basis_confirmed' | 'source_review_needed' | 'more_detail_needed';
export const actOnQuestion = (caseId: string, questionId: number, revision: number, head: number, action: 'dispatched' | 'received' | 'cancelled' | { reply: Reply }) =>
  call(
    liveApi.POST('/api/v1/projects/{case_id}/payroll/questions/{question_id}', {
      params: { path: { ...path(caseId), question_id: questionId }, ...csrfHeader },
      body: typeof action === 'string' ? { revision, head, action } : { revision, head, action: 'answered', reply: action.reply },
    }),
  );

export const readNameChecks = (caseId: string) => call(liveApi.GET('/api/v1/projects/{case_id}/payroll/name-checks', { params: { path: path(caseId) }, ...NO_STORE }));

export const compareNames = (caseId: string, revision: number, runId: number, inputId: number, rowKey: string) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/payroll/name-checks', { params: { path: path(caseId), ...csrfHeader }, body: { revision, run_id: runId, input_id: inputId, row_key: rowKey } }));

export const routeDifference = (caseId: string, comparisonId: number, revision: number) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/payroll/name-checks/{comparison_id}', { params: { path: { ...path(caseId), comparison_id: comparisonId }, ...csrfHeader }, body: { revision } }));

export const attestName = (caseId: string, body: { revision: number; side: 'payroll' | 'hr'; record_id: number; row_key: string; name: string; source_reference: string }) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/payroll/name-attestations', { params: { path: path(caseId), ...csrfHeader }, body }));
