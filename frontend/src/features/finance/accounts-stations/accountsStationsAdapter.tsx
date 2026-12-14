// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's station pages on the existing `accounting` panel. On a page that is
// drawing the line's stations, the board's station is drawn, and the panel's older controls (the corrected extract of a returned run,
// recheck reviewers, reassess, the links) stay under it only when the read offers them; a page with no stations (viewing is null) keeps the
// F-105 and F-106 page exactly as it was.
import { accountingAdapter, type Readback } from '@/features/accounts-intake/accountingAdapter';
import { AccountingActions } from '@/features/accounts-intake/AccountingActions';
import { useViewedStation } from '@/features/stations/viewing';
import { registerLineAdapter, type LineActionsProps, type LineAdapter } from '@/features/workspace/adapter';

import { AccountsStations } from './AccountsStations';

function Actions(props: LineActionsProps<Readback>) {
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

export const accountsStationsAdapter: LineAdapter<Readback> = { ...accountingAdapter, read: (ref, ctx) => accountingAdapter.read(ref, ctx), Actions };

registerLineAdapter(accountsStationsAdapter as LineAdapter);
