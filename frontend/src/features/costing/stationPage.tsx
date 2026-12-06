'use client';

// 6 Dec 2026: the top of a work page on PSL's Costing line (GET /work/{id}/sow with psl_layout true). PSL's own stations
// (Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, Client signs) and the real next step for this
// reader, drawn by the shared line top (work-item/live/LineStations) that every line uses; the SOW read says more about the next
// step than the tracking read, so a Costing line in PSL's layout reads it from here. Nothing here decides who may act.
import { LineNextStep, LineStationBar, stationFormId, type LinePage } from '@/features/work-item/live/LineStations';

import type { SowRead } from './sow';

export type PslPage = LinePage;
export { stationFormId };

/** The station page of a read, or null for a line that is not in PSL's layout (it keeps the shared top from its tracking read). */
export function pslPageOf(read: unknown): PslPage | null {
  const d = read as Partial<SowRead> | null;
  if (!d || d.psl_layout !== true || !d.next_step || !d.stations || d.stations.length === 0) return null;
  return { stations: d.stations, current: d.current_station ?? null, next: d.next_step, closed: d.closure != null };
}

// the panel that holds each station's form or its reference card; the scope, estimates, split, bid price and SOW forms are all the SOW panel's
const PANELS: Record<string, string> = { costing: 'project-rates', approvals: 'commercial-decisions' };

/** The panel to draw first, under the Next step: the one for the current station (none once the line is through). */
export const panelFor = (page: PslPage): string | null => (page.current ? (PANELS[page.current] ?? 'sow') : null);

export const PslStationBar = ({ page }: { page: PslPage }) => <LineStationBar page={page} label="Costing stations in order" />;
export const PslNextStep = LineNextStep;
