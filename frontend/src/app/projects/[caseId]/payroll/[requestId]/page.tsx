import type { Metadata } from 'next';

import { RequestPage } from '@/features/finance/payroll/RequestPage';
import { routeCaseId } from '@/features/projects/model';

export const metadata: Metadata = { title: 'Payroll · PSL Factory' };

/** /projects/<case_id>/payroll/<request_id>: one payroll request, its files and the start of matching. */
export default async function PayrollRequestRoute({ params }: { params: Promise<{ caseId: string; requestId: string }> }) {
  const { caseId, requestId } = await params;
  return <RequestPage caseId={routeCaseId(caseId)} requestSegment={requestId} />;
}
