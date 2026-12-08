import type { Metadata } from 'next';
import { redirect } from 'next/navigation';

import { OutcomeView } from '@/features/rfp/OutcomeView';
import { isLiveWorkId } from '@/features/work-item/live/model';

// The title never names the item: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Record the outcome · PSL Factory' };

type Props = { params: Promise<{ id: string }> };

export default async function OutcomePage({ params }: Props) {
  const { id } = await params;
  if (isLiveWorkId(id)) redirect(`/work/${id}`);
  return <OutcomeView id={id} />;
}
