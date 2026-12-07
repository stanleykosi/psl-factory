'use client';

// 4 Dec 2026: the PM asks for a different monthly rate for one role on this project (reason and proof); the project's Head
// of PMO, or the CEO when the Head of PMO asked, approves or returns it; the person who asked may withdraw it. Only what the
// read offers is drawn. What a press did is a toast; only a problem stays on the page.
import { useState } from 'react';

import { Button, Callout, formatAmount, Select, TextArea, TextField, useToastWhen, type SelectOption } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { IDS, NOTE_LIMIT, noteHeld, requestHeld, unitWord, type RatesRead } from './projectRates';

export function ProjectRatesActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<RatesRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [role, setRole] = useState<string | undefined>(undefined);
  const [monthly, setMonthly] = useState('');
  const [reason, setReason] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [notes, setNotes] = useState<Record<number, string>>({});
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const byId = (id: string) => commands.find((c) => c.id === id);
  const request = byId(IDS.request);
  const decisions = [byId(IDS.approve), byId(IDS.ret), byId(IDS.withdraw)].filter((c): c is CommandDescriptor => !!c);
  if (!request && decisions.length === 0) return null;
  const problem = send.notice?.kind === 'error' ? send.notice : null;
  const chosen = d.roles.find((r) => r.key === role);
  const options: SelectOption[] = d.roles.filter((r) => !r.waiting).map((r) => ({ value: r.key, label: `${r.name} (now ${formatAmount(r.project_monthly)})` }));
  const held = requestHeld({ role, monthly, reason, uploadId: file?.upload_id ?? null, current: chosen?.project_monthly, unit: d.rate_unit });
  const daily = unitWord(d) === 'day';
  const waiting = d.roles.filter((r) => r.waiting && (r.waiting.can_decide || r.waiting.can_withdraw));
  const blocked = (c: CommandDescriptor, extra: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? extra;

  const sendRequest = async () => {
    if (!request || held !== null) return;
    const outcome = await send.run(request, { role_key: role, monthly_rate: monthly.replace(/,/g, '').trim(), reason: reason.trim(), upload_ids: [file!.upload_id] });
    if (outcome === 'sent') {
      setRole(undefined);
      setMonthly('');
      setReason('');
      setFile(null);
    }
  };
  const sendDecision = async (c: CommandDescriptor, rateId: number) => {
    const note = notes[rateId] ?? '';
    if (noteHeld(note) !== null) return;
    if ((await send.run(c, { rate_id: rateId, note: note.trim() })) === 'sent') setNotes((n) => ({ ...n, [rateId]: '' }));
  };

  return (
    <div className="wr-actions">
      {waiting.map((r) => {
        const w = r.waiting!;
        const note = notes[w.id] ?? '';
        const mine = decisions.filter((c) => (c.id === IDS.withdraw ? w.can_withdraw : w.can_decide));
        if (mine.length === 0) return null;
        return (
          <section key={r.key} className="wr-block" aria-label={`Different rate for ${r.name}`}>
            <h3 className="wr-head">{`${r.name}: ${formatAmount(w.monthly_rate)} a ${unitWord(d)} on this project`}</h3>
            <p className="wr-line">{`The card rate is ${formatAmount(r.card_monthly)}. Asked by ${w.asked_by}: ${w.reason}`}</p>
            {w.files.length > 0 && <p className="wr-line">{`Proof: ${w.files.map((f) => f.name).join(', ')}`}</p>}
            <TextArea label="Note" limit={NOTE_LIMIT} value={note} onChange={(e) => setNotes((n) => ({ ...n, [w.id]: e.target.value }))} />
            <div className="wr-buttons">
              {mine.map((c) => (
                <Button
                  key={c.id}
                  kind={c.id === IDS.approve ? 'primary' : 'secondary'}
                  disabled={send.busy || blocked(c, noteHeld(note)) !== null}
                  busy={send.pending === c.id}
                  busyLabel="Working…"
                  reason={blocked(c, noteHeld(note))}
                  onClick={() => void sendDecision(c, w.id)}
                >
                  {c.label}
                </Button>
              ))}
            </div>
          </section>
        );
      })}
      {request && (
        <section className="wr-block" aria-label="Ask for a different rate">
          <h3 className="wr-head">Use a different rate on this project</h3>
          <p className="wr-line">Only this project changes; PSL’s rate card stays as it is. It applies once someone else approves it (the project’s Head of PMO, or the CEO if the Head of PMO asked), and the costing is then calculated again.</p>
          <Select label="Role" placeholder="Choose a role" options={options} value={role} onChange={setRole} />
          <TextField label={`${daily ? 'Daily' : 'Monthly'} rate on this project (₦)`} inputMode="decimal" value={monthly} onChange={(e) => setMonthly(e.target.value)} hint={chosen ? `Card rate ${formatAmount(chosen.card_monthly)}` : `For example ${daily ? '125000' : '2500000'}`} />
          <TextArea label="Reason" limit={NOTE_LIMIT} value={reason} onChange={(e) => setReason(e.target.value)} />
          <EvidencePicker caseId={ctx.caseId} value={file} onChange={setFile} label="Proof (for example the quote)" />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || blocked(request, held) !== null} busy={send.pending === request.id} busyLabel="Working…" reason={blocked(request, held)} onClick={() => void sendRequest()}>
              {request.label}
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
