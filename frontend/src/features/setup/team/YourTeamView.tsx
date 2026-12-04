'use client';

// /setup/your-team: for a team lead, the teams they lead now. Members, the invitations still waiting, "Invite a team member" and
// "Get a new link". The server decides what a lead may do (only their own team, only their own department); a refusal is shown as it comes.
import { Suspense, useId, useState } from 'react';

import { Button, Callout, Drawer, EmptyState, TextField, useToast } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { JoinLink } from '../people/InviteDrawer';
import { readInviteOptions, readMyTeams, sendInvitation, type Invited, type MyTeam } from '../people/api';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { RenewLink } from '../staff/RenewLink';
import type { Invitation } from '../staff/api';
import { inviteState } from '../staff/words';
import { failureNotice, useSetupWrite } from '../writes';

import '../people/people.css';

export function YourTeamPageView() {
  return (
    <Suspense>
      <YourTeamBody />
    </Suspense>
  );
}

function YourTeamBody() {
  const { state, retry, refresh } = useRead(readMyTeams);
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="your team" />;
  const teams = state.data.teams;
  return (
    <div className="setup-page">
      <h2 className="people-title">Your team</h2>
      {teams.length === 0 && <EmptyState title="You don’t lead a team.">Teams you lead will appear here, with the people you can invite.</EmptyState>}
      {teams.map((team) => <TeamSection key={team.membership_id} team={team} onChanged={() => void refresh()} />)}
    </div>
  );
}

function TeamSection({ team, onChanged }: { team: MyTeam; onChanged: () => void }) {
  const waiting = useRead(() => readInviteOptions(team.case_id, team.team_id));
  const [inviting, setInviting] = useState(false);
  const [renewing, setRenewing] = useState<Invitation | null>(null);
  const toast = useToast();
  const rows = waiting.state.status === 'ready' ? waiting.state.data.invitations.filter((r) => r.status !== 'accepted' && r.status !== 'superseded') : [];
  const reload = () => { void waiting.refresh(); onChanged(); };
  return (
    <section className="people-team setup-card" aria-labelledby={`team-${team.membership_id}`}>
      <div className="people-head">
        <div className="people-person">
          <h3 id={`team-${team.membership_id}`} className="people-team__name">{team.team}</h3>
          <span className="setup-meta">{team.department}</span>
        </div>
        {team.can_invite && <Button onClick={() => setInviting(true)}>Invite a team member</Button>}
      </div>
      {!team.can_invite && <Callout kind="info" announce={false}>You can’t invite people to this team right now. Ask your administrator.</Callout>}
      <ul className="people-members" aria-label={`People in ${team.team}`}>
        {team.members.map((m) => (
          <li key={m.membership_id}>
            <span className="people-person"><strong>{m.name}</strong><span className="setup-meta">{m.mode === 'lead' ? 'Team lead' : 'Member'}</span></span>
          </li>
        ))}
      </ul>
      <h4 className="people-dept__title">Waiting to join</h4>
      {waiting.state.status === 'loading' && <p className="setup-help" role="status">Loading…</p>}
      {waiting.state.status === 'error' && <Callout kind="problem" announce={false}>We couldn’t load the invitations for this team.</Callout>}
      {waiting.state.status === 'ready' && rows.length === 0 && <p className="setup-help">No one is waiting to join.</p>}
      {rows.length > 0 && (
        <ul className="people-members" aria-label={`Invitations waiting for ${team.team}`}>
          {rows.map((row) => (
            <li key={row.id}>
              <span className="people-person"><strong>{row.name}</strong><span className="setup-meta">{row.email} · {inviteState(row)}</span></span>
              <Button kind="secondary" size="sm" onClick={() => setRenewing(row)}>Get a new link</Button>
            </li>
          ))}
        </ul>
      )}
      {inviting && <MemberInvite team={team} onClose={() => setInviting(false)} onInvited={() => { toast.show('The invitation is created.'); reload(); }} />}
      {renewing && <RenewLink row={renewing} leadTeamId={team.team_id} onClose={() => setRenewing(null)} onRenewed={reload} />}
    </section>
  );
}

type Field = 'name' | 'username' | 'email';

function MemberInvite({ team, onClose, onInvited }: { team: MyTeam; onClose: () => void; onInvited: () => void }) {
  const id = useId();
  const [entries, setEntries] = useState({ name: '', username: '', email: '' });
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const [invited, setInvited] = useState<Invited | null>(null);
  const { busy, run } = useSetupWrite();
  const set = (field: Field, value: string) => {
    setEntries((e) => ({ ...e, [field]: value }));
    setErrors((e) => ({ ...e, [field]: undefined }));
  };
  const submit = async () => {
    const found: Partial<Record<Field, string>> = {};
    if (!entries.name.trim()) found.name = 'Enter their full name.';
    if (!entries.username.trim()) found.username = 'Choose a sign-in name.';
    if (!/^\S+@\S+\.\S+$/.test(entries.email.trim())) found.email = 'Enter a full email address, for example sola@company.com.';
    setErrors(found);
    setNotice(null);
    if (Object.keys(found).length > 0) return;
    const result = await run(async () => {
      const options = await readInviteOptions(team.case_id, team.team_id);
      return sendInvitation(team.case_id, {
        revision: options.revision, name: entries.name.trim(), username: entries.username.trim(), email: entries.email.trim(),
        authority_id: options.authority_id, membership_id: options.membership_id, role: team.role, mode: 'member', team_id: team.team_id, preceding_id: null,
      });
    });
    if (!result) return;
    if (result.ok) setInvited(result.value);
    else setNotice(failureNotice(result.error));
  };
  const close = () => {
    if (invited) onInvited();
    onClose();
  };
  return (
    <Drawer title="Invite a team member" eyebrow="YOUR TEAM" subline={`They join ${team.team}. They set their own password from a link you send.`} onClose={close}>
      {invited ? (
        <JoinLink invited={invited} onClose={close} />
      ) : (
        <form className="people-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          <TextField label="Full name" id={`${id}-name`} value={entries.name} maxLength={150} error={errors.name} onChange={(e) => set('name', e.target.value)} />
          <TextField label="Sign-in name" id={`${id}-username`} value={entries.username} maxLength={150} error={errors.username} autoComplete="off" onChange={(e) => set('username', e.target.value)} />
          <TextField label="Email" id={`${id}-email`} type="email" value={entries.email} maxLength={254} error={errors.email} onChange={(e) => set('email', e.target.value)} />
          {notice && <OutcomeNotice notice={notice} />}
          <div className="people-actions">
            <Button type="submit" busy={busy}>Create invitation</Button>
            <Button kind="secondary" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      )}
    </Drawer>
  );
}
