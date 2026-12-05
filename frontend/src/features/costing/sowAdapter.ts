// 5 Dec 2026: the Costing line's stations in PSL's way of working and the client SOW (key 'sow', GET /work/{id}/sow), between
// the client discount and the commercial approvals. Sections and saves are described in sow.ts; the forms are SowActions.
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
