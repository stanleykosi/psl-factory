// F-139: Prepare a commercial submission. The one record it starts from is a current commercial revision of the project.
import { engineForm } from '../engine/engine';

export const commercial = engineForm({
  key: 'commercial/v1',
  drawerTitle: 'Prepare a commercial submission',
  startLabel: 'Start submission',
  labels: { head_id: { label: 'Commercial revision' } },
  sources: { head_id: { kind: 'sources', field: 'head_id' } },
  needs: ['head_id'],
});
