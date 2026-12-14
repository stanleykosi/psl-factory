// 14 Dec 2026 (FL5 Schedules boards): the inventory line's work page as stations (GET /work/{id}/schedules-stations) beside the existing
// schedule read (GET /work/{id}/finance-schedule: the evidence list and the review's verdicts). The review is that read's own command; the
// inventory, the requests and the reminder are the shared "station recorded" write. Unknown stays blank; the rules read "PSL to confirm".
import type { paths } from '@/api/live-schema';
import type { LiveSchedule } from '@/api/types';
import { scheduleCommands } from '@/features/workspace/incomeSchedulesAdapter';
import type { CommandDescriptor, LineContext } from '@/features/workspace/adapter';

import { recordCommand } from '../line-stations/record';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type SchedulesRead = Get<'/api/v1/work/{work_id}/schedules-stations'>;
export type Readback = { st: SchedulesRead; schedule: LiveSchedule | null };
export type SchedStation = 'inventory' | 'ask' | 'wait' | 'review' | 'verify' | 'export';
export const STATIONS: SchedStation[] = ['inventory', 'ask', 'wait', 'review', 'verify', 'export'];
export const SAVE = 'schedules.inventory';
export const SEND = 'schedules.requests';
export const REMIND = 'schedules.reminder';
export const REVIEW = 'income-schedules.review';
export const RECORD_IDS = [SAVE, SEND, REMIND];
export const MONTHLY = [
  { value: 'separate', label: 'Handled separately' },
  { value: 'existing_output', label: 'Kept with the accounts' },
];

/** The station the line is at, from the read's own recordings and stage. */
export function stationOf(st: SchedulesRead): SchedStation {
  if (st.stage === 'complete') return 'verify';
  if (st.stage === 'output_review') return 'review';
  if (st.inventory === null) return 'inventory';
  if (st.requests === null) return 'ask';
  return 'wait';
}

export function scheduleStationCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  const out: CommandDescriptor[] = [];
  if (r.st.can_record) {
    out.push(recordCommand(SAVE, 'Save the inventory', 'inventory', ctx.workId, r.st), recordCommand(SEND, 'Send the requests', 'requests', ctx.workId, r.st), recordCommand(REMIND, 'Remind', 'reminder', ctx.workId, r.st));
  }
  return [...out, ...(r.schedule ? scheduleCommands(r.schedule, ctx) : [])];
}
