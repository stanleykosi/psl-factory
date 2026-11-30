'use client';

import { usePathname } from 'next/navigation';

import { SignedOutState } from '@/shell/FrameStates';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';

import { noAccess, type ReadState } from './read';
import { NoAccessNote } from './SetupScope';
import { LoadingState } from '@/shell/FrameStates';

/** The states of a workspace read other than success: loading, signed out, no access (the selector above stays usable) and a failure with Retry. */
export function SetupReadState({ state, retry, what }: { state: ReadState<unknown>; retry: () => void; what: string }) {
  const pathname = usePathname() ?? '/setup/rules';
  if (state.status === 'loading') return <LoadingState />;
  if (state.status !== 'error') return null;
  const { error } = state;
  if (error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
  if (noAccess(error)) return <NoAccessNote />;
  return <WorkErrorCard message={`We couldn’t load ${what}. Your work is safe; nothing was changed.`} error={error} onRetry={retry} />;
}
