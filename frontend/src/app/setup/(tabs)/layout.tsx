import { Suspense, type ReactNode } from 'react';

import { RouteSkeleton } from '@/components';
import { SetupLayoutFrame } from '@/features/setup/SetupFrame';

/** One frame for the eight Setup tabs (the delivery rules page outside this group draws its own header). The tab links read the address, so the frame waits behind a boundary for `next build`. */
export default function SetupTabsLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<RouteSkeleton />}>
      <SetupLayoutFrame>{children}</SetupLayoutFrame>
    </Suspense>
  );
}
