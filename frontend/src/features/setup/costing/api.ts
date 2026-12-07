// The costing-rule calls on the live contract (1.70.0): read the organisation's rule (daily rates, margins, the sample check
// worked out by the server's calculator, the two confirmations and history); and the commands that save a change as a new
// draft, approve it as Finance, and use it for PSL (Finance's one press does both). One request each; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type CostingRuleRead = Json<'costing_setup_costing_rule'>;
export type Card = NonNullable<CostingRuleRead['card']>;
export type Confirmation = CostingRuleRead['confirmations'][number];
export type SampleCheck = NonNullable<CostingRuleRead['sample']>;
export type WorkbookCheck = Json<'costing_setup_check_workbook'>;
export type Command = operations['costing_setup_command']['requestBody']['content']['application/json'];

const path = (caseId: string) => ({ path: { case_id: caseId } });

export const readCostingRule = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/costing-rule', { params: path(caseId) }));

export function checkCostingWorkbook(caseId: string, file: File) {
  const form = new FormData();
  form.append('file', file);
  return call(liveApi.POST('/api/v1/setup/{case_id}/costing-workbook/check', {
    params: { ...path(caseId), ...csrfHeader },
    body: { file: '' },
    bodySerializer: () => form,
  }));
}

export function uploadCostingWorkbook(caseId: string, revision: number, file: File) {
  const form = new FormData();
  form.append('revision', String(revision));
  form.append('file', file);
  return call(liveApi.POST('/api/v1/setup/{case_id}/costing-workbook', {
    params: { ...path(caseId), ...csrfHeader },
    body: { revision, file: '' },
    bodySerializer: () => form,
  }));
}

export const sendCommand = (caseId: string, body: Command) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/costing-rule', { params: { ...path(caseId), ...csrfHeader }, body }));
