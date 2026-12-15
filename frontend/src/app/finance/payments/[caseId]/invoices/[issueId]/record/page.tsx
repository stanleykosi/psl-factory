import type { Metadata } from 'next';
import { PaymentRecord } from '@/features/finance/bank-payment/PaymentRecord';

export const metadata: Metadata = { title: 'Invoice payment · PSL Factory' };

export default async function PaymentRecordPage({ params }: { params: Promise<{ caseId: string; issueId: string }> }) {
  const { caseId, issueId } = await params;
  return <PaymentRecord key={`${caseId}/${issueId}`} caseId={caseId} issueId={issueId} />;
}
