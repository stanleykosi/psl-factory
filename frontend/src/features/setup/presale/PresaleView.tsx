'use client';

// /setup/pre-sale: who assigns a received bid to a project manager and who records a bid's outcome, set once for the organisation
// (4 Dec 2026), read and written on the organisation's home workspace with no workspace to choose (6 Dec 2026). Two steps: what is in
// force, and a new version (two role pickers and the signed decision, then Mark reviewed and Put in force). Putting a version in force
// gives it to every project, existing and new; a catch-up step shows only for a version that is in force but not yet used by projects.
// Every value is the server's; who may press what is the server's `can`; refusals show as they come.
import { Suspense, useState } from 'react';

import { Button, Checkbox, Dialog, Panel, Tag, useToastWhen, type TagTone } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { ProofFields, useProof } from '../ProofFields';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { VersionList, type VersionSource } from '../VersionList';
import { failureNotice, useSetupWrite } from '../writes';
import { readPresale, sendPresale, type PresaleCommand, type PresaleRead, type PresaleResult } from './api';

import './presale.css';

function rolloutWarning(result: PresaleResult) {
  const { rollout_error, projects_given, projects_refused } = result;
  if (!rollout_error && !projects_refused) return null;
  const applied = `${projects_given} existing project${projects_given === 1 ? '' : 's'} received the update.`;
  const refused = projects_refused ? `${projects_refused} project${projects_refused === 1 ? '' : 's'} refused the update.` : '';
  return ['Check the pre-sale rollout.', applied, rollout_error, refused].filter(Boolean).join(' ');
}

/** The versions come with this page's own read, whose review buttons follow the shared permission check. */
const versionSource = (caseId: string, report: (warning: string | null) => void): VersionSource => ({
  load: async () => {
    const read = await readPresale(caseId);
    return { caseRevision: read.revision, items: read.versions };
  },
  review: async (id, body) => {
    const result = await sendPresale(caseId, { action: 'review', revision: body.case_revision, configuration_id: id, state_id: body.state_id, transition: body.transition });
    if (body.transition === 'active') report(rolloutWarning(result));
    return result;
  },
});
const ASSIGN = 'Who assigns a received bid to a project manager';
const OUTCOME = 'Who records a bid outcome (won or lost)';

type Field = 'assignment_roles' | 'outcome_roles';
type Roles = Record<Field, string[]>;

export function PresalePageView() {
  return (
    <Suspense>
      <ScopedPage home>{({ caseId }) => <PresaleBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function PresaleBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readPresale(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the pre-sale decisions" />;
  return <Steps caseId={caseId} read={state.data} refresh={async () => void (await refresh())} />;
}

const isSet = (read: PresaleRead) => Boolean(read.in_force && read.in_force.assignment_roles.length > 0 && read.in_force.outcome_roles.length > 0);

export function stepStatus(read: PresaleRead): { tone: TagTone; label: string } {
  if (!isSet(read)) return { tone: 'waiting', label: 'Not set' };
  // Publication confirms the default for new projects, even if some existing projects refused it.
  if (read.publication === 'current') return { tone: 'done', label: 'Used for new projects' };
  return { tone: 'person', label: 'Not yet used by projects' };
}

function Steps({ caseId, read, refresh }: { caseId: string; read: PresaleRead; refresh: () => Promise<void> }) {
  const [message, setMessage] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  useToastWhen(message);
  const done = (text: string) => {
    setMessage(text);
    void refresh();
  };
  const status = warning ? { tone: 'waiting' as const, label: 'Rollout incomplete' } : stepStatus(read);
  const set = isSet(read);
  return (
    <div className="setup-page presale-page">
      <h2 className="people-title">Pre-sale decisions</h2>
      {warning && <OutcomeNotice notice={{ tone: 'warning', text: warning }} />}
      <p className="setup-help">Choose who assigns received bids and who records whether a bid was won or lost. Existing projects with their own decisions keep them.</p>
      <Panel head={<span className="presale-head"><span>1. In force</span><Tag tone={status.tone}>{status.label}</Tag></span>} headingLevel={2} className="presale-step">
        <dl className="presale-facts">
          <div><dt>{ASSIGN}</dt><dd>{set ? read.in_force!.assignment_roles.join(', ') : 'Not set'}</dd></div>
          <div><dt>{OUTCOME}</dt><dd>{set ? read.in_force!.outcome_roles.join(', ') : 'Not set'}</dd></div>
        </dl>
        {!set && <p className="setup-help">Until these are set, received bids wait as “Setup needed”: nobody can hand one to a project manager or record its outcome.</p>}
        <p className="setup-help">The roles name people through Who does what. A PMO Lead who is also named PM there can take a bid as its project manager.</p>
      </Panel>

      {read.can.draft && (
        <Panel head={<span className="presale-head"><span>2. New version</span></span>} headingLevel={2} className="presale-step">
          <DraftForm caseId={caseId} read={read} onDone={done} />
          <p className="setup-help">A saved draft changes nothing until it is marked reviewed and put in force.</p>
          <VersionList
            key={read.revision}
            caseId={caseId}
            label="the pre-sale decisions"
            source={versionSource(caseId, setWarning)}
            initial={{ caseRevision: read.revision, items: read.versions }}
            onChanged={() => void refresh()}
          />
        </Panel>
      )}

      {read.can.share && (
        <Panel head={<span className="presale-head"><span>3. Use for every project</span></span>} headingLevel={2} className="presale-step">
          <Publication caseId={caseId} read={read} onDone={(text, problem) => {
            setWarning(problem);
            if (problem) void refresh();
            else done(text);
          }} />
        </Panel>
      )}
    </div>
  );
}

function initial(read: PresaleRead): Roles {
  if (isSet(read)) return { assignment_roles: [...read.in_force!.assignment_roles], outcome_roles: [...read.in_force!.outcome_roles] };
  return { assignment_roles: [...read.suggested.assignment_roles], outcome_roles: [...read.suggested.outcome_roles] };
}

function DraftForm({ caseId, read, onDone }: { caseId: string; read: PresaleRead; onDone: (text: string) => void }) {
  const [roles, setRoles] = useState<Roles>(() => initial(read));
  const [problems, setProblems] = useState<Partial<Record<Field, string>>>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const proof = useProof(caseId, read.proofs.map((p) => ({ id: p.id, label: `Recorded decision ${p.id} (version ${p.version})` })));
  const { busy, run } = useSetupWrite();

  const toggle = (field: Field, role: string, on: boolean) => {
    setRoles((current) => ({ ...current, [field]: on ? [...current[field], role] : current[field].filter((r) => r !== role) }));
    setProblems((current) => ({ ...current, [field]: undefined }));
  };

  const submit = async () => {
    setNotice(null);
    const missing: Partial<Record<Field, string>> = {};
    if (roles.assignment_roles.length === 0) missing.assignment_roles = 'Choose at least one role.';
    if (roles.outcome_roles.length === 0) missing.outcome_roles = 'Choose at least one role.';
    setProblems(missing);
    const proofReady = proof.check();
    if (Object.keys(missing).length > 0 || !proofReady) return;
    let revision = read.revision;
    const result = await run(async () => {
      const evidence = await proof.attach(revision, (next) => {
        revision = next;
      });
      return sendPresale(caseId, { action: 'draft', revision, evidence_id: evidence, ...roles } as PresaleCommand);
    });
    if (!result) return;
    if (result.ok) onDone('Saved as a draft. Mark it reviewed, then put it in force.');
    else setNotice(failureNotice(result.error));
  };

  return (
    <form className="presale-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <RolePicker legend={ASSIGN} hint="PSL’s decision: the PMO Lead." field="assignment_roles" roles={read.roles} chosen={roles.assignment_roles} error={problems.assignment_roles} disabled={busy} onToggle={toggle} />
      <RolePicker legend={OUTCOME} hint="PSL’s decision: the PM, and the PMO Lead as well." field="outcome_roles" roles={read.roles} chosen={roles.outcome_roles} error={problems.outcome_roles} disabled={busy} onToggle={toggle} />
      <ProofFields fields={proof.fields} disabled={busy} />
      {notice && <OutcomeNotice notice={notice} />}
      <div><Button type="submit" busy={busy}>Save as draft</Button></div>
    </form>
  );
}

function RolePicker({ legend, hint, field, roles, chosen, error, disabled, onToggle }: {
  legend: string; hint: string; field: Field; roles: string[]; chosen: string[]; error?: string; disabled: boolean;
  onToggle: (field: Field, role: string, on: boolean) => void;
}) {
  return (
    <fieldset className="presale-roles">
      <legend>{legend}</legend>
      <p className="setup-help">{hint}</p>
      <div className="presale-grid">
        {roles.map((role) => (
          <Checkbox key={role} label={role} checked={chosen.includes(role)} disabled={disabled} onChange={(e) => onToggle(field, role, e.target.checked)} />
        ))}
      </div>
      {error && <p className="setup-help setup-help--error" role="alert">{error}</p>}
    </fieldset>
  );
}

function Publication({ caseId, read, onDone }: { caseId: string; read: PresaleRead; onDone: (text: string, warning: string | null) => void }) {
  const [asked, setAsked] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const inForce = read.in_force;

  const share = async () => {
    if (!inForce) return;
    setNotice(null);
    const result = await run(() => sendPresale(caseId, { action: 'share', revision: read.revision, configuration_id: inForce.id }));
    setAsked(false);
    if (!result) return;
    if (!result.ok) return setNotice(failureNotice(result.error));
    const { projects_given: given } = result.value;
    const existing = given === 0 ? 'No existing project needed them.' : given === 1 ? '1 existing project was given them.' : `${given} existing projects were given them.`;
    onDone(`New projects in ${read.organisation} now start with these decisions. ${existing}`, rolloutWarning(result.value));
  };

  return (
    <>
      {read.publication === 'older' && <p className="setup-plain">New projects start with an earlier version. Use the version in force to change that.</p>}
      {read.publication === 'not_used' && <p className="setup-plain">Projects in {read.organisation} do not use these decisions yet. They were put in force before projects followed them automatically.</p>}
      <p className="setup-help">Projects that chose their own pre-sale decisions keep them.</p>
      {notice && <OutcomeNotice notice={notice} />}
      {read.can.share && (
        <div>
          <Button onClick={() => setAsked(true)} disabled={busy}>Use for every project</Button>
        </div>
      )}
      {asked && (
        <Dialog title="Use for every project?" actionLabel="Use for every project" busy={busy} busyLabel="Sending…" onAction={() => void share()} onCancel={() => setAsked(false)}>
          <p>New projects will start with the version in force, and existing projects without pre-sale decisions of their own get it now.</p>
        </Dialog>
      )}
    </>
  );
}
