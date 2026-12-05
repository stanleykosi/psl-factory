'use client';

// 5 Dec 2026: the PM's SOW details for PSL's Scope of Work layout. Tola can draft the narrative, milestones and out-of-scope
// list from the records carried forward from the won bid; the PM checks and edits them, enters the billing stages and saves.
// Nothing Tola drafts is saved until the PM saves. Only what the read offers is drawn; the rules are the server's. What a
// press did is a toast; only a problem stays on the page.
import { useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, Callout, TextArea, TextField, useToast, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { EMPTY_FORM, formFrom, formHeld, IDS, payload, stagesTotal, type SowForm, type SowRead, type Titled } from './sow';

type ListKey = 'objectives' | 'design_deliverables' | 'development_deliverables' | 'modules';
const LISTS: { key: ListKey; title: string; one: string }[] = [
  { key: 'objectives', title: 'Project objectives', one: 'objective' },
  { key: 'design_deliverables', title: 'Design deliverables', one: 'design deliverable' },
  { key: 'development_deliverables', title: 'Development deliverables', one: 'development deliverable' },
  { key: 'modules', title: 'Core functional modules', one: 'module' },
];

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
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>
              {`Remove ${one} ${n + 1}`}
            </Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { title: '', description: '' }])}>{`Add ${one}`}</Button>
      </div>
    </fieldset>
  );
}

export function SowActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<SowRead>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const toast = useToast();
  const [form, setForm] = useState<SowForm>(() => (d.inputs ? formFrom(d.inputs) : EMPTY_FORM));
  const [drafting, setDrafting] = useState(false);
  const [draftProblem, setDraftProblem] = useState<string | null>(null);
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const save = commands.find((c) => c.id === IDS.save);
  const pdf = d.pdf_url && d.pdf_url.startsWith('/api/v1/') ? d.pdf_url : null;
  if (!save) {
    return pdf ? (
      <div className="wr-actions">
        <a className="psl-link" href={pdf} download>
          Download the SOW (PDF)
        </a>
      </div>
    ) : null;
  }
  const problem = send.notice?.kind === 'error' ? send.notice : null;
  const held = formHeld(form);
  const total = stagesTotal(form.billing_stages);
  const update = (change: Partial<SowForm>) => setForm((f) => ({ ...f, ...change }));
  const locked = d.stages_locked;

  const askTola = async () => {
    setDrafting(true);
    setDraftProblem(null);
    try {
      const result = await call(
        liveApi.POST('/api/v1/work/{work_id}/sow/draft', {
          params: { path: { work_id: ctx.workId }, header: csrfHeader.header },
          body: { expected_revision: d.expected_revision, case_revision: d.case_revision },
        }),
      );
      setForm((f) => formFrom(result.draft, f.billing_stages));
      toast.show('Tola drafted the SOW. Check every section before you save.');
    } catch (error) {
      const failure = error instanceof ApiError ? error : networkError();
      setDraftProblem(failure.message || 'Tola could not draft the SOW just now.');
    } finally {
      setDrafting(false);
    }
  };

  const sendSave = async () => {
    if (held !== null) return;
    await send.run(save, payload(form));
  };

  return (
    <div className="wr-actions">
      <section className="wr-block" aria-label="SOW details">
        <h3 className="wr-head">SOW details (PSL layout)</h3>
        <p className="wr-hint">Tola drafts from the won bid, the requirements and your scope. Check and edit every part; nothing is saved until you save.</p>
        <div className="wr-buttons">
          <Button kind="secondary" busy={drafting} busyLabel="Tola is drafting…" disabled={drafting || send.busy} onClick={() => void askTola()}>
            Ask Tola to draft
          </Button>
          {pdf && (
            <a className="psl-link" href={pdf} download>
              Download the SOW (PDF)
            </a>
          )}
        </div>
        {draftProblem && <Callout kind="problem">{draftProblem}</Callout>}
        <TextField label="One-line brief (cover)" value={form.brief} maxLength={300} onChange={(e) => update({ brief: e.target.value })} />
        <TextArea label="Project overview" limit={3000} value={form.overview} onChange={(e) => update({ overview: e.target.value })} />
      </section>
      {LISTS.map((list) => (
        <TitledList key={list.key} title={list.title} one={list.one} rows={form[list.key]} onChange={(rows) => update({ [list.key]: rows } as Partial<SowForm>)} />
      ))}
      <fieldset className="wr-block">
        <legend className="wr-head">Timeline: milestones by week</legend>
        {form.milestones.map((m, n) => {
          const set = (change: Partial<typeof m>) => update({ milestones: form.milestones.map((row, i) => (i === n ? { ...row, ...change } : row)) });
          return (
            <div key={n} className="wr-block">
              <TextField label={`Milestone ${n + 1}`} value={m.name} maxLength={160} onChange={(e) => set({ name: e.target.value })} />
              <TextField label="Start week" inputMode="numeric" value={m.start_week} onChange={(e) => set({ start_week: e.target.value })} />
              <TextField label="End week" inputMode="numeric" value={m.end_week} onChange={(e) => set({ end_week: e.target.value })} />
              <div className="wr-buttons">
                <Button kind="text" onClick={() => update({ milestones: form.milestones.filter((_, i) => i !== n) })}>{`Remove milestone ${n + 1}`}</Button>
              </div>
            </div>
          );
        })}
        <div className="wr-buttons">
          <Button kind="secondary" onClick={() => update({ milestones: [...form.milestones, { name: '', start_week: '', end_week: '' }] })}>
            Add milestone
          </Button>
        </div>
      </fieldset>
      <fieldset className="wr-block" disabled={locked}>
        <legend className="wr-head">Billing structure</legend>
        {locked && <p className="wr-hint">Approvals have started, so the billing stages are fixed. A revised proposal can carry new ones.</p>}
        {form.billing_stages.map((s, n) => {
          const set = (change: Partial<typeof s>) => update({ billing_stages: form.billing_stages.map((row, i) => (i === n ? { ...row, ...change } : row)) });
          return (
            <div key={n} className="wr-block">
              <TextField label={`Stage ${n + 1}`} value={s.name} maxLength={160} hint="For example Upfront" onChange={(e) => set({ name: e.target.value })} />
              <TextField label="Percentage" inputMode="decimal" value={s.percent} hint="For example 30" onChange={(e) => set({ percent: e.target.value })} />
              <TextField label="When it is billed" value={s.trigger} maxLength={160} hint="For example Before User Acceptance Testing (UAT)" onChange={(e) => set({ trigger: e.target.value })} />
              {!locked && (
                <div className="wr-buttons">
                  <Button kind="text" onClick={() => update({ billing_stages: form.billing_stages.filter((_, i) => i !== n) })}>{`Remove stage ${n + 1}`}</Button>
                </div>
              )}
            </div>
          );
        })}
        {total && <p className="wr-hint">{total.text}</p>}
        {!locked && (
          <div className="wr-buttons">
            <Button kind="secondary" onClick={() => update({ billing_stages: [...form.billing_stages, { name: '', percent: '', trigger: '' }] })}>
              Add billing stage
            </Button>
          </div>
        )}
      </fieldset>
      <section className="wr-block" aria-label="Out of scope">
        <TextArea label="Out of scope (one item per line)" limit={2400} value={form.out_of_scope} onChange={(e) => update({ out_of_scope: e.target.value })} />
      </section>
      <div className="wr-buttons">
        <Button
          kind="primary"
          disabled={send.busy || (save.disabledReason ?? send.lockedReason(save.id) ?? held) !== null}
          busy={send.pending === save.id}
          busyLabel="Saving…"
          reason={save.disabledReason ?? send.lockedReason(save.id) ?? held}
          onClick={() => void sendSave()}
        >
          {save.label}
        </Button>
      </div>
      {problem && (
        <Callout kind="problem">
          {problem.text}
          {problem.detail && <> {problem.detail}</>}
        </Callout>
      )}
    </div>
  );
}
