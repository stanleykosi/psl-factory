// PSL Group's business units on the live contract: one read and one save. One request each; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type BusinessUnitsRead = Json<'business_unit_setup_business_units'>;
export type BusinessUnitsSave = operations['business_unit_setup_save_business_units']['requestBody']['content']['application/json'];

const path = (caseId: string) => ({ path: { case_id: caseId } });

export const readBusinessUnits = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/business-units', { params: path(caseId) }));

export const saveBusinessUnits = (caseId: string, body: BusinessUnitsSave) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/business-units', { params: { ...path(caseId), ...csrfHeader }, body }));
