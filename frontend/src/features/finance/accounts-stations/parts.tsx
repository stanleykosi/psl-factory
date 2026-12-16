'use client';

// 14 Dec 2026 (FL3 Management accounts boards): pieces the accounts stations share: Chidi's title, the "PSL to confirm" block (a rule PSL has
// not set, named and never guessed) and the one press of a station's own command.
import type { ReactNode } from 'react';

import { AgentAvatar } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';
import type { PrimaryAction } from '@/features/work-item/live/StationLayout';

export const chidi = (title: ReactNode, working = false) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} working={working} />
    {title}
  </span>
);
export const NOT_POSTED = 'Not posted to QuickBooks';
export type Send = ReturnType<typeof useWorkCommand>;

/** The board's PSL TO CONFIRM block: each rule named, with "Not set" and no value of ours. */
export function Held({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="ac-held" aria-label="PSL to confirm">
      <p className="sl-label">PSL to confirm · {items.length}</p>
      {items.map((x) => (
        <p key={x}>
          <strong>{x}.</strong> Not set
        </p>
      ))}
    </div>
  );
}

/** The station's one button: pressed only by a person; the reason it is off is the command's own or the page's. */
export function action(send: Send, command: CommandDescriptor | undefined, label: string, press: () => void, held: string | null = null): PrimaryAction {
  const reason = command === undefined ? 'Not available on this page.' : command.disabledReason ?? send.lockedReason(command.id) ?? held;
  return { label, kind: 'primary', reason, busy: command !== undefined && send.pending === command.id, busyLabel: 'Working…', disabled: send.busy, onClick: press };
}
