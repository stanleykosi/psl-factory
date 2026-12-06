import type { Metadata } from 'next';
import { Suspense } from 'react';

import { RouteSkeleton } from '@/components';
import { routeCaseId } from '@/features/projects/model';
import { RetrospectivePage } from '@/features/retrospective/RetrospectiveView';

// The title never names the project: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Project retrospective · PSL Factory' };

/** /projects/<case_id>/retrospective?dossier=&meeting=&version=: a page of its own, not a project tab. */
export default async function RetrospectiveRoute({ params }: { params: Promise<{ caseId: string }> }) {
  const { caseId } = await params;
  return (
    <Suspense fallback={<RouteSkeleton />}>
      <RetrospectivePage caseId={routeCaseId(caseId)} />
    </Suspense>
  );
}
