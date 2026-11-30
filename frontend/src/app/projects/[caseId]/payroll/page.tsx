import type { Metadata } from 'next';

import { RequestsPage } from '@/features/finance/payroll/RequestsPage';
import { routeCaseId } from '@/features/projects/model';

// The title never names the project or the payroll record: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Payroll · PSL Factory' };

/** /projects/<case_id>/payroll: a page of its own, not a project tab. The page draws its own loading and refusal states. */
export default async function PayrollRoute({ params }: { params: Promise<{ caseId: string }> }) {
  const { caseId } = await params;
  return <RequestsPage caseId={routeCaseId(caseId)} />;
}
