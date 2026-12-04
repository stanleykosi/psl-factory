'use client';

// 4 Dec 2026: the PM records the discount agreed with the client (a percentage or an amount, the reason and the client's
// request as proof), and the CEO approves a below-floor discount as its own step. Only what the read offers is drawn; the
// figures, the health label and the hold are the server's. What a press did is a toast; only a problem stays on the page.
import { useState } from 'react';

import { Button, Callout, Segmented, TextArea, TextField, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { IDS, noteHeld, overCostText, REASON_LIMIT, recordHeld, type DiscountRead, type Kind } from './proposalDiscount';

const KINDS: { value: Kind; label: string }[] = [
  { value: 'percent', label: 'Percentage' },
  { value: 'amount', label: 'Amount (₦)' },
];

export function ProposalDiscountActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<DiscountRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [kind, setKind] = useState<Kind | undefined>(undefined);
  const [value, setValue] = useState('');
  const [reason, setReason] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [note, setNote] = useState('');
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const record = commands.find((c) => c.id === IDS.record);
  const approve = commands.find((c) => c.id === IDS.approve);
  if (!record && !approve) return null;
  const problem = send.notice?.kind === 'error' ? send.notice : null;
  const held = recordHeld({ kind, value, reason, uploadId: file?.upload_id ?? null });
  const after = d.discount?.figures ?? null;

  const sendRecord = async () => {
    if (!record || held !== null) return;
    const outcome = await send.run(record, { kind, value: value.replace(/,/g, '').trim(), reason: reason.trim(), upload_ids: [file!.upload_id] });
    if (outcome === 'sent') {
      setValue('');
      setReason('');
      setFile(null);
    }
  };
  const sendApproval = async () => {
    if (!approve || noteHeld(note) !== null) return;
    if ((await send.run(approve, { note: note.trim() })) === 'sent') setNote('');
  };

  return (
    <div className="wr-actions">
      {approve && (
        <section className="wr-block" aria-label="CEO approval of the below-floor discount">
          <h3 className="wr-head">CEO approval of the below-floor discount</h3>
          <Callout kind="warning">
            {`Below floor: after this discount the price is ${after ? overCostText(after) : 'not shown to you'}. The proposal cannot go to the client until you approve this discount. This is separate from your commercial approval.`}
          </Callout>
          <TextArea label="Note" limit={REASON_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="wr-buttons">
            <Button
              kind="primary"
              disabled={send.busy || (approve.disabledReason ?? send.lockedReason(approve.id) ?? noteHeld(note)) !== null}
              busy={send.pending === approve.id}
              busyLabel="Working…"
              reason={approve.disabledReason ?? send.lockedReason(approve.id) ?? noteHeld(note)}
              onClick={() => void sendApproval()}
            >
              {approve.label}
            </Button>
          </div>
        </section>
      )}
      {record && (
        <section className="wr-block" aria-label="Discount agreed with client">
          <h3 className="wr-head">{d.discount ? 'Change the discount agreed with the client' : 'Discount agreed with client'}</h3>
          <Segmented label="Discount as" options={KINDS} value={kind} onChange={setKind} />
          <TextField
            label={kind === 'amount' ? 'Amount off (₦)' : 'Percentage off'}
            inputMode="decimal"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            hint={kind === 'amount' ? 'For example 623700.00' : 'For example 10'}
          />
          <TextArea label="Reason" limit={REASON_LIMIT} value={reason} onChange={(e) => setReason(e.target.value)} />
          <EvidencePicker caseId={ctx.caseId} value={file} onChange={setFile} label="Client’s request (proof)" />
          <div className="wr-buttons">
            <Button
              kind="primary"
              disabled={send.busy || (record.disabledReason ?? send.lockedReason(record.id) ?? held) !== null}
              busy={send.pending === record.id}
              busyLabel="Working…"
              reason={record.disabledReason ?? send.lockedReason(record.id) ?? held}
              onClick={() => void sendRecord()}
            >
              {record.label}
            </Button>
          </div>
        </section>
      )}
      {problem && (
        <Callout kind="problem">
          {problem.text}
          {problem.detail && <> {problem.detail}</>}
        </Callout>
      )}
    </div>
  );
}
