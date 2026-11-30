'use client';

// /setup/staff/[personId], read-only: one person and their access by workspace. `access` and `primary_role` are shown as served; the two
// "you can" lines show only when the server says true, and no control sits beside them (the writes are held, D-ADMIN-AUTHORITY).
import Link from 'next/link';

import { Button, EmptyState, Tag, useIsPhone } from '@/components';
import { NotOpenState } from '@/shell/FrameStates';
import { useMe, usePhoneBack } from '@/shell/AppShell';
import { visibleDestinations } from '@/shell/destinations';

import { useKeptQuery, useSetupRead } from '../SetupFrame';
import { personIdFrom, type PersonWorkspace } from './api';
import { accessLost, StaffReadState } from './StaffStates';
import { usePerson } from './useStaff';

import './staff.css';

export function PersonPageView({ personId }: { personId: string }) {
  const id = personIdFrom(personId);
  const { state, retry, more } = usePerson(id);
  const query = useKeptQuery();
  const me = useMe();
  const phone = useIsPhone();
  usePhoneBack({ label: 'Staff accounts', href: `/setup/staff${query}` });
  useSetupRead(id === null ? 'error' : state.status === 'error' && !accessLost(state.error) ? 'ready' : state.status);

  if (id === null) return <NotOpenState first={visibleDestinations(me.destinations)[0]} />;
  if (state.status !== 'ready') return <StaffReadState state={state} retry={retry} what="this person" />;
  const { person, workspaces } = state;

  return (
    <div className="setup-page staff">
      {!phone && (
        <Link className="psl-link staff__back" href={`/setup/staff${query}`}>
          Staff accounts
        </Link>
      )}
      <header className="staff__head">
        <h2 className="staff__title">{person.name}</h2>
        {person.active ? <Tag tone="done">ACTIVE</Tag> : <Tag tone="neutral">DEACTIVATED</Tag>}
        <span className="setup-meta">{person.email}</span>
        <span className="setup-meta">{person.username}</span>
      </header>
      <h3 className="staff__heading">Access by workspace</h3>
      {workspaces.length === 0 ? (
        <EmptyState title="This person has no workspace access.">{null}</EmptyState>
      ) : (
        <ul className="setup-cards">
          {workspaces.map((row) => (
            <WorkspaceRow key={row.case_id} row={row} />
          ))}
        </ul>
      )}
      {state.nextPage !== null && (
        <div className="staff__more">
          {state.more === 'failed' && <p className="setup-help setup-help--error" role="alert">We couldn’t load more workspaces. The ones shown are unchanged.</p>}
          <Button kind="secondary" busy={state.more === 'loading'} onClick={more}>
            {state.more === 'failed' ? 'Try again' : 'Show more'}
          </Button>
        </div>
      )}
    </div>
  );
}

function WorkspaceRow({ row }: { row: PersonWorkspace }) {
  return (
    <li className="setup-card">
      <strong>{row.name}</strong>
      <span>{row.access}</span>
      <span className="setup-card__line">{row.primary_role ?? 'No primary role set'}</span>
      {row.can_edit_profile && <span className="setup-card__line">Profile can be edited by you</span>}
      {row.can_assign_primary_role && <span className="setup-card__line">Primary role can be assigned by you</span>}
    </li>
  );
}
