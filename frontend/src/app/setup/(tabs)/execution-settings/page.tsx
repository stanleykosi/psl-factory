import type { Metadata } from 'next';

import { ExecutionSettingsPageView } from '@/features/setup/execution/ExecutionSettingsView';

export const metadata: Metadata = { title: 'Execution settings · Setup · PSL Factory' };

export default function Page() {
  return <ExecutionSettingsPageView />;
}
