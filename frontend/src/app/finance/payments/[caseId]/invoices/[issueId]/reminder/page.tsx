import type { Metadata } from 'next';

import { ReminderView } from '@/features/finance/reminder/ReminderView';

// The title never names the invoice: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Payment reminder · PSL Factory' };

type Props = { params: Promise<{ caseId: string; issueId: string }> };

export default async function ReminderPage({ params }: Props) {
  const { caseId, issueId } = await params;
  return <ReminderView caseId={caseId} issueId={issueId} />;
}
