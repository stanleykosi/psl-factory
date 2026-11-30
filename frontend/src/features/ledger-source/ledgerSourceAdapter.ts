// F-104: the ledger source line (finance-ledger/v1, SCR-58 part 1). The work read lists one panel, `incumbent-reference`; this adapter
// reads it, maps it to sections (labels.ts) and describes the two writes (record an observation with its proof, approve or reject).
// LedgerSourcePanel draws the forms and sends them. Duplicate and reference-correction resolutions, recheck and restart are F-104B.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { ledgerCommands, ledgerSections, type Readback } from './labels';
import { LedgerSourcePanel } from './LedgerSourcePanel';

export const ledgerSourceAdapter: LineAdapter<Readback> = {
  key: 'incumbent-reference',
  read: (ref) => readPanel<Readback>(ref),
  sections: (readback) => ledgerSections(readback),
  commands: ledgerCommands,
  Actions: LedgerSourcePanel,
};

registerLineAdapter(ledgerSourceAdapter as LineAdapter);
