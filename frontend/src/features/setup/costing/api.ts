// The costing-rule calls on the live contract (1.36.0): read the rate card, price check, confirmations and use for the
// organisation; and the commands that enter, confirm and publish them. One request each; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type CostingRuleRead = Json<'costing_setup_costing_rule'>;
export type Card = NonNullable<CostingRuleRead['card']>;
export type Example = NonNullable<CostingRuleRead['examples']>['items'][number];
export type Command = operations['costing_setup_command']['requestBody']['content']['application/json'];
export type CommandBody<A extends Command['action']> = Omit<Extract<Command, { action: A }>, 'action' | 'revision'>;
export type ContingencyBase = CommandBody<'rate_card'>['card']['contingency']['base'];

const path = (caseId: string) => ({ path: { case_id: caseId } });

export const readCostingRule = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/costing-rule', { params: path(caseId) }));

export const sendCommand = (caseId: string, body: Command) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/costing-rule', { params: { ...path(caseId), ...csrfHeader }, body }));
