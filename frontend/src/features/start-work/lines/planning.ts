// F-139: Plan a project. The one record it starts from is the project's current planning packet. Planning starts by itself when
// Engagement is registered (9 Dec 2026, Line 5); this form is only for a project without that hand-off. No reference is typed:
// it is the project's own.
import { engineForm } from '../engine/engine';

export const planning = engineForm({
  key: 'planning/v1',
  drawerTitle: 'Plan a project',
  startLabel: 'Start planning',
  labels: {
    packet_id: {
      label: 'Signed SOW to plan from',
      help: 'The signed statement of work this project is planned from.',
      empty: 'No signed SOW to plan from yet. Planning starts once Costing has a signed SOW for this project.',
    },
  },
  sources: { packet_id: { kind: 'sources', field: 'packet_id' } },
  needs: ['packet_id'],
});
