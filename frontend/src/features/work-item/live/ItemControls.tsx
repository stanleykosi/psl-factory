'use client';

// F-87: the controls row under the header: one button per control the API lists for this person (check what happened, release
// an invoice) and, 6 Dec 2026, a small "More" menu for the engine's own controls (resume, cancel, pause and continue background
// work), only the ones that fit what the work is doing now. A control the API does not list is not drawn; the server answers 403 or 409.
// Sending, locking and the words for every outcome are useWorkCommand's.
import { useEffect, useMemo, useRef, useState } from 'react';

import type { ApiError } from '@/api/errors';
import type { LiveWorkItem } from '@/api/types';
import { Button, Callout, Dialog, IconButton, MenuButton, useToastWhen, type MenuItem } from '@/components';
import { workItemCommands } from '@/features/workspace/workItemCommands';
import { money, toMinor } from '@/features/finance/invoice-document/model';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { heldMark, readMark, useReleaseMark, writeMark } from './releaseMark';

const RELEASE = 'invoice.release';
const RELEASE_REQUESTED = 'Issue requested. Check the PSL register for confirmation.';
const RELEASE_WAITING = 'Issue requested. Waiting for the invoice number.';
const RELEASE_CHECK = 'Check the page before trying again.';
const ENGINE = new Set(['work.resume', 'work.cancel', 'work.background.pause', 'work.background.continue']);
// the background job's own states (the API's `progress.status`): running while it is queued, running or waiting, paused when it is paused
const RUNNING = new Set(['queued', 'running', 'waiting']);

/** The engine controls that make sense now: no Pause once it is paused, no Resume or Continue while it runs; any other state shows them all. Cancel always. */
function fits(id: string, status: string | null): boolean {
  if (id === 'work.background.pause') return status !== 'paused';
  if (id === 'work.background.continue' || id === 'work.resume') return status === null || !RUNNING.has(status);
  return true;
}

/** `iconMore`: the engine's controls sit behind a three-dot icon button ("More actions") for a page that draws them in its header (7 Dec 2026, Live receipt). */
export function ItemControls({ item, reload, onAccessLost, iconMore = false, extra = [] }: { item: LiveWorkItem; reload: () => Promise<LiveWorkItem | null>; onAccessLost: (error: ApiError) => void; iconMore?: boolean; /** 14 Dec 2026: a line's own entries at the top of the More menu (the invoice line's "Correct this invoice"). */ extra?: MenuItem[] }) {
  const commands = useMemo(() => workItemCommands(item), [item]);
  const send = useWorkCommand({ item, reload, onAccessLost });
  const [confirming, setConfirming] = useState(false);
  const [confirmingRelease, setConfirmingRelease] = useState<number | null>(null);
  const [lastId, setLastId] = useState<string | null>(null);
  const releasing = useRef(false);
  // the release the page sent, kept across a reload (releaseMark.ts); it holds the button while the server still offers the action
  const observed = useReleaseMark(item.id);
  const held = heldMark(item);
  useEffect(() => {
    // Absence of an action can reflect the reader's permissions. Only a newer revision reconciles a prior hold.
    if (observed && observed.revision >= 0 && item.revision !== null && item.revision > observed.revision) {
      writeMark(item.id, null, observed);
    }
  }, [observed, item.id, item.revision]);
  // D-151: what a press did is a toast; only a problem stays on the page as a Callout. A release says "requested", never "released".
  const releaseDone = send.notice?.kind === 'success' && lastId === RELEASE;
  useToastWhen(send.notice?.kind === 'success' ? (releaseDone ? RELEASE_REQUESTED : send.notice.text) : null);
  // with nothing listed any more (a release that went through), only a problem the last press had is drawn
  if (commands.length === 0 && extra.length === 0 && send.notice?.kind !== 'error') return null;
  const cancel = commands.find((c) => c.id === 'work.cancel');
  const status = item.progress?.status ?? null;
  const shown = commands.filter((c) => !ENGINE.has(c.id));
  const more: MenuItem[] = [
    ...extra,
    ...commands
    .filter((c) => ENGINE.has(c.id) && fits(c.id, status))
    .map((command) => ({
      key: command.id,
      label: command.label,
      danger: command.id === 'work.cancel',
      disabledReason: command.disabledReason ?? send.lockedReason(command.id) ?? (send.busy ? 'Working…' : undefined),
      onSelect: () => (command.id === 'work.cancel' ? setConfirming(true) : void send.run(command)),
    })),
  ];
  const release = commands.find((c) => c.id === RELEASE);

  // Nothing is sent from here until the person confirms; the mark is written first and cleared only by an answer that says it did not happen.
  const confirmRelease = async () => {
    if (!release || release.disabledReason || item.revision === null || confirmingRelease !== item.revision || send.busy || releasing.current || heldMark(item)) return;
    releasing.current = true;
    setLastId(RELEASE);
    const mark = { revision: item.revision, kind: 'uncertain', token: crypto.randomUUID() } as const;
    writeMark(item.id, mark, null);
    if (readMark(item.id)?.token !== mark.token) {
      releasing.current = false;
      return;
    }
    try {
      const outcome = await send.run(release);
      if (outcome === 'sent' || outcome === 'pending_verification') writeMark(item.id, { ...mark, kind: 'requested' }, mark);
      else if (outcome !== 'unknown') writeMark(item.id, null, mark);
    } finally {
      releasing.current = false;
      setConfirmingRelease(null);
    }
  };

  return (
    <>
      {(shown.length > 0 || more.length > 0) && (
        <div className="work-controls" role="group" aria-label="Controls">
          {shown.map((command) => {
            const lockedReason = send.lockedReason(command.id);
            const heldReason = command.id === RELEASE && held ? (held.kind === 'requested' ? RELEASE_WAITING : RELEASE_CHECK) : null;
            const reason = command.disabledReason ?? lockedReason ?? heldReason;
            return (
              <div key={command.id} className="work-control">
                <Button
                  kind="secondary"
                  size="sm"
                  disabled={send.busy || reason !== null}
                  busy={send.pending === command.id && lockedReason === null}
                  busyLabel="Working…"
                  reason={reason}
                  onClick={() => (command.id === RELEASE ? setConfirmingRelease(item.revision) : void send.run(command))}
                >
                  {command.label}
                </Button>
              </div>
            );
          })}
          {more.length > 0 && (
            <div className="work-control">
              {/* while an engine control is sent, the menu's button says so and nothing else can be sent */}
              {send.pending !== null && ENGINE.has(send.pending) ? (
                iconMore ? (
                  <IconButton icon="more" label="More actions" disabled />
                ) : (
                  <Button kind="secondary" size="sm" disabled busy busyLabel="Working…">
                    More
                  </Button>
                )
              ) : iconMore ? (
                <MenuButton label="More actions" menuLabel="More actions" icon="more" iconOnly align="end" items={more} />
              ) : (
                <MenuButton label="More" menuLabel="More controls" kind="secondary" size="sm" align="end" items={more} />
              )}
            </div>
          )}
        </div>
      )}
      {send.notice?.kind === 'error' && (
        <Callout kind="problem" className="work-next">
          {send.notice.text}
          {send.notice.detail && <> {send.notice.detail}</>}
        </Callout>
      )}
      {confirmingRelease !== null && release && confirmingRelease !== item.revision && (
        <Callout kind="warning">The invoice changed. Review the current details before issuing it.</Callout>
      )}
      {confirmingRelease !== null && release && confirmingRelease === item.revision && (
        <Dialog
          title="Issue this invoice?"
          actionLabel="Issue invoice"
          cancelLabel="Keep it"
          busy={send.pending === release.id}
          busyLabel="Working…"
          onCancel={() => setConfirmingRelease(null)}
          onAction={() => void confirmRelease()}
        >
          {item.invoice_release && (
            <>
              <p><strong>{item.invoice_release.reference}</strong> · {item.invoice_release.customer}</p>
              <p>Invoice total · {money(toMinor(item.invoice_release.amount), item.invoice_release.currency)}</p>
            </>
          )}
          <p>This adds the invoice to the PSL register. No email goes to the client. You can’t undo this here.</p>
        </Dialog>
      )}
      {confirming && cancel && (
        <Dialog
          title="Cancel this work?"
          actionLabel="Cancel this work"
          cancelLabel="Keep it"
          destructive
          busy={send.pending === cancel.id}
          busyLabel="Working…"
          onCancel={() => setConfirming(false)}
          onAction={() => {
            if (send.busy) return;
            void send.run(cancel).then(() => setConfirming(false));
          }}
        >
          <p>This stops the work. It can’t be started again from here.</p>
        </Dialog>
      )}
    </>
  );
}
