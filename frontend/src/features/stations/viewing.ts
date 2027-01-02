'use client';

// 10 Dec 2026: which station's page is on screen. The current one until the reader picks another in the station bar; a press that moves the
// line on takes the page to the new current station. Every station is clickable by anyone who may see the work; a past station is read only.
import { createContext, useContext, useState } from 'react';

import type { LinePage } from '@/features/work-item/live/LineStations';

/** The station page being looked at; each station's form draws only when it holds that station. */
export const StationViewContext = createContext<string | null>(null);
export const useViewedStation = () => useContext(StationViewContext);
/** The station bar's own setter, for a link on one station's page to another; null where there is no bar. */
export const StationPickContext = createContext<((key: string) => void) | null>(null);

/** The station on screen and the setter the bar calls: `picked`, else the page's current station, else the last. */
export function useViewing(page: Pick<LinePage, 'current' | 'stations'> | null, refreshing = false): [string | null, (key: string | null) => void] {
  const [picked, setPicked] = useState<string | null>(null);
  const current = page?.current ?? null;
  const [seen, setSeen] = useState<string | null>(current);
  if (refreshing && !page) return [picked ?? seen, setPicked];
  if (current !== seen) {
    setSeen(current);
    setPicked(null);
  }
  const viewing = page ? (picked ?? current ?? page.stations[page.stations.length - 1]?.key ?? null) : null;
  return [viewing, setPicked];
}
