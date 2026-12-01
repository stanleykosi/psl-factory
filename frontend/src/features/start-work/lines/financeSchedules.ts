// F-141: Income detail or schedule inventory (SCR-04-*-schedules). The schedule rows are read from the chosen proof by the server, so the
// optional payload is sent as null. The mapping note belongs to income detail only; the server refuses one on an inventory.
import { engineForm } from '../engine/engine';

export const financeSchedules = engineForm({
  key: 'finance-schedules/v1',
  drawerTitle: 'Income detail or schedule inventory',
  startLabel: 'Start schedule',
  skip: ['payload'],
  fixed: { payload: null },
  labels: {
    kind: { label: 'Kind', valueLabels: { income: 'Income detail', inventory: 'Inventory' } },
    parent_id: { label: 'Mapping note' },
    evidence_id: { label: 'Proof' },
  },
  sources: { parent_id: { kind: 'sources', field: 'parent_id' }, evidence_id: { kind: 'sources', field: 'evidence_id' } },
  needs: ['kind', 'evidence_id'],
});
