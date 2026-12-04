'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { tabsFor } from '@/features/setup/SetupFrame';
import { useMe } from '@/shell/AppShell';

/** Setup opens on Rules; a team lead who is not an administrator opens on their own team. */
export default function SetupPage() {
  const router = useRouter();
  const me = useMe();
  const target = tabsFor(me)[0]?.key === 'your-team' ? '/setup/your-team' : '/setup/rules';
  useEffect(() => router.replace(target), [router, target]);
  return null;
}
