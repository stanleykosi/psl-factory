// F-115: the hypercare line (delivery-hypercare/v1, SCR-46). Two panels, each with its own adapter: `stability` (the result, criteria, checks
// and readings; its Actions draw the open issues and the next step) and `stability/events` (release and acceptance, display only).
// F-115B describes the observation and criteria writes (hypercareForms.ts); pause and continue are the work item's own controls.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { eventsSections, type Stability, type StabilityEvents } from './hypercareModel';
import { HypercareActions } from './HypercareActions';
import { hypercareCommands } from './hypercareForms';

export const stabilityAdapter: LineAdapter<Stability> = {
  key: 'stability',
  read: (ref) => readPanel<Stability>(ref),
  // 10 Dec 2026 (L15 boards): the stability records sit inside the station pages and their Reference drawer (HypercareActions)
  sections: () => [],
  commands: (s, ctx) => hypercareCommands(s, ctx),
  Actions: HypercareActions,
};

export const eventsAdapter: LineAdapter<StabilityEvents> = {
  key: 'stability/events',
  read: (ref) => readPanel<StabilityEvents>(ref),
  sections: (e) => eventsSections(e),
};

registerLineAdapter(stabilityAdapter as LineAdapter);
registerLineAdapter(eventsAdapter as LineAdapter);
