'use client';

// 8 Dec 2026 (design engineer decision, PSL to confirm): Client signs, step 1, "Send the SOW to the client". Sending is optional factory
// configuration. Where the project has it set up the factory sends the SOW and this step only reads the delivery. Where it does not, the
// project's PM sends the SOW by whatever way they use and records who, how, where and when here, with an optional proof (a screenshot of
// the email). The record is tied to the exact SOW version the client receives; a new version needs its own. Writes the project's
// commercial-response route, action sow_sent. Who may record it, and why not, is the read's own answer.
import { useState } from 'react';

import { Button, DateField, Select, TextField } from '@/components';
import { commercialCommands, sentWords, type CommercialDesk, type SowSent } from '@/features/response/commercialModel';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

export const HOW: { value: string; label: string }[] = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'other', label: 'Other' },
];

/** Today as the person's own calendar day (YYYY-MM-DD). */
export function todayIso(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** The compact read-only line once the send is on record, with the proof link when there is one. */
export function SentLine({ sent, caseId }: { sent: SowSent; caseId: string }) {
  return (
    <p className="wr-hint sl-sent">
      <span>{sentWords(sent)}</span>
      {sent.where ? <span>{` · ${sent.where}`}</span> : null}
      {sent.proof ? (
        <>
          {' · '}
          <a href={`/api/v1/projects/${caseId}/commercial-response/sent/${sent.record_id}/proof`}>{sent.proof.name}</a>
        </>
      ) : null}
    </p>
  );
}

type Props = { desk: CommercialDesk; caseId: string; send: ReturnType<typeof useWorkCommand>; onRecorded: () => void };

/** The form the PM fills when the factory does not send the SOW. */
export function SowSentForm({ desk, caseId, send, onRecorded }: Props) {
  const [to, setTo] = useState('');
  const [how, setHow] = useState(desk.sow_send.prefill.how ?? '');
  const [where, setWhere] = useState(desk.sow_send.prefill.where ?? '');
  const [day, setDay] = useState(todayIso());
  const [proof, setProof] = useState<UploadedFile | null>(null);
  const command = commercialCommands(desk, { caseId }).find((c) => c.id === 'commercial-response.sow_sent');
  const held =
    !desk.sow_send.can_record ? (desk.sow_send.record_reason ?? 'Recording the send is not open to you.')
    : !to.trim() ? 'Who it was sent to is needed.'
    : !how ? 'Choose how it was sent.'
    : !day ? 'The date sent is needed.'
    : day > todayIso() ? 'The date sent cannot be in the future.'
    : !command ? 'Not available yet.'
    : (command.disabledReason ?? send.lockedReason(command.id));
  const press = async () => {
    if (!command || held) return;
    const result = await send.run(command, {
      sent_to: to.trim(),
      how,
      ...(where.trim() ? { where: where.trim() } : {}),
      sent_on: day,
      proof_id: proof?.upload_id ?? null,
    });
    if (result === 'sent') onRecorded();
  };
  return (
    <div className="sl-send">
      <div className="sl-signer sl-signer--send">
        <TextField label="Sent to" hint="The client’s name" value={to} maxLength={160} onChange={(e) => setTo(e.target.value)} />
        <Select label="How" placeholder="Choose how" options={HOW} value={how || undefined} onChange={setHow} />
        <DateField label="Date sent" value={day} onChange={setDay} unavailable={(iso) => (iso > todayIso() ? 'The SOW cannot have been sent in the future.' : undefined)} />
      </div>
      <div className="sl-signer__file">
        <TextField label="Where" optional hint="Address, number or portal" value={where} maxLength={300} onChange={(e) => setWhere(e.target.value)} />
      </div>
      <div className="sl-signer__file">
        <EvidencePicker caseId={caseId} value={proof} onChange={setProof} label="Proof (optional, for example a screenshot of the email)" accept={['.pdf', '.png', '.jpg', '.jpeg']} />
      </div>
      <div className="sl-send__action">
        <Button kind="primary" disabled={held !== null || send.busy} busy={send.pending === command?.id} busyLabel="Saving…" onClick={() => void press()}>
          Record that it was sent
        </Button>
        {held && <p className="wr-hint sl-send__reason">{held}</p>}
      </div>
    </div>
  );
}
