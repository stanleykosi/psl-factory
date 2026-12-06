'use client';

// 5 Dec 2026: the commercial approval in its turn (PM, then PMO Lead, then Finance, then CEO) and the PMO Lead's SOW review, drawn under the
// approvals. Only a row the read says the person may decide gets buttons; the others are words. Results come from the re-read.
import { useState } from 'react';

import { Button, TextArea } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { IDS, myTurn, NOTE_LIMIT, noteHeld, VERDICT_WORDS, type Decisions, type Verdict } from './commercialDecisions';
import { stationFormId } from './stationPage';

const VERDICTS: Verdict[] = ['approve', 'return', 'reject'];

export function CommercialDecisionsActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<Decisions>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const decide = commands.find((c) => c.id === IDS.decide);
  const review = commands.find((c) => c.id === IDS.review);
  const turn = myTurn(d);
  if (!decide && !review) return null;
  const press = async (command: NonNullable<typeof decide>, verdict: Verdict) => {
    if (noteHeld(note) !== null) return;
    if ((await send.run(command, { verdict, note: note.trim() })) === 'sent') setNote('');
  };
  const buttons = (command: NonNullable<typeof decide>, what: string) => (
    <div className="wr-buttons">
      {VERDICTS.filter((v) => d.verdicts.includes(v)).map((verdict) => {
        const reason = command.disabledReason ?? send.lockedReason(command.id) ?? noteHeld(note);
        return (
          <Button
            key={verdict}
            kind={verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary'}
            disabled={send.busy || reason !== null}
            busy={send.pending === command.id}
            busyLabel="Working…"
            reason={reason}
            aria-label={`${VERDICT_WORDS[verdict]}: ${what}`}
            onClick={() => void press(command, verdict)}
          >
            {VERDICT_WORDS[verdict]}
          </Button>
        );
      })}
    </div>
  );
  return (
    <section id={stationFormId('approvals')} className="wr-block" aria-label="Your decision">
      <h3 className="wr-head">{decide && turn ? `Your approval as ${turn.role}` : 'Review the SOW'}</h3>
      <TextArea label="Note" limit={NOTE_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
      {decide && turn && buttons(decide, `${turn.role} approval`)}
      {review && !decide && buttons(review, 'SOW review')}
    </section>
  );
}
