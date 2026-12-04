'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { useMe } from '@/shell/AppShell';

/** Setup opens on Rules; a team lead who is not an administrator opens on their own team. */
export default function SetupPage() {
  const router = useRouter();
  const me = useMe();
  const target = !me.positions.some((p) => p.role === 'admin') && me.positions.some((p) => p.mode === 'lead') ? '/setup/your-team' : '/setup/rules';
  useEffect(() => router.replace(target), [router, target]);
  return null;
}
