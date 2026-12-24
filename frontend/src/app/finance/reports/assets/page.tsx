import { Suspense } from 'react';

import { AssetBooks } from '@/features/finance/asset-books/AssetBooks';

export const metadata = { title: 'Fixed asset schedule · PSL Factory' };

export default function FixedAssetSchedulePage() {
  return <Suspense fallback={<p>Opening the schedule…</p>}><AssetBooks /></Suspense>;
}
