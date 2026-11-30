import type { Metadata } from 'next';

import { PersonPageView } from '@/features/setup/staff/PersonView';

export const metadata: Metadata = { title: 'Staff account · Setup · PSL Factory' };

export default async function Page({ params }: { params: Promise<{ personId: string }> }) {
  const { personId } = await params;
  return <PersonPageView personId={personId} />;
}
