// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's station pages on the existing `accounting` panel and the stations read
// (GET /work/{id}/accounts-stations). On a page that is drawing the line's stations, the board's station is drawn, and the panel's older
// controls (the corrected extract of a returned run, recheck reviewers, reassess, the links) stay under it only when the read offers them; a
// page with no stations (viewing is null) keeps the F-105 and F-106 page exactly as it was. When the stations read fails, the older stations
// (Line up, Review, Publish) still draw read only and the others say they could not load.
import { accountingAdapter, accountingCommands } from '@/features/accounts-intake/accountingAdapter';
import { AccountingActions } from '@/features/accounts-intake/AccountingActions';
import { useViewedStation } from '@/features/stations/viewing';
import { readPanel, registerLineAdapter, type LineActionsProps, type LineAdapter } from '@/features/workspace/adapter';

import { AccountsStations } from './AccountsStations';
import { stationCommands } from './commands';
import type { Back, StationsRead } from './model';

function Actions(props: LineActionsProps<Back>) {
  const w = props.readback.work;
  const viewed = useViewedStation();
  if (viewed === null) return <AccountingActions {...props} />;
  const older = w.correction !== null || w.can_recheck_reviewers || w.can_reassess || props.ctx.state === 'owner_needed' || props.ctx.state === 'setup_needed';
  return (
    <>
      <AccountsStations {...props} />
      {older && <AccountingActions {...props} bare />}
    </>
  );
}

export const accountsStationsAdapter: LineAdapter<Back> = {
  ...(accountingAdapter as unknown as LineAdapter<Back>),
  read: async (ref, ctx) => {
    const base = await accountingAdapter.read(ref, ctx);
    let stations: StationsRead | null = null;
    try {
      stations = await readPanel<StationsRead>({ key: 'accounts-stations', url: `/api/v1/work/${ctx?.workId}/accounts-stations` });
    } catch {
      stations = null;
    }
    return { ...base, stations };
  },
  commands: (r, ctx) => [...accountingCommands(r, ctx), ...stationCommands(r.stations ?? null, ctx.workId)],
  Actions,
};

registerLineAdapter(accountsStationsAdapter as LineAdapter);
