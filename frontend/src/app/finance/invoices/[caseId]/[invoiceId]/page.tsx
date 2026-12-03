import type { Metadata } from 'next';
import { notFound } from 'next/navigation';

import { InvoiceDocumentView } from '@/features/finance/invoice-document/InvoiceDocumentView';

// The title never names the invoice: a person without access must not learn it from the tab.
export const metadata: Metadata = { title: 'Invoice · PSL Factory' };

type Props = { params: Promise<{ caseId: string; invoiceId: string }> };

export default async function InvoiceDocumentPage({ params }: Props) {
  const { caseId, invoiceId } = await params;
  if (!/^\d{1,12}$/.test(invoiceId)) notFound();
  return <InvoiceDocumentView caseId={caseId} invoiceId={Number(invoiceId)} />;
}
