// 14 Dec 2026 (FL2 Ledger boards): the ledger line's station pages on the existing `incumbent-reference` panel. On a page that is drawing the
// line's stations (the work page names one), the board's station is drawn and the panel's own sections stay behind its Reference; a page
// with no stations (viewing is null) keeps the F-104 and F-104B page exactly as it was.
import { registerLineAdapter, type LineAdapter, type LineActionsProps } from '@/features/workspace/adapter';
import type { Readback } from '@/features/ledger-source/labels';
import { ledgerResolutionAdapter } from '@/features/ledger-source-resolution/ledgerResolutionAdapter';
import { LedgerResolutionActions } from '@/features/ledger-source-resolution/LedgerResolutionActions';
import { useViewedStation } from '@/features/stations/viewing';

import { LedgerStations } from './LedgerStations';
import { isLater } from './laterModel';

function Actions(props: LineActionsProps<Readback>) {
  const viewed = useViewedStation();
  if (isLater(viewed)) return null;   // the line's later stations are drawn by the `ledger-stations` panel
  return viewed === null ? <LedgerResolutionActions {...props} /> : <LedgerStations {...props} />;
}

export const ledgerStationsAdapter: LineAdapter<Readback> = { ...ledgerResolutionAdapter, read: (ref, ctx) => ledgerResolutionAdapter.read(ref, ctx), Actions };

registerLineAdapter(ledgerStationsAdapter as LineAdapter);
