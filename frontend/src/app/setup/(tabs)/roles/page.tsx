import type { Metadata } from 'next';

import { RolesPageView } from '@/features/setup/people/RolesView';

export const metadata: Metadata = { title: 'Roles · Setup · PSL Factory' };

export default function Page() {
  return <RolesPageView />;
}
