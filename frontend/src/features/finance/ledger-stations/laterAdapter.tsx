// 14 Dec 2026 (FL2 Trial balance, Business units and Review unit totals boards): the ledger line's three later stations. The work read lists
// the panel `ledger-stations` (GET /api/v1/work/{id}/ledger-stations). The page draws nothing unless one of its stations is on screen; the
// line's first two stations are drawn by the `incumbent-reference` panel.
import { call, liveApi } from '@/api/client';
import { useViewedStation } from '@/features/stations/viewing';
import { registerLineAdapter, type LineActionsProps, type LineAdapter } from '@/features/workspace/adapter';

import { LaterStations } from './LaterStations';
import { isLater, laterCommands, type Read } from './laterModel';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Read> {
  if (!ctx) throw new Error('The ledger stations page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/ledger-stations', { params: { path: { work_id: ctx.workId } } }));
}

function Actions(props: LineActionsProps<Read>) {
  return isLater(useViewedStation()) ? <LaterStations {...props} /> : null;
}

export const laterStationsAdapter: LineAdapter<Read> = { key: 'ledger-stations', read, sections: () => [], commands: laterCommands, Actions };

registerLineAdapter(laterStationsAdapter as LineAdapter);
