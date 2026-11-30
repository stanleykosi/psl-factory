// CMP-03 on a row of the verified and exceptions lists: one segment per station with the station's words beside it.
// A row the server gives no station (restricted work) draws nothing. Imported by path, not through the index, because
// it reads My work's station words.
import { MiniStationBar, type StationStatus } from '@/components';
import { miniSegments, stationText } from '@/features/my-work/model';

import type { WorkListRow } from './types';

const STATUS: Record<string, StationStatus> = { d: 'done', p: 'person', a: 'agent', w: 'waiting', s: 'stopped', v: 'verified', '': 'todo' };

export function RowStations({ row, className }: { row: WorkListRow; className?: string }) {
  if (!row.station) return null;
  return <MiniStationBar className={className} stations={miniSegments(row.station, row.state).map((cls) => STATUS[cls])} text={stationText(row.station, row.state)} />;
}
