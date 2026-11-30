import type { Metadata } from 'next';

import { StaffPageView } from '@/features/setup/staff/StaffView';

export const metadata: Metadata = { title: 'Staff accounts · Setup · PSL Factory' };

export default function Page() {
  return <StaffPageView />;
}
