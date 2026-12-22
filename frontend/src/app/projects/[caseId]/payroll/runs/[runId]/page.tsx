import type { Metadata } from 'next';

import { RowsPage } from '@/features/finance/payroll/RowsPage';
import { routeCaseId } from '@/features/projects/model';

export const metadata: Metadata = { title: 'Payroll · PSL Factory' };

/** /projects/<case_id>/payroll/runs/<run_id>?work=<work_id>: HR's view of a matching run. */
export default async function PayrollRunRoute({ params, searchParams }: { params: Promise<{ caseId: string; runId: string }>; searchParams: Promise<{ work?: string | string[] }> }) {
  const { caseId, runId } = await params;
  const { work } = await searchParams;
  return <RowsPage caseId={routeCaseId(caseId)} kind="run" idSegment={runId} workSegment={Array.isArray(work) ? '' : work ?? null} />;
}
