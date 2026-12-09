'use client';

// 3 Dec 2026: the planning page's one write: the PM records a department owner's decision, as it was reported (the owners have no
// sign-in). Who may record, and why a step is held, are the staff-records read's answers.
import { useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import { Button, Select, TextField } from '@/components';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { StaffRecordsSteps } from '@/features/staff-records/StaffRecordsSteps';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import type { PlanningReadback } from './planningModel';

export function PlanningActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<PlanningReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const plan = 'error' in readback.planning ? null : readback.planning;
  const baseline = plan?.baseline ?? null;
  const [method, setMethod] = useState('');
  const [sowAt, setSowAt] = useState('');
  const [prdAt, setPrdAt] = useState('');
  const [signer, setSigner] = useState<string | null>(null);
  const confirmation = plan?.plan_confirmation ?? null;
  const how = method || (baseline?.methods.length === 1 ? baseline.methods[0] : '');
  const agree = async () => {
    if (!plan || !baseline || !how || !sowAt.trim() || !prdAt.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      await call(liveApi.POST('/api/v1/projects/{case_id}/planning', {
        params: { path: { case_id: ctx.caseId }, ...csrfHeader },
        body: { action: 'agree_baseline', revision: plan.revision, method: how, sow_locator: sowAt.trim(), prd_locator: prdAt.trim(), signer_name: (signer ?? baseline.signer ?? '').trim() || undefined },
      }));
      await reload();
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Check the baseline details.'); }
    finally { setBusy(false); }
  };
  const confirmPlan = async () => {
    if (!plan?.packet_id || busy) return;
    setBusy(true);
    setError('');
    try {
      await call(liveApi.POST('/api/v1/projects/{case_id}/planning', {
        params: { path: { case_id: ctx.caseId }, ...csrfHeader },
        body: { action: 'confirm_plan', packet_id: plan.packet_id, revision: plan.revision },
      }));
      await reload();
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Check the plan and try again.'); }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!plan?.packet_id || !file || busy) return;
    setBusy(true);
    setError('');
    try {
      await call(liveApi.POST('/api/v1/projects/{case_id}/planning', {
        params: { path: { case_id: ctx.caseId }, ...csrfHeader },
        body: { action: 'attach_agreed_plan', packet_id: plan.packet_id, revision: plan.revision, upload_id: file.upload_id },
      }));
      setFile(null);
      await reload();
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Check the current plan.'); }
    finally { setBusy(false); }
  };
  return <>
    {confirmation?.can_confirm && <section className="wr-block">
      <p>Tola drafted this plan from the approved Costing proposal. Costing’s department approvals stand; confirm it, or correct the plan and Tola drafts it again.</p>
      <Button disabled={busy} onClick={() => void confirmPlan()}>Confirm Tola’s plan</Button>
      {error && <p role="alert">{error}</p>}
    </section>}
    {baseline && baseline.state !== 'adopted' && <section className="wr-block">
      {baseline.state === 'held' && <p role="status">{baseline.held}</p>}
      {baseline.can_agree && <>
        <p>Tola proposes the signed statement of work as the project baseline. Costing’s approvals stand; say where each document was signed.</p>
        {baseline.methods.length > 1 && <Select label="How the client signed" placeholder="Choose how" options={baseline.methods.map((m) => ({ value: m, label: m }))} value={how || undefined} onChange={setMethod} />}
        <TextField label="Who signed for the client" hint="Tola took the name from your Costing response" value={signer ?? baseline.signer ?? ''} onChange={(e) => setSigner(e.target.value)} />
        <TextField label="Where the SOW was signed" hint="For example: SOW, page 9" value={sowAt} onChange={(e) => setSowAt(e.target.value)} />
        <TextField label="Where the PRD was signed" hint="For example: PRD, page 14" value={prdAt} onChange={(e) => setPrdAt(e.target.value)} />
        <Button disabled={!how || !sowAt.trim() || !prdAt.trim() || busy} onClick={() => void agree()}>Agree the baseline</Button>
      </>}
    </section>}
    {plan?.agreed_plan_id && <p>Agreed project plan recorded · reference {plan.agreed_plan_id}</p>}
    {plan?.can_attach_plan && <section className="wr-block">
      <EvidencePicker caseId={ctx.caseId} value={file} onChange={setFile} label="Agreed project plan" accept={['.xlsx','.pdf','.docx']} />
      <Button kind="secondary" disabled={!file || busy} onClick={() => void save()}>Confirm this is the agreed plan</Button>
      {error && <p role="alert">{error}</p>}
    </section>}
    <StaffRecordsSteps staff={readback.staff} commands={commands} send={send} />
  </>;
}
