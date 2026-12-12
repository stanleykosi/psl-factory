import { Suspense } from 'react';
import { Reports } from '@/features/finance/reports/Reports';

export const metadata = { title: 'Finance reports · PSL Factory' };

export default function ReportsPage() {
  return <Suspense fallback={<p>Opening Finance…</p>}><Reports /></Suspense>;
}
