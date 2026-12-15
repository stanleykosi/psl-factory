import type { Metadata } from 'next';

import { BusinessUnitsPageView } from '@/features/setup/business-units/BusinessUnitsView';

export const metadata: Metadata = { title: 'Business units · Setup · PSL Factory' };

export default function Page() {
  return <BusinessUnitsPageView />;
}
