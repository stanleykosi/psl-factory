'use client';

// 14 Dec 2026 (FL3 Management accounts boards): pieces the accounts stations share: Chidi's title, the "PSL to confirm" block (a rule PSL has
// not set, named and never guessed) and the one press of a station's own command.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, FileUpload, formatDayTime } from '@/components';
import { FieldRow, RowText } from '@/features/stations/rows';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';
import type { PrimaryAction } from '@/features/work-item/live/StationLayout';

import type { FileRec } from './model';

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

/** The board's attached Excel file: its name, what it holds, "kept unchanged" and Replace; or the place to attach it. A press attaches or
 *  replaces at once (the file is kept as it came, and the earlier one stays in the history). Only a person who records here can. */
export function AttachedFile({ label, why, rec, holds, command, send }: { label: string; why: ReactNode; rec: FileRec; holds: (d: NonNullable<FileRec>['data']) => string; command: CommandDescriptor | undefined; send: Send }) {
  const [replacing, setReplacing] = useState(false);
  const reason = command === undefined ? 'Not available on this page.' : command.disabledReason ?? send.lockedReason(command.id);
  const attach = (file: File) => {
    if (command !== undefined) void send.run(command, { file }).then(() => setReplacing(false));
  };
  return (
    <FieldRow label={label} why={why}>
      {rec && !replacing ? (
        <span className="ac-pair">
          <RowText label={label}>
            <span className="ac-file">
              {rec.data.name} · Excel · {holds(rec.data)} · kept unchanged · attached by {rec.by}, {formatDayTime(rec.at)}
            </span>
          </RowText>
          {!reason && (
            <Button kind="text" onClick={() => setReplacing(true)}>
              Replace
            </Button>
          )}
        </span>
      ) : (
        <FileUpload label={label} hideLabel accept={['.xlsx']} maxBytes={5 * 1024 * 1024} state={{ status: 'empty' }} pending={send.busy} disabledReason={reason ?? undefined} onFile={attach} onRemove={() => setReplacing(false)} />
      )}
    </FieldRow>
  );
}
