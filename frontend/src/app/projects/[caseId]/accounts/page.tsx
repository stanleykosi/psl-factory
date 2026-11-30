import type { Metadata } from 'next';

import { AccountsIntakePage } from '@/features/accounts-intake/AccountsIntakeView';
import { routeCaseId } from '@/features/projects/model';

// The title never names the project: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Management accounts · PSL Factory' };

/** /projects/<case_id>/accounts: a page of its own, not a project tab. The page draws its own loading state. */
export default async function AccountsRoute({ params }: { params: Promise<{ caseId: string }> }) {
  const { caseId } = await params;
  return <AccountsIntakePage caseId={routeCaseId(caseId)} />;
}
