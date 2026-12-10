import type { Metadata } from 'next';

import { ReceivedBidStations } from '@/features/rfp/ReceivedBidStations';

// The title never names the bid: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Log a received bid · PSL Factory' };

export default async function ReceivedBidPage({ params }: { params: Promise<{ caseId: string }> }) {
  const { caseId } = await params;
  return <ReceivedBidStations caseId={caseId} />;
}
