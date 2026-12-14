// 14 Dec 2026 (FL8 Cash forecast boards): the forecast line's work page as six stations (GET /work/{id}/forecast-stations) beside the existing
// forecast read (GET /work/{id}/forecast: the review roles, the disclosure, the actuals and the jobs). The review, the group review, the
// disclosure and the actuals are that read's own commands (features/forecast); the inputs and opening cash are the shared "station recorded"
// write. The page shows the months as the read gives them and works out nothing: unknown stays Unknown, never 0.
import type { paths } from '@/api/live-schema';
import type { LiveForecast } from '@/api/types';
import { forecastCommands } from '@/features/forecast/forecastCommands';
import type { CommandDescriptor, LineContext } from '@/features/workspace/adapter';

import { recordCommand } from '../line-stations/record';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type ForecastRead = Get<'/api/v1/work/{work_id}/forecast-stations'>;
export type Readback = { st: ForecastRead; forecast: LiveForecast | null };
export type FcStation = 'inputs' | 'opening' | 'review' | 'versions' | 'actuals' | 'roll';
export const STATIONS: FcStation[] = ['inputs', 'opening', 'review', 'versions', 'actuals', 'roll'];
export const SAVE_INPUTS = 'forecast-stations.inputs';
export const SAVE_OPENING = 'forecast-stations.opening';

/** The station the line is at, from the read's own stage and recordings. */
export function stationOf(st: ForecastRead): FcStation {
  if (st.stage === 'source' || st.stage === 'rework') return st.inputs_saved === null || st.stage === 'rework' ? 'inputs' : st.opening_saved === null ? 'opening' : 'review';
  if (st.stage === 'review' && st.can_review) return 'review';
  if (st.stage === 'calculate' || st.stage === 'review') return st.inputs_saved === null ? 'inputs' : st.opening_saved === null ? 'opening' : 'review';
  if (st.stage === 'complete') return 'versions';
  return 'versions';
}

export function forecastStationCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  const out: CommandDescriptor[] = [];
  if (r.st.can_record) {
    out.push(recordCommand(SAVE_INPUTS, 'Save the inputs', 'inputs', ctx.workId, r.st), recordCommand(SAVE_OPENING, 'Save the opening cash', 'opening', ctx.workId, r.st));
  }
  return [...out, ...(r.forecast ? forecastCommands(r.forecast, ctx) : [])];
}

export type Month = { month: string; opening: string | null; inflow: string | null; outflow: string | null; closing: string | null };

/** The forecast's months as the result carries them; a period that is not a month row is left out. */
export function monthsOf(f: LiveForecast | null): Month[] {
  const periods = (f?.result as { periods?: unknown } | null | undefined)?.periods;
  if (!Array.isArray(periods)) return [];
  const text = (v: unknown) => (typeof v === 'string' && v !== '' ? v : null);
  return periods.flatMap((p) => {
    const o = p as Record<string, unknown> | null;
    const month = o && text(o.month);
    return month ? [{ month, opening: text(o.opening), inflow: text(o.inflow), outflow: text(o.outflow), closing: text(o.closing) }] : [];
  });
}
