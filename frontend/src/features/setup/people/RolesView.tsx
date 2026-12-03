'use client';

// /setup/roles: the teams of each department with their lead and members, a way to create a team, and each person's primary role with a
// way to change it. Every name and role is a returned field; who may do what is the server's decision, and a refusal is shown as it comes.
import { Suspense, useState } from 'react';

import { Button, Callout, Drawer, EmptyState, Select, TextField } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { useRead } from '../read';
import { SetupReadState } from '../ReadStates';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import { ScopedPage } from '../SetupScope';
import { failureNotice, useSetupWrite } from '../writes';
import { createTeam, readTeams, type Team, type TeamMember, type TeamRole } from './api';
import { RoleChange } from './RoleChange';

import './people.css';

export function RolesPageView() {
  return (
    <Suspense>
      <ScopedPage>{({ caseId }) => <RolesBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

const modeWord = (m: TeamMember) => (m.mode === 'lead' ? 'Team lead' : 'Member');

function RolesBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(() => readTeams(caseId));
  const [creating, setCreating] = useState(false);
  const [changing, setChanging] = useState<TeamMember | null>(null);
  const [made, setMade] = useState<string | null>(null);
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the teams" />;

  const { teams, departments } = state.data;
  return (
    <div className="setup-page">
      <div className="people-head">
        <h2 className="people-title">Teams and roles</h2>
        <Button onClick={() => setCreating(true)}>Create team</Button>
      </div>
      {made && <Callout kind="success">The team “{made}” is created. Invite its lead from Staff accounts.</Callout>}
      {departments.map((dept) => {
        const rows = teams.filter((t) => t.role === dept.role);
        return (
          <section key={dept.role} className="people-dept" aria-labelledby={`dept-${dept.role}`}>
            <h3 id={`dept-${dept.role}`} className="people-dept__title">{dept.name}</h3>
            {rows.length === 0 ? <p className="setup-help">No teams yet.</p> : rows.map((team) => <TeamCard key={team.id} team={team} onChange={setChanging} />)}
          </section>
        );
      })}
      {teams.length === 0 && <EmptyState title="No teams yet.">Create a team for each department, then invite its lead.</EmptyState>}
      {creating && (
        <CreateTeam caseId={caseId} departments={departments} onClose={() => setCreating(false)} onCreated={(name) => { setCreating(false); setMade(name); void refresh(); }} />
      )}
      {changing && <RoleChange caseId={caseId} person={changing} onClose={() => setChanging(null)} onChanged={() => void refresh()} />}
    </div>
  );
}

function TeamCard({ team, onChange }: { team: Team; onChange: (m: TeamMember) => void }) {
  const leads = team.members.filter((m) => m.mode === 'lead');
  return (
    <div className="people-team setup-card">
      <h4 className="people-team__name">{team.name}</h4>
      <span className="setup-meta">{leads.length ? `Led by ${leads.map((m) => m.name).join(', ')}` : 'No lead yet'}</span>
      {team.members.length === 0 ? (
        <p className="setup-help">No one has joined this team.</p>
      ) : (
        <ul className="people-members">
          {team.members.map((m) => (
            <li key={m.membership_id}>
              <span className="people-person">
                <strong>{m.name}</strong>
                <span className="setup-meta">{modeWord(m)} · Primary role: {m.primary_role ?? 'none set'}</span>
              </span>
              <Button kind="secondary" size="sm" onClick={() => onChange(m)}>Change role</Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CreateTeam({ caseId, departments, onClose, onCreated }: { caseId: string; departments: { role: TeamRole; name: string }[]; onClose: () => void; onCreated: (name: string) => void }) {
  const [role, setRole] = useState<string>();
  const [name, setName] = useState('');
  const [errors, setErrors] = useState<{ role?: string; name?: string }>({});
  const [notice, setNotice] = useState<Notice | null>(null);
  const { busy, run } = useSetupWrite();
  const submit = async () => {
    const found = { ...(role ? {} : { role: 'Choose a department.' }), ...(name.trim() ? {} : { name: 'Enter a team name.' }) };
    setErrors(found);
    setNotice(null);
    if (!role || !name.trim()) return;
    const result = await run(() => createTeam(caseId, { role: role as TeamRole, name: name.trim() }));
    if (!result) return;
    if (result.ok) onCreated(result.value.name);
    else setNotice(failureNotice(result.error));
  };
  return (
    <Drawer title="Create team" eyebrow="ROLES" subline="A team belongs to one department." onClose={onClose}>
      <form className="people-form" noValidate onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <Select label="Department" placeholder="Choose a department" value={role} error={errors.role} options={departments.map((d) => ({ value: d.role, label: d.name }))} onChange={(v) => { setRole(v); setErrors((e) => ({ ...e, role: undefined })); }} />
        <TextField label="Team name" value={name} maxLength={80} error={errors.name} onChange={(e) => { setName(e.target.value); setErrors((x) => ({ ...x, name: undefined })); }} />
        {notice && <OutcomeNotice notice={notice} />}
        <div className="people-actions">
          <Button type="submit" busy={busy}>Create team</Button>
          <Button kind="secondary" onClick={onClose}>Cancel</Button>
        </div>
      </form>
    </Drawer>
  );
}
