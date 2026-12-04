// 4 Dec 2026: the project's rates by role (key 'project-rates', GET /work/{id}/project-rates) on a costing work, above the
// client discount. Sections and writes are described in projectRates.ts; the forms are ProjectRatesActions.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { ProjectRatesActions } from './ProjectRatesActions';
import { rateCommands, rateSections, type RatesRead } from './projectRates';

export const projectRatesAdapter: LineAdapter<RatesRead> = {
  key: 'project-rates',
  read: (ref) => readPanel<RatesRead>(ref),
  sections: (d) => rateSections(d),
  commands: (d, ctx) => rateCommands(d, ctx),
  Actions: ProjectRatesActions,
};

registerLineAdapter(projectRatesAdapter as LineAdapter);
