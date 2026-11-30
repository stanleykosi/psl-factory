import type { Metadata } from 'next';

import { AdjustmentPage } from '@/features/accounting-adjustment/AdjustmentView';
import { routeCaseId } from '@/features/projects/model';

// The title never names the project or the adjustment: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Accounting adjustment · PSL Factory' };

const ID = /^[1-9]\d{0,9}$/;

/** /projects/<case_id>/accounting-adjustments/<id>?work=<work id>: the optional `work` carries the back link to the work item. */
export default async function AdjustmentRoute({ params, searchParams }: { params: Promise<{ caseId: string; adjustmentId: string }>; searchParams: Promise<{ work?: string | string[] }> }) {
  const { caseId, adjustmentId } = await params;
  const { work } = await searchParams;
  const workId = typeof work === 'string' && ID.test(work) ? Number(work) : null;
  // an id that is not a number is the same unavailable record as a missing one
  const id = ID.test(adjustmentId) ? Number(adjustmentId) : 0;
  return <AdjustmentPage caseId={routeCaseId(caseId)} adjustmentId={id} workId={workId} />;
}
