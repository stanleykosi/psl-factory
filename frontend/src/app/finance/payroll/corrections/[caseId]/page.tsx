import type { Metadata } from 'next';

import { PayrollCorrectionsView } from '@/features/payroll-corrections/PayrollCorrectionsView';

export const metadata: Metadata = { title: 'Payroll corrections · PSL Factory' };

/** The project comes only from the address; nothing restricted is put in the title or the address. */
export default async function PayrollCorrectionsPage({ params }: { params: Promise<{ caseId: string }> }) {
  const { caseId } = await params;
  return <PayrollCorrectionsView caseId={caseId} />;
}
