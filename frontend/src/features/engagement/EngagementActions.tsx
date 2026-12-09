'use client';

// F-97: the engagement's own controls (the adapter's `Actions` slot): confirm the project manager, record the details, register,
// and check again. Which of them is offered is the response's `actions`; the choices (managers, roles, sources) are the response's
// own lists. Sending, locking and error words are useWorkCommand's, and the result is told from the re-read, never the 201.
import { useState, type ReactNode } from 'react';

import { Button, Callout, Checkbox, DateField, Link, Select, TextArea, TextField, useToastWhen, type SelectOption } from '@/components';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { proofLabel, type Engagement, type Readback } from './model';

const REASON_LIMIT = 2000;
const VALUE_LIMIT = 120;
const LOCKED = 'Check the page before trying again.';
const DONE: Record<string, string> = {
  'engagement.assign': 'The project manager is recorded.',
  'engagement.details': 'The details are recorded.',
  'engagement.register': 'The engagement is registered.',
  'engagement.reassess': 'The check is recorded.',
};

const options = (values: string[]): SelectOption[] => values.map((v) => ({ value: v, label: v }));

export function EngagementActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const e: Engagement = readback.engagement;
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [last, setLast] = useState<string | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [checked, setChecked] = useState(false);
  const [tried, setTried] = useState<string | null>(null);

  const byId = (id: string) => commands.find((c) => c.id === id);
  const field = (name: string, fallback = '') => form[name] ?? fallback;
  const set = (name: string) => (value: string) => setForm({ ...form, [name]: value });
  const proofs: SelectOption[] = e.source_proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }));
  const plans = e.source_proofs.filter((p) => p.kind === 'plan').map((p) => ({ value: String(p.id), label: proofLabel(p) }));
  const managers: SelectOption[] = e.managers.map((m) => ({ value: String(m.id), label: m.name }));
  const needs = e.registration_needs;
  const caseId = /^\/api\/v1\/projects\/([0-9a-f-]{36})$/.exec(e.project.url)?.[1] ?? null;
  const locked = commands.some((c) => send.lockedReason(c.id) !== null);

  const press = async (command: CommandDescriptor, inputs: Record<string, unknown>) => {
    setLast(command.id);
    await send.run(command, inputs);
  };
  const button = (c: CommandDescriptor, label: string, onClick: () => void, held: ReactNode) => {
    const reason = held ?? c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? LOCKED : null);
    return (
      <Button key={c.id} kind="primary" disabled={send.busy || reason !== null} busy={send.pending === c.id && !send.lockedReason(c.id)} busyLabel="Working…" reason={reason} onClick={onClick}>
        {label}
      </Button>
    );
  };
  const missing = (...pairs: [ReactNode, boolean][]): ReactNode => {
    const first = pairs.find(([, ok]) => !ok);
    return first ? first[0] : null;
  };
  const shown = (id: string, ...problems: (string | null)[]) => (tried === id ? (problems.find(Boolean) ?? undefined) : undefined);

  const done = send.notice?.kind === 'success' ? send.notice.text.replace(/^Done\./, DONE[last ?? ''] ?? 'Recorded.') : null;
  useToastWhen(done);

  const assign = byId('engagement.assign');
  const details = byId('engagement.details');
  const register = byId('engagement.register');
  const reassess = byId('engagement.reassess');
  const open = (c: CommandDescriptor | undefined, action: Engagement['actions'][number]) => (c && e.actions.includes(action) ? c : null);

  const a = open(assign, 'assign');
  const d = open(details, 'details');
  const r = open(register, 'register');
  const x = open(reassess, 'reassess');
  // One form for the PM (8 Dec 2026): when both are open, the details and the project identifier are recorded together.
  const one = d !== null && r !== null && e.details === null;
  const proofDefault = String(e.capture?.evidence_id ?? '');
  const proofValue = field('details_proof', proofs.some((p) => p.value === proofDefault) ? proofDefault : '');

  return (
    <div className="wr-actions">
      {a && (
        <section className="wr-block" aria-label="Assign the PM">
          <h3 className="wr-head">Assign the PM</h3>
          <Select label="Project manager" placeholder="Choose a person" options={managers} value={field('pm') || undefined} onChange={set('pm')} error={shown('assign', field('pm') ? null : 'Choose the project manager.')} />
          <Select label="Role" placeholder="Choose a role" options={options(e.assignment_roles)} value={field('assign_role') || undefined} onChange={set('assign_role')} error={shown('assign', field('assign_role') ? null : 'Choose the role.')} />
          <Select label="Source for this choice" placeholder="Choose a source" options={proofs} value={field('assign_proof') || undefined} onChange={set('assign_proof')} error={shown('assign', field('assign_proof') ? null : 'Choose a source.')} />
          <div className="wr-buttons">
            {button(a, a.label, () => {
              setTried('assign');
              if (!field('pm') || !field('assign_role') || !field('assign_proof')) return;
              void press(a, { pm_id: Number(field('pm')), role: field('assign_role'), evidence_id: Number(field('assign_proof')) });
            }, null)}
          </div>
        </section>
      )}
      {one && d && r && (
        <section className="wr-block" aria-label="Register the project">
          <h3 className="wr-head">Register the project</h3>
          <p className="wr-line">Everything needed to register this project is on this form: {[needs.planned_start && 'a planned start date', needs.brief && 'a short description of the client request', needs.client_contact && 'the primary client contact'].filter(Boolean).join(', ') || 'the project identifier'}.</p>
          <TextField label="Project identifier" value={field('reference', e.capture?.reference ?? '')} maxLength={VALUE_LIMIT} onChange={(ev) => set('reference')(ev.target.value)} error={shown('register', field('reference', e.capture?.reference ?? '').trim() ? null : 'Add the project identifier.')} />
          <DateField label={needs.planned_start ? 'Planned start (required)' : 'Planned start'} hint="Tentative until the team confirms the plan." value={field('start', '')} onChange={set('start')} error={shown('register', needs.planned_start && !field('start') ? 'Choose the planned start date.' : null)} />
          <TextArea label={needs.brief ? 'Project description (required)' : 'Project description'} limit={2000} value={field('brief', '')} onChange={(ev) => set('brief')(ev.target.value)} error={shown('register', needs.brief && !field('brief').trim() ? 'Describe the client request in a sentence or two.' : null)} />
          <p className="wr-line">
            {e.project_contact_id ? (
              'The primary client contact on the project record is used.'
            ) : (
              <>
                {needs.client_contact ? 'The primary client contact is required to register this project. ' : 'Add the primary client contact when you have it. '}
                {caseId && <Link href={`/clients/${caseId}`}>Add it in the client record</Link>}
              </>
            )}
          </p>
          <Select label="Source you checked" placeholder="Choose a source" options={proofs} value={proofValue || undefined} onChange={set('details_proof')} error={shown('register', proofValue ? null : 'Choose the source you checked.')} />
          {e.registration_roles.length > 1 && <Select label="Role" placeholder="Choose a role" options={options(e.registration_roles)} value={field('reg_role') || undefined} onChange={set('reg_role')} error={shown('register', field('reg_role') ? null : 'Choose the role.')} />}
          <Checkbox label="I checked the captured details and the source" checked={checked} onChange={(ev) => setChecked(ev.target.checked)} error={shown('register', checked ? null : 'Tick to confirm you checked them.')} />
          <div className="wr-buttons">
            {button(r, 'Register the project', () => {
              setTried('register');
              const reference = field('reference', e.capture?.reference ?? '').trim();
              const role = e.registration_roles.length > 1 ? field('reg_role') : (e.registration_roles[0] ?? '');
              if (!reference || !proofValue || !role || !checked || !e.capture || !e.request_source_id) return;
              if ((needs.planned_start && !field('start')) || (needs.brief && !field('brief').trim()) || (needs.client_contact && !e.project_contact_id)) return;
              void press(r, { role, value: reference, plan_id: e.request_source_id, details_id: null, evidence_id: Number(proofValue), details: { capture_id: e.capture.id, reference, plan_id: e.request_source_id, evidence_id: Number(proofValue), checked: true, planned_start: field('start') || null, contact_id: e.project_contact_id, brief: field('brief').trim() } });
            }, missing(['There is no captured request to attach the details to.', e.capture !== null && e.request_source_id !== null], [caseId ? <>The primary client contact is missing. <Link href={`/clients/${caseId}`}>Add it in the client record</Link> first.</> : 'Add the primary client contact in the client record first.', !needs.client_contact || e.project_contact_id !== null]))}
          </div>
        </section>
      )}
      {d && !one && (
        <section className="wr-block" aria-label="Record the details">
          <h3 className="wr-head">Record the project details</h3>
          <TextField label="Reference" value={field('reference', e.capture?.reference ?? '')} maxLength={VALUE_LIMIT} onChange={(ev) => set('reference')(ev.target.value)} error={shown('details', field('reference', e.capture?.reference ?? '').trim() ? null : 'Add the reference.')} />
          <Select label="Source you checked" placeholder="Choose a source" options={proofs} value={field('details_proof') || undefined} onChange={set('details_proof')} error={shown('details', field('details_proof') ? null : 'Choose the source you checked.')} />
          <p className="wr-line">To register this project you need: {[needs.planned_start && 'a planned start date', needs.brief && 'a short description of the client request', needs.client_contact && 'the primary client contact'].filter(Boolean).join(', ') || 'nothing more than the reference'}.</p>
          <TextArea label={needs.brief ? 'Project description (required)' : 'Project description'} limit={2000} value={field('brief', e.details?.brief ?? '')} onChange={(ev) => set('brief')(ev.target.value)} error={shown('details', needs.brief && !field('brief', e.details?.brief ?? '').trim() ? 'Describe the client request in a sentence or two.' : null)} />
          {e.request_source_id ? <p className="wr-line">The original client request is on file. You can register before planning finishes.</p> : <Select label="Plan" placeholder="Choose the plan" options={plans} value={field('plan') || undefined} onChange={set('plan')} error={shown('details', field('plan') ? null : 'Choose the plan.')} />}
          <DateField label={needs.planned_start ? 'Planned start (required)' : 'Planned start'} hint="Tentative until the team confirms the plan." value={field('start', e.details?.planned_start ?? '')} onChange={set('start')} error={shown('details', needs.planned_start && !field('start', e.details?.planned_start ?? '') ? 'Choose the planned start date.' : null)} />
          <p className="wr-line">
            {e.project_contact_id ? (
              'These details use the current primary contact from the project.'
            ) : (
              <>
                {needs.client_contact ? 'The primary client contact is required to register this project. ' : 'Add the primary client contact when you have it. '}
                {caseId && <Link href={`/clients/${caseId}`}>Add it in the client record</Link>}
              </>
            )}
          </p>
          <Checkbox label="I checked the captured details and the source" checked={checked} onChange={(ev) => setChecked(ev.target.checked)} error={shown('details', checked ? null : 'Tick to confirm you checked them.')} />
          <div className="wr-buttons">
            {button(d, d.label, () => {
              setTried('details');
              const reference = field('reference', e.capture?.reference ?? '').trim();
              if (!reference || !field('details_proof') || !(e.request_source_id || field('plan')) || !checked || !e.capture) return;
              if ((needs.planned_start && !field('start', e.details?.planned_start ?? '')) || (needs.brief && !field('brief', e.details?.brief ?? '').trim())) return;
              void press(d, { capture_id: e.capture.id, reference, brief: field('brief', e.details?.brief ?? '').trim(), plan_id: e.request_source_id ?? Number(field('plan')), checked: true, planned_start: field('start', e.details?.planned_start ?? '') || null, contact_id: e.project_contact_id, evidence_id: Number(field('details_proof')) });
            }, missing(['There is no captured request to attach the details to.', e.capture !== null]))}
          </div>
        </section>
      )}
      {r && !one && (
        <section className="wr-block" aria-label="Register the engagement">
          <h3 className="wr-head">Register the engagement</h3>
          <p className="wr-line">Project identifier: {e.details?.reference}</p>
          <Select label="Role" placeholder="Choose a role" options={options(e.registration_roles)} value={field('reg_role') || undefined} onChange={set('reg_role')} error={shown('register', field('reg_role') ? null : 'Choose the role.')} />
          <div className="wr-buttons">
            {button(r, r.label, () => {
              setTried('register');
              if (!e.details || !field('reg_role')) return;
              void press(r, { role: field('reg_role'), value: e.details.reference, plan_id: e.details.plan_id, details_id: e.details.id, evidence_id: e.details.evidence_id });
            }, missing(['Record the details first.', e.details !== null]))}
          </div>
        </section>
      )}
      {x && (
        <section className="wr-block" aria-label="Check again">
          <h3 className="wr-head">Check again after a change</h3>
          <TextArea label="Why" limit={REASON_LIMIT} value={field('reason')} error={shown('reassess', field('reason').trim() ? null : 'Say why you are checking again.')} onChange={(ev) => set('reason')(ev.target.value)} />
          <div className="wr-buttons">
            {button(x, x.label, () => {
              setTried('reassess');
              if (!field('reason').trim()) return;
              void press(x, { capture_id: e.capture?.id ?? null, reason: field('reason') });
            }, null)}
          </div>
        </section>
      )}
      {send.notice?.kind === 'error' && (
        <Callout kind="problem">
          {send.notice.text}
          {send.notice.detail && <> {send.notice.detail}</>}
        </Callout>
      )}
    </div>
  );
}
