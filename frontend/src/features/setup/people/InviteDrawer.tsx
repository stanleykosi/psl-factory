'use client';

// "Invite someone" (Setup, Staff accounts). The administrator names the person and the role; the server decides whether they may. No email is
// sent: the join link is shown once, to copy and send. The link points at this site's own join page.
import { useId, useState } from 'react';

import { Button, Callout, Drawer, Select, TextField } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { asApiError, useRead } from '../read';
import { loadScopes } from '../scope';
import { failureNotice, useSetupWrite } from '../writes';
import { joinLink, readInviteOptions, readTeams, sendInvitation, STANDALONE, validFor, type Invited } from './api';
import { readPrimaryRoles } from '../api';

import './people.css';

type Field = 'name' | 'username' | 'email' | 'role' | 'team';

export function InviteDrawer({ onClose, onInvited }: { onClose: () => void; onInvited: () => void }) {
  const scopes = useRead(loadScopes);
  const [chosen, setChosen] = useState<string>();
  const [invited, setInvited] = useState<Invited | null>(null);
  const workspaces = scopes.state.status === 'ready' ? scopes.state.data.workspaces.filter((w) => w.can_configure) : [];
  const caseId = chosen ?? workspaces[0]?.case_id;
  const close = () => {
    if (invited) onInvited();
    onClose();
  };

  return (
    <Drawer title="Invite someone" eyebrow="STAFF ACCOUNTS" subline="They set their own password from a link you send." onClose={close}>
      <div className="people-form">
        {scopes.state.status === 'loading' && <p className="setup-help" role="status">Loading…</p>}
        {scopes.state.status === 'error' && <Callout kind="problem" announce={false}>We couldn’t load your workspaces. Close this and try again.</Callout>}
        {scopes.state.status === 'ready' && caseId === undefined && <Callout kind="info" announce={false}>You don’t manage a workspace you can invite people to.</Callout>}
        {workspaces.length > 1 && !invited && (
          <Select label="Workspace" placeholder="Choose a workspace" options={workspaces.map((w) => ({ value: w.case_id, label: w.name, group: w.organisation }))} value={caseId} onChange={setChosen} />
        )}
        {caseId !== undefined && <InviteForm key={caseId} caseId={caseId} invited={invited} onInvited={setInvited} onClose={close} />}
      </div>
    </Drawer>
  );
}

function InviteForm({ caseId, invited, onInvited, onClose }: { caseId: string; invited: Invited | null; onInvited: (i: Invited) => void; onClose: () => void }) {
  const id = useId();
  const options = useRead(() => readInviteOptions(caseId));
  const roles = useRead(readPrimaryRoles);
  const teams = useRead(() => readTeams(caseId));
  const [entries, setEntries] = useState({ name: '', username: '', email: '', role: '', team: '' });
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const set = (patch: Partial<typeof entries>, ...fields: Field[]) => {
    setEntries((e) => ({ ...e, ...patch }));
    setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => !fields.includes(k as Field))));
  };

  if (invited) return <JoinLink invited={invited} onClose={onClose} />;
  if (options.state.status === 'error' || roles.state.status === 'error' || teams.state.status === 'error') {
    const forbidden = [options.state, teams.state].some((s) => s.status === 'error' && asApiError(s.error).kind === 'forbidden');
    return <Callout kind="problem" announce={false}>{forbidden ? 'You can’t invite people to this workspace.' : 'We couldn’t load what is needed to invite someone. Close this and try again.'}</Callout>;
  }
  if (options.state.status !== 'ready' || roles.state.status !== 'ready' || teams.state.status !== 'ready') return <p className="setup-help" role="status">Loading…</p>;

  const open = options.state.data;
  const standalone = STANDALONE.includes(entries.role);
  const teamsForRole = teams.state.data.teams.filter((t) => t.role === entries.role);

  const submit = async () => {
    const found: Partial<Record<Field, string>> = {};
    if (!entries.name.trim()) found.name = 'Enter their full name.';
    if (!entries.username.trim()) found.username = 'Choose a sign-in name.';
    if (!/^\S+@\S+\.\S+$/.test(entries.email.trim())) found.email = 'Enter a full email address, for example sola@company.com.';
    if (!entries.role) found.role = 'Choose a role.';
    else if (!standalone && !entries.team) found.team = 'Choose the team they will lead.';
    setErrors(found);
    setNotice(null);
    if (Object.keys(found).length > 0) return;
    const result = await run(() => sendInvitation(caseId, {
      revision: open.revision, name: entries.name.trim(), username: entries.username.trim(), email: entries.email.trim(),
      authority_id: open.authority_id, membership_id: null, role: entries.role as never, mode: standalone ? 'standalone' : 'lead',
      team_id: standalone ? null : Number(entries.team), preceding_id: null,
    }));
    if (!result) return;
    if (result.ok) onInvited(result.value);
    else setNotice(failureNotice(result.error));
  };

  return (
    <form className="people-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
      <TextField label="Full name" id={`${id}-name`} value={entries.name} maxLength={150} error={errors.name} onChange={(e) => set({ name: e.target.value }, 'name')} />
      <TextField label="Sign-in name" id={`${id}-username`} value={entries.username} maxLength={150} error={errors.username} autoComplete="off" onChange={(e) => set({ username: e.target.value }, 'username')} />
      <TextField label="Email" id={`${id}-email`} type="email" value={entries.email} maxLength={254} error={errors.email} onChange={(e) => set({ email: e.target.value }, 'email')} />
      <Select label="Role" placeholder="Choose a role" value={entries.role || undefined} error={errors.role} options={roles.state.data.roles.map((r) => ({ value: r.key, label: r.name }))} onChange={(role) => set({ role, team: '' }, 'role', 'team')} />
      {entries.role && !standalone && (
        <Select label="Team they will lead" placeholder={teamsForRole.length ? 'Choose a team' : 'No team yet'} value={entries.team || undefined} error={errors.team}
          hint={teamsForRole.length ? undefined : 'Create this department’s team first, under Roles.'} options={teamsForRole.map((t) => ({ value: String(t.id), label: t.name }))} onChange={(team) => set({ team }, 'team')} />
      )}
      {notice && <OutcomeNotice notice={notice} />}
      <div className="people-actions">
        <Button type="submit" busy={busy}>Create invitation</Button>
        <Button kind="secondary" onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
}

export function JoinLink({ invited, onClose }: { invited: Invited; onClose: () => void }) {
  const [copied, setCopied] = useState<'yes' | 'no' | null>(null);
  const link = joinLink(invited.join_url, window.location.origin);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied('yes');
    } catch {
      setCopied('no');
    }
  };
  return (
    <div className="people-form">
      <Callout kind="info">{invited.invitation.name} is invited. They are not set up until they open the link.</Callout>
      <p className="setup-plain">No email is sent. Send this link to the person; it works once and expires in {validFor(invited.invitation)}.</p>
      <TextField label="Join link" value={link} readOnly onFocus={(e) => e.currentTarget.select()} />
      <div className="people-actions">
        <Button onClick={() => void copy()}>Copy link</Button>
        <Button kind="secondary" onClick={onClose}>Done</Button>
      </div>
      {copied === 'yes' && <p className="setup-help" role="status">Link copied.</p>}
      {copied === 'no' && <p className="setup-help setup-help--error" role="alert">We couldn’t copy it. Select the link above and copy it yourself.</p>}
    </div>
  );
}
