import { redirect } from 'next/navigation';

// Keep saved links to the original invoice list working. Issued documents
// still have their own /finance/invoices/[caseId]/[invoiceId] route.
export default function InvoiceList() {
  redirect('/finance/payments');
}
