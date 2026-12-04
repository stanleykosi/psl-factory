// 4 Dec 2026: the client discount panel (key 'proposal-discount', GET /work/{id}/proposal-discount) on a costing work, above
// the commercial approvals. Sections and writes are described in proposalDiscount.ts; the forms are ProposalDiscountActions.
import { readPanel, registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { ProposalDiscountActions } from './ProposalDiscountActions';
import { discountCommands, discountSections, type DiscountRead } from './proposalDiscount';

export const proposalDiscountAdapter: LineAdapter<DiscountRead> = {
  key: 'proposal-discount',
  read: (ref) => readPanel<DiscountRead>(ref),
  sections: (d) => discountSections(d),
  commands: (d, ctx) => discountCommands(d, ctx),
  Actions: ProposalDiscountActions,
};

registerLineAdapter(proposalDiscountAdapter as LineAdapter);
