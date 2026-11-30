'use client';

// F-103B: one press button for the forecast forms. It is off while any write runs or is locked and says why beside itself; it sends nothing
// itself (the caller's `onPress` calls `send.run` once). Sending, the press lock and error words are useWorkCommand's.
import { Button } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { ALL_IDS, TEXT } from './forecastCommands';

export type Send = ReturnType<typeof useWorkCommand>;

/** The reason this control may not be pressed, or null: the descriptor's own, a lock on this or any forecast write, then the form's. */
export const pressReason = (send: Send, command: CommandDescriptor, held: string | null) =>
  command.disabledReason ?? send.lockedReason(command.id) ?? (ALL_IDS.some((id) => send.lockedReason(id) !== null) ? TEXT.locked : null) ?? held;

/** `sharedReason`: the id of one line that says why, drawn once for several buttons that share it (the three verdicts); the buttons point to it. */
export function Press({ send, command, label, held, onPress, kind = 'primary', sharedReason }: { send: Send; command: CommandDescriptor; label: string; held: string | null; onPress: () => void; kind?: 'primary' | 'secondary' | 'reject'; sharedReason?: string }) {
  const reason = pressReason(send, command, held);
  return (
    <Button
      kind={kind}
      disabled={send.busy || reason !== null}
      busy={send.pending === command.id}
      busyLabel="Working…"
      {...(sharedReason ? { 'aria-describedby': reason !== null ? sharedReason : undefined } : { reason })}
      onClick={onPress}
    >
      {label}
    </Button>
  );
}
