import type { Metadata } from 'next';

import { RecoveryRequestView } from '@/features/recovery/RecoveryRequestView';

export const metadata: Metadata = { title: 'Reset your password' };

export default function Page() {
  return <RecoveryRequestView />;
}
