// 5 Dec 2026: the client SOW in PSL's layout (key 'sow', GET /work/{id}/sow) on a costing work, between the client
// discount and the commercial approvals. Sections and the save are described in sow.ts; the form is SowActions.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { sowCommands, sowSections, type SowRead } from './sow';
import { SowActions } from './SowActions';

export const sowAdapter: LineAdapter<SowRead> = {
  key: 'sow',
  read: (ref) => readPanel<SowRead>(ref),
  sections: (d) => sowSections(d),
  commands: (d, ctx) => sowCommands(d, ctx),
  Actions: SowActions,
};

registerLineAdapter(sowAdapter as LineAdapter);
