import type { Metadata } from 'next';

import { ReportPage } from '@/features/finance/payroll/ReportPage';
import { routeCaseId } from '@/features/projects/model';

export const metadata: Metadata = { title: 'Payroll report · PSL Factory' };

/** /projects/<case_id>/payroll/reports/<publication_id>: the staff cost by business unit and the questions to HR. */
export default async function PayrollReportRoute({ params }: { params: Promise<{ caseId: string; publicationId: string }> }) {
  const { caseId, publicationId } = await params;
  return <ReportPage caseId={routeCaseId(caseId)} publicationSegment={publicationId} />;
}
