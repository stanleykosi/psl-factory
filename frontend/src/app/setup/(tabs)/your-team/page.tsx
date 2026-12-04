import type { Metadata } from 'next';

import { YourTeamPageView } from '@/features/setup/team/YourTeamView';

export const metadata: Metadata = { title: 'Your team · Setup · PSL Factory' };

export default function Page() {
  return <YourTeamPageView />;
}
