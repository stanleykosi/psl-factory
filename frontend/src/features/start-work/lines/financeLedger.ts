// F-141: Record a ledger source (SCR-04-*-ledger). The source is the one required record; the earlier capture it corrects is optional.
// The server derives the reference, so none is asked for.
import { engineForm } from '../engine/engine';

export const financeLedger = engineForm({
  key: 'finance-ledger/v1',
  drawerTitle: 'Record a ledger source',
  startLabel: 'Record source',
  labels: { evidence_id: { label: 'Ledger source' }, predecessor_id: { label: 'Continues' } },
  sources: { evidence_id: { kind: 'sources', field: 'evidence_id' }, predecessor_id: { kind: 'sources', field: 'predecessor_id' } },
  needs: ['evidence_id'],
});
