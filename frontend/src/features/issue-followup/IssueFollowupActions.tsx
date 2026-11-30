'use client';

// F-111B: the issue page's own controls (the adapter's `Actions` slot): post an owner update, record the owner's reply, set an owner
// and message the owner. Which one is drawn is the follow-up read's flags (controls() in issueFollowupCommands.ts); the page has no
// rule about who may act, and a control the read does not offer is absent. Sending, the press lock and the error words are
// useWorkCommand's. What a press did is told from the re-read (confirmation()), as a toast, never from the 200/201 and never as a
// lasting success box. A message send whose answer was lost locks the message controls until a re-read shows something new.
import { useState } from 'react';

import { Callout, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useScopedWriteLock } from '@/features/workspace/useWriteLock';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { OwnerFormView, UpdateFormView } from './IssueForms';
import { assignCommand, confirmation, controls, IDS, UNCERTAIN_IDS, type Done } from './issueFollowupCommands';
import { MessagePanel } from './MessagePanel';
import { messageStateKey } from './messageSteps';
import type { Readback } from './model';
import type { Panel } from './Press';
import { useRegister } from './useRegister';

export function IssueFollowupActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const store = useScopedWriteLock(String(ctx.workId));
  // what the last press was and the readback it started from: the toast is told when a newer readback has landed
  const [armed, setArmed] = useState<{ done: Done; base: Readback } | null>(null);
  const [ownerOpen, setOwnerOpen] = useState(false);

  const show = controls(readback);
  const f = readback.followup;
  const messages = 'error' in readback.messages ? null : readback.messages;
  const messageKey = messages ? `issue-message:${messageStateKey(messages)}` : null;
  const uncertain = messageKey !== null && store.locked.has(messageKey);

  // The register is read when a form that needs it is on the page; Set an owner reads it only once it is opened.
  const register = useRegister(ctx.caseId, show.update || show.reply || (show.assign && ownerOpen), readback);
  const proofs = { proofs: register.data?.proofs ?? [], loading: register.loading && register.data === null, failed: register.failed };
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const assign = show.assign ? assignCommand(readback, ctx, register.fresh ? register.data : null) : null;

  const panel: Panel = {
    busy: send.busy,
    pending: send.pending,
    lockedReason: send.lockedReason,
    run: async (done, command, inputs) => {
      setArmed({ done, base: readback });
      const outcome = await send.run(command, inputs);
      if (outcome !== 'sent') setArmed(null);
      // a send whose answer was lost: lock the message controls on the state the press started from
      if (outcome === 'unknown' && UNCERTAIN_IDS.has(command.id) && messageKey) store.lock(messageKey);
      return outcome;
    },
  };

  useToastWhen(armed && armed.base !== readback ? confirmation(armed.done, readback) : null);

  const respond = cmd(IDS.respond);
  const reply = cmd(IDS.reply);
  const failure = send.notice?.kind === 'error' ? send.notice : null;
  if (!show.update && !show.reply && !show.assign && !show.message) return null;

  return (
    <div className="wr-actions">
      {show.update && respond && <UpdateFormView mode="update" team={f.team.mode === 'team'} nextAction={f.next_action} panel={panel} command={respond} proofs={proofs} />}
      {show.reply && reply && <UpdateFormView mode="reply" team nextAction={f.next_action} panel={panel} command={reply} proofs={proofs} />}
      {show.assign && assign && <OwnerFormView panel={panel} command={assign} owners={register.data?.owners ?? []} proofs={proofs} open={ownerOpen} onOpen={() => setOwnerOpen(true)} assignment={f.assignment} />}
      {show.message && messages && <MessagePanel messages={messages} commands={commands} panel={panel} uncertain={uncertain} />}
      {failure && (
        <Callout kind="problem">
          {failure.text}
          {failure.detail && <> {failure.detail}</>}
        </Callout>
      )}
    </div>
  );
}
