'use client';

// 6 Dec 2026: the top of a work page on PSL's Costing line (GET /work/{id}/sow with psl_layout true). PSL's own stations
// (Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, Client signs) and the real next step for this
// reader, drawn by the shared line top (work-item/live/LineStations) that every line uses; the SOW read says more about the next
// step than the tracking read, so a Costing line in PSL's layout reads it from here. Nothing here decides who may act.
import { createContext, useContext } from 'react';

import { LineNextStep, stationFormId, type LinePage } from '@/features/work-item/live/LineStations';
import { StationBlocks } from '@/features/work-item/live/StationBlocks';

import type { SowRead } from './sow';

export type PslPage = LinePage;
export { stationFormId };

/** The station page of a read, or null for a line that is not in PSL's layout (it keeps the shared top from its tracking read). */
export function pslPageOf(read: unknown): PslPage | null {
  const d = read as Partial<SowRead> | null;
  if (!d || d.psl_layout !== true || !d.next_step || !d.stations || d.stations.length === 0) return null;
  // 7 Dec 2026: the bid outcome is a block of its own (nine in all); a path without a bid shows it as Skipped
  const stations: LinePage['stations'] = d.stations.some((st) => st.key === 'bid')
    ? d.stations
    : d.stations.flatMap((st) => (st.key === 'approvals' ? [st, { key: 'bid', label: 'Bid outcome', status: 'skipped' as const }] : [st]));
  return { stations, current: d.current_station ?? null, next: d.next_step, closed: d.closure != null };
}

// 7 Dec 2026 (CON-SP-F): the station page being looked at (the current one until the reader picks another in the block bar); each panel's
// form draws only when it holds that station.
export const StationViewContext = createContext<string | null>(null);
export const useViewedStation = () => useContext(StationViewContext);

// the panel that holds each station's page: the approvals and the SOW review are the decisions panel's; every other station is the SOW panel's
const PANELS: Record<string, string> = { approvals: 'commercial-decisions', review: 'commercial-decisions' };

/** The panel that holds a station's page. */
export const panelOf = (station: string): string => PANELS[station] ?? 'sow';

/** The panel to draw first, under the station bar: the one for the station being looked at (none once the line is through and nothing is picked). */
export const panelFor = (page: PslPage, viewing: string | null = null): string | null => {
  const key = viewing ?? page.current ?? page.stations[page.stations.length - 1]?.key ?? null;
  return key ? (PANELS[key] ?? 'sow') : null;
};

/** The current block's words when it is not the reader's turn: the automatic Costing says what it is doing, any other station whose turn it is. */
export function currentText(page: PslPage): string {
  if (page.current === 'costing') return /^Calculating/.test(page.next.text) ? 'Calculating' : /^The cost is calculated/.test(page.next.text) ? 'Calculated' : 'Waiting';
  const who = /^Waiting for (the project’s PM|the PMO Lead|Finance|the CEO|the client)/.exec(page.next.text)?.[1];
  return who ? `With ${who.replace('the project’s ', '')}` : 'Not your turn';
}

export const PslStationBar = ({ page, viewing, onSelect }: { page: PslPage; viewing: string | null; onSelect: (key: string) => void }) => (
  <StationBlocks page={page} label="Costing stations in order" viewing={viewing} onSelect={onSelect} current={{ text: currentText(page) }} />
);
export const PslNextStep = LineNextStep;
