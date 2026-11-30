'use client';

// F-111B: one press button for the issue page's forms. It is disabled while any write runs or is locked and says why beside itself;
// it sends nothing itself: the caller's `onPress` calls `panel.run` once.
import { Button } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { WorkCommandOutcome } from '@/features/workspace/useWorkCommand';

import type { Done } from './issueFollowupCommands';

export type Panel = {
  busy: boolean;
  pending: string | null;
  /** The reason a command may not be pressed from a lock, or null. */
  lockedReason: (id: string) => string | null;
  run: (done: Done, command: CommandDescriptor, inputs: Record<string, unknown>) => Promise<WorkCommandOutcome>;
};

export function Press({ panel, command, label, held, onPress, kind = 'primary' }: { panel: Panel; command: CommandDescriptor; label: string; held: string | null; onPress: () => void; kind?: 'primary' | 'secondary' | 'reject' }) {
  const reason = command.disabledReason ?? panel.lockedReason(command.id) ?? held;
  return (
    <Button kind={kind} disabled={panel.busy || reason !== null} busy={panel.pending === command.id} busyLabel="Working…" reason={reason} onClick={onPress}>
      {label}
    </Button>
  );
}
