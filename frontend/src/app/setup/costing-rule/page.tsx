import type { Metadata } from 'next';

import { CostingRulePageView } from '@/features/setup/costing/CostingRuleView';

export const metadata: Metadata = { title: 'Costing rule · Setup · PSL Factory' };

export default function Page() {
  return <CostingRulePageView />;
}
