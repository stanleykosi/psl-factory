import type { ReactNode } from 'react';

import { SetupScopeProvider } from '@/features/setup/SetupScope';

/** One read of the companies and workspaces for every Setup page (F-74). */
export default function SetupLayout({ children }: { children: ReactNode }) {
  return <SetupScopeProvider>{children}</SetupScopeProvider>;
}
