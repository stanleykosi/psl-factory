import type { Metadata } from 'next';

import { AppointmentsPageView } from '@/features/setup/AppointmentsView';

export const metadata: Metadata = { title: 'Who does what · Setup · PSL Factory' };

export default function Page() {
  return <AppointmentsPageView />;
}
