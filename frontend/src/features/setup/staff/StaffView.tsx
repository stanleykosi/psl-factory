'use client';

// /setup/staff (SCR-21-desktop, SCR-21-mobile): who has an account and what each person can reach. Every cell is a returned field; the
// server decides who may open it (A-53). "Invite someone" opens the invitation drawer; deactivate, restore and resend are not drawn here.
import Link from 'next/link';
import { useState } from 'react';

import { Button, Callout, EmptyState, formatDateTime, SearchField, Segmented, Table, Tag, useIsPhone } from '@/components';

import { InviteDrawer } from '../people/InviteDrawer';
import { RenewLink } from './RenewLink';
import { useSetupPhoneBack, useSetupRead } from '../SetupFrame';
import type { Invitation, StaffPerson, StatusFilter } from './api';
import { accessLost, StaffReadState } from './StaffStates';
import { useStaffList, type StaffList } from './useStaff';
import { deactivatedText, inviteSent, inviteState, lastSignedIn, peopleCount } from './words';

import './staff.css';

const STATUSES: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
];

export function StaffPageView() {
  const [text, setText] = useState('');
  const [q, setQ] = useState('');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [now] = useState(() => new Date());
  const [inviting, setInviting] = useState(false);
  const [renewing, setRenewing] = useState<Invitation | null>(null);
  const { state, retry, more } = useStaffList(q, status);
  const phone = useIsPhone();
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' && !accessLost(state.error) ? 'ready' : state.status);

  if (state.status !== 'ready') return <StaffReadState state={state} retry={retry} what="the staff accounts" />;
  const { list } = state;
  const searching = q.trim() !== '' || status !== 'all';
  const nothing = list.people.length === 0 && list.invitations.length === 0;

  return (
    <div className="setup-page staff">
      <div className="staff__head">
        <h2 className="staff__title">Staff accounts</h2>
        <Button onClick={() => setInviting(true)}>Invite someone</Button>
      </div>
      {inviting && <InviteDrawer onClose={() => setInviting(false)} onInvited={retry} />}
      {renewing && <RenewLink row={renewing} onClose={() => setRenewing(null)} onRenewed={retry} />}
      <div role="search" className="psl-toolbar staff__toolbar">
        <SearchField label="Search staff" fieldClassName="setup-search" placeholder="Search by name or email" value={text} onChange={setText} onSearch={setQ} maxLength={120} />
        <Segmented label="Show" options={STATUSES} value={status} onChange={setStatus} phone={phone} />
      </div>
      {!list.available && (
        <Callout kind="warning" announce={false}>
          The staff list is not available to you or could not be read in full right now. As of {formatDateTime(list.observed_at)}.
        </Callout>
      )}
      {nothing && list.available ? (
        <EmptyState title="No staff accounts to show.">{searching ? 'Your search or filter may be hiding people.' : 'People with an account will appear here.'}</EmptyState>
      ) : (
        <>
          <p className="setup-more staff__count">{peopleCount(list.people_total)}</p>
          {list.people.length > 0 && (phone ? <PeopleCards list={list} now={now} /> : <PeopleTable list={list} now={now} />)}
          <MoreButton status={list.morePeople} next={list.nextPage !== null} onMore={() => more('people')} noun="people" />
          {(list.invitations.length > 0 || list.invitations_total > 0) && (
            <section aria-labelledby="staff-invited" className="staff__invited">
              <h3 id="staff-invited" className="staff__heading">
                Invited, not set up <span className="setup-more">{list.invitations_total}</span>
              </h3>
              <InvitedTable rows={list.invitations} now={now} phone={phone} onRenew={setRenewing} />
              <MoreButton status={list.moreInvitations} next={list.nextInvitationsPage !== null} onMore={() => more('invitations')} noun="invitations" />
            </section>
          )}
        </>
      )}
    </div>
  );
}

function MoreButton({ status, next, onMore, noun }: { status: 'idle' | 'loading' | 'failed'; next: boolean; onMore: () => void; noun: string }) {
  if (!next) return null;
  return (
    <div className="staff__more">
      {status === 'failed' && <p className="setup-help setup-help--error" role="alert">We couldn’t load more {noun}. The ones shown are unchanged.</p>}
      <Button kind="secondary" busy={status === 'loading'} onClick={onMore}>
        {status === 'failed' ? 'Try again' : 'Show more'}
      </Button>
    </div>
  );
}

const state = (row: StaffPerson) => (row.active ? <Tag tone="done">ACTIVE</Tag> : <Tag tone="neutral">{deactivatedText(row.deactivated_at)}</Tag>);
const name = (row: StaffPerson) => (
  <Link className="psl-link staff__name" href={`/setup/staff/${row.id}`}>
    {row.name}
  </Link>
);

function PeopleTable({ list, now }: { list: StaffList; now: Date }) {
  return (
    <Table
      caption="Staff accounts"
      className="setup-table staff__table"
      columns={[
        { key: 'person', header: 'PERSON', cell: (row: StaffPerson) => <div className="staff__person">{name(row)}<span className="setup-meta">{row.email}</span></div> },
        { key: 'access', header: 'ACCESS', cell: (row) => row.access },
        { key: 'state', header: 'ACCOUNT', cell: state },
        { key: 'seen', header: 'LAST SIGNED IN', cell: (row) => lastSignedIn(row.last_signed_in_at, now) },
      ]}
      rows={list.people}
      rowKey={(row) => String(row.id)}
      empty="No people match your search."
    />
  );
}

function PeopleCards({ list, now }: { list: StaffList; now: Date }) {
  return (
    <ul className="setup-cards">
      {list.people.map((row) => (
        <li key={row.id} className="setup-card">
          {name(row)}
          <span className="setup-meta">{row.email}</span>
          <span>{row.access}</span>
          {state(row)}
          <span className="setup-card__line">{lastSignedIn(row.last_signed_in_at, now)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Waiting to join, link expired, joined or replaced, as a tag. */
function InviteStatus({ row }: { row: Invitation }) {
  const [tone, label] = row.status === 'accepted' ? ['done', 'Joined'] as const : row.status === 'expired' ? ['person', 'Link expired'] as const
    : row.status === 'superseded' ? ['neutral', 'Replaced by a newer link'] as const : ['waiting', 'Waiting to join'] as const;
  return <Tag tone={tone}>{label}</Tag>;
}

const renewable = (row: Invitation) => (row.status === 'pending' || row.status === 'expired') && Boolean(row.role);

function InvitedTable({ rows, now, phone, onRenew }: { rows: Invitation[]; now: Date; phone: boolean; onRenew: (row: Invitation) => void }) {
  const action = (row: Invitation) => renewable(row)
    ? <Button kind="secondary" size="sm" onClick={() => onRenew(row)}>Get a new link</Button> : null;
  if (phone) {
    return (
      <ul className="setup-cards">
        {rows.map((row) => (
          <li key={row.id} className="setup-card">
            <strong>{row.name}</strong>
            <span className="setup-meta">{row.email}</span>
            <span>{row.access}</span>
            <span className="setup-card__line">{inviteSent(row.created_at, now)}</span>
            <span className="setup-card__line"><InviteStatus row={row} /> {inviteState(row)}</span>
            {action(row)}
          </li>
        ))}
      </ul>
    );
  }
  return (
    <Table
      caption="Invited people"
      className="setup-table staff__table"
      columns={[
        { key: 'person', header: 'PERSON', cell: (row: Invitation) => <div className="staff__person"><strong>{row.name}</strong><span className="setup-meta">{row.email}</span></div> },
        { key: 'role', header: 'ROLE AND TEAM', cell: (row) => row.access },
        { key: 'sent', header: 'SENT', cell: (row) => inviteSent(row.created_at, now) },
        { key: 'status', header: 'STATUS', cell: (row) => <span className="staff__status"><InviteStatus row={row} /><span className="setup-meta">{inviteState(row)}</span></span> },
        { key: 'link', header: 'JOIN LINK', cell: (row) => action(row) },
      ]}
      rows={rows}
      rowKey={(row) => String(row.id)}
      empty="No invitations yet."
    />
  );
}
