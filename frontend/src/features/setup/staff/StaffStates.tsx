'use client';

import { usePathname } from 'next/navigation';

import type { ApiError } from '@/api/errors';
import { useMe } from '@/shell/AppShell';
import { visibleDestinations } from '@/shell/destinations';
import { LoadingState, NotOpenState, SignedOutState } from '@/shell/FrameStates';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';

import { noAccess } from '../read';

/** Access lost (401, 403, 404): the Setup frame goes with the read. Every other failure keeps the frame and offers Try again. */
export const accessLost = (error: ApiError) => error.kind === 'unauthenticated' || noAccess(error);

/** The states of a staff read other than success. 403 and 404 look the same and say nothing about the record. */
export function StaffReadState({ state, retry, what }: { state: { status: 'loading' } | { status: 'error'; error: ApiError }; retry: () => void; what: string }) {
  const pathname = usePathname() ?? '/setup/staff';
  const me = useMe();
  if (state.status === 'loading') return <LoadingState />;
  const { error } = state;
  if (error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
  if (noAccess(error)) return <NotOpenState first={visibleDestinations(me.destinations)[0]} />;
  return <WorkErrorCard message={`We couldn’t load ${what}. Your work is safe; nothing was changed.`} error={error} onRetry={retry} />;
}
