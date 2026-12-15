import type { Metadata } from 'next';
import { Suspense } from 'react';

import { RouteSkeleton } from '@/components';
import { OverviewPage } from '@/features/overview/OverviewPage';

export const metadata: Metadata = { title: 'Overview · PSL Factory' };

/** The period comes from the address (useSearchParams needs a Suspense boundary so `next build` can prerender the route). */
export default function Page() {
  return (
    <Suspense fallback={<RouteSkeleton />}>
      <OverviewPage />
    </Suspense>
  );
}
