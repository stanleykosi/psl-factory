// GET/POST /api/v1/projects/{case_id}/invoices/{issue_id}/reminder (live contract 1.24.0, reminders_detail, reminders_draft,
// reminders_command). The page reads these fields and no others.
import type { operations } from '@/api/live-schema';

export type Reminder = operations['reminders_detail']['responses'][200]['content']['application/json'];
export type HistoryItem = Reminder['history'][number];
export type Dispatch = NonNullable<HistoryItem['dispatch']>;
export type ActionBody = operations['reminders_command']['requestBody']['content']['application/json'];
export type DraftBody = operations['reminders_draft']['requestBody']['content']['application/json'];
