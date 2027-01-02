// 14 Dec 2026 (FL5 Schedules boards): the inventory line's work page as stations (GET /work/{id}/schedules-stations) beside the existing
// schedule read (GET /work/{id}/finance-schedule: the evidence list and the review's verdicts). The review is that read's own command; the
// inventory, the requests and the reminder are the shared "station recorded" write. Unknown stays blank; the rules read "PSL to confirm".
import { positiveId, revision } from '@/api/validate';
import { mappingReview, type MappingReview } from '../mappingReview';
import type { paths } from '@/api/live-schema';
import type { LiveSchedule } from '@/api/types';
import { scheduleCommands } from '@/features/workspace/incomeSchedulesAdapter';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

import { recordCommand } from '../line-stations/record';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
type Station = Get<'/api/v1/work/{work_id}/schedules-stations'>;
type MappingTokens = MappingReview & { work_revision: number; case_revision: number; source_head_id: number };
export type ScheduleReview = MappingTokens & { fingerprint?: string };
// Track 3 adds the binding to confirm.review. Never infer a mapping from the work ID.
export type SchedulesRead = Station & Partial<MappingTokens> & {
  confirm: (NonNullable<Station['confirm']> & Partial<MappingTokens> & { review?: Partial<MappingTokens> }) | null;
};

export function scheduleReview(st: SchedulesRead): ScheduleReview | null {
  // a mapping that has to be drawn again is never confirmed from here: there is nothing on screen to have checked
  if (!st.confirm?.can || st.confirm.redraw) return null;
  if (st.confirm.accounts?.length && !st.confirm.fingerprint) return null;
  const offer = { ...st.confirm, ...(st.confirm.review ?? {}) };
  for (const key of ['work_revision', 'case_revision', 'source_head_id', 'mapping_id', 'source_version', 'review_fingerprint'] as const) {
    if (key in st && key in offer && st[key] !== offer[key]) return null;
  }
  const fields = { ...st, ...offer };
  const mapping = mappingReview(fields);
  const { work_revision = st.expected_revision, case_revision, source_head_id } = fields;
  if (!mapping || !revision(work_revision) || !revision(case_revision) || !positiveId(source_head_id) ||
      work_revision !== st.expected_revision || case_revision !== st.case_revision) return null;
  return { work_revision, case_revision, source_head_id, ...mapping, ...(st.confirm.fingerprint ? { fingerprint: st.confirm.fingerprint } : {}) };
}
export type Readback = { st: SchedulesRead; schedule: LiveSchedule | null };
export type SchedStation = 'inventory' | 'ask' | 'wait' | 'investigate' | 'prepare' | 'review' | 'verify' | 'export';
export const STATIONS: SchedStation[] = ['inventory', 'ask', 'wait', 'investigate', 'prepare', 'review', 'verify', 'export'];
export const SAVE = 'schedules.inventory';
export const SEND = 'schedules.requests';
export const REMIND = 'schedules.reminder';
export const REPLY = 'schedules.reply';
export const REVIEW = 'income-schedules.review';
export const CONFIRM_MAPS = 'schedules.maps';
export const CORRECT = 'schedules.correction';
export const REDRAW = 'schedules.redraw';
export const RECORD_IDS = [SAVE, SEND, REMIND];
export const MONTHLY = [
  { value: 'separate', label: 'Handled separately' },
  { value: 'existing_output', label: 'Kept with the accounts' },
];

/** The station the line is at, from the read's own recordings and stage. */
export function stationOf(st: SchedulesRead): SchedStation {
  if (st.stage === 'complete') return 'verify';
  if (st.stage === 'output_review') return 'review';
  if (st.kind === 'income') return st.stage === 'withdrawn' ? 'review' : 'prepare';
  if (st.inventory === null) return 'inventory';
  if (st.requests === null) return 'ask';
  return 'wait';
}

export function scheduleStationCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  const out: CommandDescriptor[] = [];
  if (r.st.can_record) {
    out.push(recordCommand(SAVE, 'Save the inventory', 'inventory', ctx.workId, r.st), recordCommand(SEND, 'Send the requests', 'requests', ctx.workId, r.st), recordCommand(REMIND, 'Remind', 'reminder', ctx.workId, r.st));
  }
  // the hold on the account maps' review is acted on where it is (the server checks who may record it and refuses in words)
  const tokens = scheduleReview(r.st);
  if (tokens && r.st.confirm) out.push(makeCommand({ id: CONFIRM_MAPS, label: r.st.confirm.label, url: `/api/v1/work/${ctx.workId}/schedule-maps/confirmation`, tokens, action: null, successStatuses: [201] }));
  // a finance rule changed the mapping: drawing it again confirms nothing, so it carries no tokens
  if (r.st.confirm?.redraw && r.st.confirm.can) out.push(makeCommand({ id: REDRAW, label: r.st.confirm.label, url: `/api/v1/work/${ctx.workId}/schedule-maps/drawing`, tokens: {}, action: null, successStatuses: [201] }));
  // a held schedule is drawn again from the latest records of its month (the server says which)
  if (r.st.correction) {
    out.push(makeCommand({ id: CORRECT, label: r.st.correction.label, url: `/api/v1/work/${ctx.workId}/corrections`, tokens: { expected_revision: r.st.expected_revision, case_revision: r.st.case_revision }, action: null, fixed: { line: 'finance-schedules/v1', source: r.st.correction.source, reason: `${r.st.correction.label}.` }, successStatuses: [200] }));
  }
  // an owner answers the request sent to them: no station recording, the server checks the request was sent to this person
  if (r.st.mine.some((m) => !m.answered)) out.push(makeCommand({ id: REPLY, label: 'Send the evidence', url: `/api/v1/work/${ctx.workId}/schedule-reply`, tokens: {}, action: null, successStatuses: [200] }));
  return [...out, ...(r.schedule ? scheduleCommands(r.schedule, ctx) : [])];
}
