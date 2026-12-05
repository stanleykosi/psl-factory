import type { Metadata } from 'next';

import { PresalePageView } from '@/features/setup/presale/PresaleView';

export const metadata: Metadata = { title: 'Pre-sale decisions · Setup · PSL Factory' };

export default function Page() {
  return <PresalePageView />;
}
