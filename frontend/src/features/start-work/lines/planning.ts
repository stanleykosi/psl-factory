// F-139: Plan a project. The one record it starts from is the project's current planning packet.
import { engineForm } from '../engine/engine';

export const planning = engineForm({
  key: 'planning/v1',
  drawerTitle: 'Plan a project',
  startLabel: 'Start planning',
  labels: { packet_id: { label: 'Planning packet' } },
  sources: { packet_id: { kind: 'sources', field: 'packet_id' } },
  needs: ['packet_id'],
});
