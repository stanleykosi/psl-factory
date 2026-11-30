import type { Metadata } from 'next';

import { RowsPage } from '@/features/finance/payroll/RowsPage';
import { routeCaseId } from '@/features/projects/model';

export const metadata: Metadata = { title: 'Payroll · PSL Factory' };

/** /projects/<case_id>/payroll/inputs/<input_id>: the rows of one imported file, for the people the API admits. */
export default async function PayrollInputRoute({ params }: { params: Promise<{ caseId: string; inputId: string }> }) {
  const { caseId, inputId } = await params;
  return <RowsPage caseId={routeCaseId(caseId)} kind="input" idSegment={inputId} workSegment={null} />;
}
