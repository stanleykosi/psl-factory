// The pre-sale decision calls on the live contract (1.47.0): read who assigns received bids and who records bid outcomes, and
// the commands that draft them or use the version in force for every project. One request each; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type PresaleRead = Json<'presale_setup_presale_decisions'>;
export type PresaleCommand = operations['presale_setup_presale_command']['requestBody']['content']['application/json'];
export type PresaleResult = Json<'presale_setup_presale_command', 201>;

const path = (caseId: string) => ({ path: { case_id: caseId } });

export const readPresale = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/pre-sale-decisions', { params: path(caseId) }));

export const sendPresale = (caseId: string, body: PresaleCommand) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/pre-sale-decisions', { params: { ...path(caseId), ...csrfHeader }, body }));
