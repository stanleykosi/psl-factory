// 3 Dec 2026: the commercial approvals panel (key 'commercial-decisions', GET /work/{id}/commercial-decisions) on a costing work.
// Sections and writes are described in commercialDecisions.ts; the buttons are CommercialDecisionsActions.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { CommercialDecisionsActions } from './CommercialDecisionsActions';
import { decisionCommands, decisionSections, type Decisions } from './commercialDecisions';

export const commercialDecisionsAdapter: LineAdapter<Decisions> = {
  key: 'commercial-decisions',
  read: (ref) => readPanel<Decisions>(ref),
  sections: (d) => decisionSections(d),
  commands: (d, ctx) => decisionCommands(d, ctx),
  Actions: CommercialDecisionsActions,
};

registerLineAdapter(commercialDecisionsAdapter as LineAdapter);
