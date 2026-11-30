import type { Metadata } from 'next';

import { RecoveryLinkView } from '@/features/recovery/RecoveryLinkView';

// The recovery token travels in the link's fragment; no referrer is sent from this page.
export const metadata: Metadata = { title: 'Choose a new password', referrer: 'no-referrer' };

export default function Page() {
  return <RecoveryLinkView />;
}
