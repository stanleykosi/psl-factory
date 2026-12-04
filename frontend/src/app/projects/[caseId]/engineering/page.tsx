import { EngineeringTracker } from '@/features/projects/EngineeringTracker';

export const metadata = { title: 'Engineering work · PSL Factory' };

export default async function EngineeringPage({ params, searchParams }: {
  params: Promise<{ caseId: string }>;
  searchParams: Promise<{ q?: string }>;
}) {
  const { caseId } = await params;
  const { q } = await searchParams;
  return <EngineeringTracker key={caseId} caseId={caseId} initialSearch={typeof q === 'string' ? q.slice(0, 120) : ''} />;
}
