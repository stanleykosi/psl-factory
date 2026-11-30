// F-104B: SCR-58 part 2. Part 1's adapter (key `incumbent-reference`) with this feature's `Actions` around its panel: the lineage
// row, the duplicate card and resolve form, the packets and their review, re-check and restart. Same read, same sections.
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';
import { ledgerSourceAdapter } from '@/features/ledger-source/ledgerSourceAdapter';
import type { Readback } from '@/features/ledger-source/labels';

import { LedgerResolutionActions } from './LedgerResolutionActions';

// `read` goes through part 1's adapter object at call time, so one read serves both and a test that replaces it replaces it for both
export const ledgerResolutionAdapter: LineAdapter<Readback> = { ...ledgerSourceAdapter, read: (ref, ctx) => ledgerSourceAdapter.read(ref, ctx), Actions: LedgerResolutionActions };

registerLineAdapter(ledgerResolutionAdapter as LineAdapter);
