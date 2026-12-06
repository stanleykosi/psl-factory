// The organisation's execution settings on the live contract (1.62.0): one read, nothing here writes or retries.
import { call, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type ExecutionSettingsRead = Json<'execution_settings_execution_settings_view'>;
export type ExecutionSetting = ExecutionSettingsRead['items'][number];

export const readExecutionSettings = (caseId: string) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/execution-settings', { params: { path: { case_id: caseId } } }));
