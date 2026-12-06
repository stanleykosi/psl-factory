'use client';

// 5 Dec 2026: the PM's records on the Costing line in PSL's way of working: the scope, the team leads' estimates and
// milestones, the billing split on the proposal and the SOW overview. Tola drafts the scope, the milestones and the
// overview; nothing she drafts is saved until the PM saves it. Only what the read offers is drawn; the rules are the
// server's. What a press did is a toast; only a problem stays on the page.
import { Fragment, useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, Callout, Segmented, Select, TextArea, TextField, useToast, useToastWhen } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import {
  estimatesBody,
  estimatesForm,
  estimatesHeld,
  IDS,
  overviewBody,
  overviewForm,
  overviewHeld,
  scopeBody,
  scopeForm,
  scopeHeld,
  splitBody,
  splitHeld,
  stagesTotal,
  withMilestones,
  type DraftKind,
  type DraftResult,
  type EstimatesForm,
  type MilestoneRow,
  type RoleRow,
  type SowRead,
  type Stage,
  type Titled,
} from './sow';
import { stationFormId } from './stationPage';

function TitledList({ title, one, rows, onChange }: { title: string; one: string; rows: Titled[]; onChange: (rows: Titled[]) => void }) {
  const set = (n: number, change: Partial<Titled>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <fieldset className="wr-block">
      <legend className="wr-head">{title}</legend>
      {rows.map((row, n) => (
        <div key={n} className="wr-block">
          <TextField label={`${n + 1}. Title`} value={row.title} maxLength={120} onChange={(e) => set(n, { title: e.target.value })} />
          <TextArea label={`${n + 1}. Description`} limit={400} value={row.description} onChange={(e) => set(n, { description: e.target.value })} />
          <div className="wr-buttons">
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>{`Remove ${one} ${n + 1}`}</Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { title: '', description: '' }])}>{`Add ${one}`}</Button>
      </div>
    </fieldset>
  );
}

function Milestones({ rows, onChange }: { rows: MilestoneRow[]; onChange: (rows: MilestoneRow[]) => void }) {
  const set = (n: number, change: Partial<MilestoneRow>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <fieldset className="wr-block">
      <legend className="wr-head">Milestones by week</legend>
      {rows.map((m, n) => (
        <div key={n} className="wr-block">
          <TextField label={`Milestone ${n + 1}`} value={m.name} maxLength={160} onChange={(e) => set(n, { name: e.target.value })} />
          <TextField label="Start week" inputMode="numeric" value={m.start_week} onChange={(e) => set(n, { start_week: e.target.value })} />
          <TextField label="End week" inputMode="numeric" value={m.end_week} onChange={(e) => set(n, { end_week: e.target.value })} />
          <div className="wr-buttons">
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>{`Remove milestone ${n + 1}`}</Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { name: '', start_week: '', end_week: '' }])}>
          Add milestone
        </Button>
      </div>
    </fieldset>
  );
}

const NEW_ROLE: RoleRow = { role_key: '', days: '', proof: 'upload', upload_id: null, team_input: '', source_party: '', kept_evidence_id: null };

export function SowActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<SowRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const toast = useToast();
  const [scope, setScope] = useState(() => scopeForm(d.scope));
  const [estimates, setEstimates] = useState<EstimatesForm>(() => estimatesForm(d.estimates, d.running_cost_labels.map((r) => r.key)));
  const [files, setFiles] = useState<Record<number, UploadedFile | null>>({});
  const [stages, setStages] = useState<Stage[]>(() => d.split?.billing_stages ?? []);
  const [overview, setOverview] = useState(() => overviewForm(d.overview));
  const [drafting, setDrafting] = useState<DraftKind | null>(null);
  const [draftProblem, setDraftProblem] = useState<string | null>(null);
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const find = (id: string) => commands.find((c) => c.id === id);
  const pdf = d.pdf_url && d.pdf_url.startsWith('/api/v1/') ? d.pdf_url : null;
  const pdfLink = pdf && (
    <a className="psl-link" href={pdf} download>
      Download the SOW (PDF)
    </a>
  );
  if (commands.length === 0) return pdfLink ? <div className="wr-actions">{pdfLink}</div> : null;
  const problem = send.notice?.kind === 'error' ? send.notice : null;

  const askTola = async (kind: DraftKind) => {
    setDrafting(kind);
    setDraftProblem(null);
    try {
      const result: DraftResult = await call(
        liveApi.POST('/api/v1/work/{work_id}/sow/draft', {
          params: { path: { work_id: ctx.workId }, header: csrfHeader.header },
          body: { expected_revision: d.expected_revision, case_revision: d.case_revision, kind },
        }),
      );
      const draft = result.draft;
      if ('modules' in draft) setScope(scopeForm({ ...draft, drafted_by_agent: true }));
      else if ('milestones' in draft) setEstimates((f) => withMilestones(f, draft.milestones));
      else if ('overview' in draft) setOverview(overviewForm({ ...draft, drafted_by_agent: true }));
      toast.show('Tola drafted it. Check every part before you save.');
    } catch (error) {
      setDraftProblem((error instanceof ApiError ? error : networkError()).message || 'Tola could not draft this just now.');
    } finally {
      setDrafting(null);
    }
  };

  const saveButton = (command: CommandDescriptor | undefined, held: string | null, body: () => Record<string, unknown>) =>
    command && (
      <div className="wr-buttons">
        <Button
          kind="primary"
          disabled={send.busy || (command.disabledReason ?? send.lockedReason(command.id) ?? held) !== null}
          busy={send.pending === command.id}
          busyLabel="Saving…"
          reason={command.disabledReason ?? send.lockedReason(command.id) ?? held}
          onClick={() => void send.run(command, body())}
        >
          {command.label}
        </Button>
      </div>
    );
  const tolaButton = (kind: DraftKind, label: string) => (
    <Button kind="secondary" busy={drafting === kind} busyLabel="Tola is drafting…" disabled={drafting !== null || send.busy} onClick={() => void askTola(kind)}>
      {label}
    </Button>
  );

  const roleOptions = d.roles.map((r) => ({ value: r.key, label: r.name }));
  const teamOptions = d.team_inputs.map((t) => ({ value: String(t.id), label: t.label }));
  const proofOptions = [{ value: 'upload' as const, label: 'Team lead’s file' }, ...(teamOptions.length > 0 ? [{ value: 'team' as const, label: 'Bid team input' }] : [])];
  const setRole = (n: number, change: Partial<RoleRow>) => setEstimates((f) => ({ ...f, roles: f.roles.map((r, i) => (i === n ? { ...r, ...change } : r)) }));
  const total = stagesTotal(stages);
  const setStage = (n: number, change: Partial<Stage>) => setStages((rows) => rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  const splitCommand = find(IDS.split);

  const bidBlock = find(IDS.bidPrice) && (
        <section className="wr-block" id={stationFormId('bid')} aria-label="Bid price">
          <h3 className="wr-head">Bid response</h3>
          <p className="wr-hint">The approvals are in. Prepare the bid’s price and scope from the approved proposal, then send the bid response on the RFP response line.</p>
          {saveButton(find(IDS.bidPrice), null, () => ({}))}
        </section>
      );
  const scopeBlock = (
      <section className="wr-block" id={stationFormId('scope')} aria-label="Scope">
        <h3 className="wr-head">Scope</h3>
        <div className="wr-buttons">{tolaButton('scope', 'Ask Tola to propose the scope')}</div>
        <TitledList title="Design deliverables" one="design deliverable" rows={scope.design_deliverables} onChange={(rows) => setScope({ ...scope, design_deliverables: rows })} />
        <TitledList title="Development deliverables" one="development deliverable" rows={scope.development_deliverables} onChange={(rows) => setScope({ ...scope, development_deliverables: rows })} />
        <TitledList title="Core functional modules" one="module" rows={scope.modules} onChange={(rows) => setScope({ ...scope, modules: rows })} />
        <TextArea label="Out of scope: assumptions and exclusions (one per line)" limit={2400} value={scope.out_of_scope} onChange={(e) => setScope({ ...scope, out_of_scope: e.target.value })} />
        {saveButton(find(IDS.scope), scopeHeld(scope), () => scopeBody(scope))}
      </section>
  );
  const estimatesBlock = find(IDS.estimates) && (
        <section className="wr-block" id={stationFormId('estimates')} aria-label="Estimates">
          <h3 className="wr-head">Estimates and milestones</h3>
          {d.roles_problem && <Callout kind="warning">{d.roles_problem}</Callout>}
          {estimates.roles.map((r, n) => (
            <div key={n} className="wr-block">
              <Select label={`Role ${n + 1}`} options={roleOptions} value={r.role_key || undefined} placeholder="Choose a role" onChange={(v) => setRole(n, { role_key: v })} />
              <TextField label="Days" inputMode="decimal" value={r.days} hint="From the team lead’s estimate" onChange={(e) => setRole(n, { days: e.target.value })} />
              {r.proof === 'kept' ? (
                <p className="wr-hint">{`Proof on record from ${r.source_party}`}</p>
              ) : (
                <>
                  <Segmented label="Proof" options={proofOptions} value={r.proof} onChange={(v) => setRole(n, { proof: v })} />
                  {r.proof === 'team' ? (
                    <Select label="Bid team input" options={teamOptions} value={r.team_input || undefined} placeholder="Choose the team input" onChange={(v) => setRole(n, { team_input: v })} />
                  ) : (
                    <>
                      <EvidencePicker
                        caseId={ctx.caseId}
                        value={files[n] ?? null}
                        label="Team lead’s estimate (proof)"
                        onChange={(file) => {
                          setFiles((all) => ({ ...all, [n]: file }));
                          setRole(n, { upload_id: file ? file.upload_id : null });
                        }}
                      />
                      <TextField label="Who gave the estimate" value={r.source_party} maxLength={160} onChange={(e) => setRole(n, { source_party: e.target.value })} />
                    </>
                  )}
                </>
              )}
              <div className="wr-buttons">
                <Button kind="text" onClick={() => setEstimates((f) => ({ ...f, roles: f.roles.filter((_, i) => i !== n) }))}>{`Remove role ${n + 1}`}</Button>
              </div>
            </div>
          ))}
          <div className="wr-buttons">
            <Button kind="secondary" onClick={() => setEstimates((f) => ({ ...f, roles: [...f.roles, NEW_ROLE] }))}>
              Add a role
            </Button>
          </div>
          {d.running_cost_labels.map((c) => (
            <TextField
              key={c.key}
              label={`${c.label} (₦)`}
              inputMode="decimal"
              value={estimates.running_costs[c.key] ?? '0'}
              onChange={(e) => setEstimates((f) => ({ ...f, running_costs: { ...f.running_costs, [c.key]: e.target.value } }))}
            />
          ))}
          {d.estimates && <div className="wr-buttons">{tolaButton('milestones', 'Ask Tola to plan the milestones')}</div>}
          <Milestones rows={estimates.milestones} onChange={(rows) => setEstimates((f) => ({ ...f, milestones: rows }))} />
          {saveButton(find(IDS.estimates), estimatesHeld(estimates), () => estimatesBody(estimates))}
        </section>
      );
  const splitBlock = d.proposal_id !== null && (
        <section className="wr-block" id={stationFormId('split')} aria-label="Billing split">
          <h3 className="wr-head">Billing split on the proposal</h3>
          {!splitCommand && d.split && <p className="wr-hint">Decisions have started, so the billing split is fixed. A revised proposal can carry a new one.</p>}
          {splitCommand && (
            <>
              {stages.map((s, n) => (
                <div key={n} className="wr-block">
                  <TextField label={`Stage ${n + 1}`} value={s.name} maxLength={160} hint="For example Upfront" onChange={(e) => setStage(n, { name: e.target.value })} />
                  <TextField label="Percentage" inputMode="decimal" value={s.percent} hint="For example 30" onChange={(e) => setStage(n, { percent: e.target.value })} />
                  <TextField label="When it is billed" value={s.trigger} maxLength={160} hint="For example Before User Acceptance Testing (UAT)" onChange={(e) => setStage(n, { trigger: e.target.value })} />
                  <div className="wr-buttons">
                    <Button kind="text" onClick={() => setStages((rows) => rows.filter((_, i) => i !== n))}>{`Remove stage ${n + 1}`}</Button>
                  </div>
                </div>
              ))}
              {total && <p className="wr-hint">{total.text}</p>}
              <div className="wr-buttons">
                <Button kind="secondary" onClick={() => setStages((rows) => [...rows, { name: '', percent: '', trigger: '' }])}>
                  Add billing stage
                </Button>
              </div>
              {saveButton(splitCommand, splitHeld(stages), () => splitBody(stages))}
            </>
          )}
        </section>
      );
  const overviewBlock = find(IDS.overview) && (
        <section className="wr-block" id={stationFormId('overview')} aria-label="SOW overview">
          <h3 className="wr-head">SOW overview</h3>
          <div className="wr-buttons">{tolaButton('overview', 'Ask Tola to draft the overview')}</div>
          <TextField label="One-line brief (cover)" value={overview.brief} maxLength={300} onChange={(e) => setOverview({ ...overview, brief: e.target.value })} />
          <TextArea label="Project overview" limit={3000} value={overview.overview} onChange={(e) => setOverview({ ...overview, overview: e.target.value })} />
          <TitledList title="Project objectives" one="objective" rows={overview.objectives} onChange={(rows) => setOverview({ ...overview, objectives: rows })} />
          {saveButton(find(IDS.overview), overviewHeld(overview), () => overviewBody(overview))}
        </section>
      );
  // 6 Dec 2026: the current station's form comes first (the server says which station that is); the others keep their order
  const forms = [
    { station: 'bid', node: bidBlock },
    { station: 'scope', node: scopeBlock },
    { station: 'estimates', node: estimatesBlock },
    { station: 'split', node: splitBlock },
    { station: 'sow', node: overviewBlock },
  ];
  const ordered = [...forms.filter((f) => f.station === d.current_station), ...forms.filter((f) => f.station !== d.current_station)];

  return (
    <div className="wr-actions">
      <p className="wr-hint">{d.path_label}</p>
      {draftProblem && <Callout kind="problem">{draftProblem}</Callout>}
      {ordered.map((f) => (
        <Fragment key={f.station}>{f.node}</Fragment>
      ))}
      {pdfLink}
      {problem && (
        <Callout kind="problem">
          {problem.text}
          {problem.detail && <> {problem.detail}</>}
        </Callout>
      )}
    </div>
  );
}
