'use client';

// F-104B: re-check a verified source, or restart cancelled work. One reason (1 to 2000 characters); the button is the confirmation.
// The buttons stay off, with their reason beside them, until the reason is written or while a write runs or is locked.
import { useState } from 'react';

import { Button, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { REASON_LONG_LIMIT, TEXT } from './labels';

export function ReasonFormView({ command, title, note, idle, busy, lock, onSend }: { command: CommandDescriptor; title: string; note: string; idle: boolean; busy: boolean; lock: string | null; onSend: (reason: string) => void }) {
  const [reason, setReason] = useState('');
  const held = command.disabledReason ?? lock ?? (reason.trim() === '' ? TEXT.needReason : reason.length > REASON_LONG_LIMIT ? `Use ${REASON_LONG_LIMIT} characters or fewer.` : null);
  return (
    <form
      className="wr-block"
      aria-label={title}
      onSubmit={(ev) => {
        ev.preventDefault();
        if (held === null && idle) onSend(reason);
      }}
    >
      <h3 className="wr-head">{title}</h3>
      <p className="wr-line">{note}</p>
      <TextArea label="Reason" limit={REASON_LONG_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Button type="submit" kind="secondary" disabled={!idle || held !== null} busy={busy} busyLabel="Working…" reason={held}>
          {command.label}
        </Button>
      </div>
    </form>
  );
}
