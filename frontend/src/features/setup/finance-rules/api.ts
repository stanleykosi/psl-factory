// Setup › Finance rules on the live contract (1.146.0): one read, one save and Chidi's draft of the account maps. One request each; nothing
// here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type FinanceRulesRead = Json<'finance_rules_finance_rules'>;
export type FinanceRuleSave = operations['finance_rules_save_finance_rule']['requestBody']['content']['application/json'];
export type MapsDraft = Json<'finance_rules_maps_draft'>;
export type DraftRow = MapsDraft['rows'][number];
export type Treatment = NonNullable<DraftRow['treatment']>;

const path = (caseId: string) => ({ path: { case_id: caseId } });

export const readFinanceRules = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/finance-rules', { params: path(caseId) }));

export const saveFinanceRule = (caseId: string, body: FinanceRuleSave) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/finance-rules', { params: { ...path(caseId), ...csrfHeader }, body }));

export const draftMaps = (caseId: string, period: string) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/finance-rules/maps-draft', { params: { ...path(caseId), query: { period } } }));
