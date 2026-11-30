'use client';

// F-115B: the press button the three hypercare controls share. It is off while any write runs or is locked, and says why beside itself.
// It sends nothing: the caller's `onPress` calls `send.run` once. Sending, the press lock and error words are useWorkCommand's.
import { Button } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { FORM_IDS, TEXT } from './hypercareForms';

export type Send = ReturnType<typeof useWorkCommand>;
/** How a press ended, told to the page: the words for a confirmed result, or a problem; `settled` hides the sender's own notice. */
export type Outcome = { done?: string; problem?: string; settled?: boolean };

/** Why this control may not be pressed: the descriptor's reason, a lock on this or any hypercare write, then the form's own. */
export const pressReason = (send: Send, command: CommandDescriptor, held: string | null) =>
  command.disabledReason ?? send.lockedReason(command.id) ?? (FORM_IDS.some((id) => send.lockedReason(id) !== null) ? TEXT.locked : null) ?? held;

export function HypercarePress({ send, command, label, held, onPress, kind = 'primary' }: { send: Send; command: CommandDescriptor; label: string; held: string | null; onPress: () => void; kind?: 'primary' | 'secondary' }) {
  const reason = pressReason(send, command, held);
  return (
    <Button kind={kind} disabled={send.busy || reason !== null} busy={send.pending === command.id} busyLabel="Working…" reason={reason} onClick={onPress}>
      {label}
    </Button>
  );
}
