'use client';

// The staff reads. The first page is read when the view opens and again when the search or the status changes (back to the first page of
// both groups). "Show more" follows each group's own page counter and appends what comes, in the order served. The counts are read
// from the first page of the current search and status and never added up from rows. A failed "Show more" keeps what is shown.
import { useCallback, useEffect, useRef, useState } from 'react';

import type { ApiError } from '@/api/errors';

import { asApiError } from '../read';
import { readPerson, readRoster, rosterQuery, type Invitation, type PersonRead, type PersonWorkspace, type Roster, type StaffPerson, type StatusFilter } from './api';

type More = 'idle' | 'loading' | 'failed';
export type StaffList = Pick<Roster, 'people_total' | 'invitations_total' | 'observed_at' | 'available'> & {
  people: StaffPerson[];
  invitations: Invitation[];
  nextPage: number | null;
  nextInvitationsPage: number | null;
  morePeople: More;
  moreInvitations: More;
};
export type StaffState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; list: StaffList };

export function useStaffList(q: string, status: StatusFilter) {
  const [state, setState] = useState<StaffState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const run = useRef<{ dead: boolean }>({ dead: false });

  useEffect(() => {
    const mine = { dead: false };
    run.current = mine;
    readRoster(rosterQuery({ q, status }))
      .then((body) => {
        if (mine.dead) return;
        setState({
          status: 'ready',
          list: { people: body.people, invitations: body.invitations, people_total: body.people_total, invitations_total: body.invitations_total, observed_at: body.observed_at, available: body.available, nextPage: body.next_page, nextInvitationsPage: body.next_invitations_page, morePeople: 'idle', moreInvitations: 'idle' },
        });
      })
      .catch((error: unknown) => {
        if (!mine.dead) setState({ status: 'error', error: asApiError(error) });
      });
    return () => {
      mine.dead = true;
    };
  }, [q, status, attempt]);

  const retry = useCallback(() => {
    setState({ status: 'loading' });
    setAttempt((n) => n + 1);
  }, []);

  const more = useCallback(
    (group: 'people' | 'invitations') => {
      if (state.status !== 'ready') return;
      const { list } = state;
      const page = group === 'people' ? list.nextPage : list.nextInvitationsPage;
      const flag = group === 'people' ? 'morePeople' : 'moreInvitations';
      if (page === null || list[flag] === 'loading') return;
      const mine = run.current;
      const patch = (change: (l: StaffList) => Partial<StaffList>) =>
        setState((s) => (!mine.dead && s.status === 'ready' ? { status: 'ready', list: { ...s.list, ...change(s.list) } } : s));
      patch(() => ({ [flag]: 'loading' }));
      readRoster(rosterQuery({ q, status, ...(group === 'people' ? { page } : { invitationsPage: page }) }))
        .then((body) =>
          patch((l) =>
            group === 'people'
              ? { people: [...l.people, ...body.people], nextPage: body.next_page, morePeople: 'idle' }
              : { invitations: [...l.invitations, ...body.invitations], nextInvitationsPage: body.next_invitations_page, moreInvitations: 'idle' },
          ),
        )
        .catch((error: unknown) => {
          if (asApiError(error).kind === 'unauthenticated' && !mine.dead) setState({ status: 'error', error: asApiError(error) });
          else patch(() => ({ [flag]: 'failed' }));
        });
    },
    [state, q, status],
  );

  return { state, retry, more };
}

export type PersonState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; person: PersonRead['person']; workspaces: PersonWorkspace[]; nextPage: number | null; more: More };

/** One person and their workspaces, page by page. A null id makes no request. */
export function usePerson(personId: number | null) {
  const [state, setState] = useState<PersonState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const run = useRef<{ dead: boolean }>({ dead: false });

  useEffect(() => {
    if (personId === null) return;
    const mine = { dead: false };
    run.current = mine;
    readPerson(personId)
      .then((body) => {
        if (!mine.dead) setState({ status: 'ready', person: body.person, workspaces: body.workspaces, nextPage: body.next_page, more: 'idle' });
      })
      .catch((error: unknown) => {
        if (!mine.dead) setState({ status: 'error', error: asApiError(error) });
      });
    return () => {
      mine.dead = true;
    };
  }, [personId, attempt]);

  const retry = useCallback(() => {
    setState({ status: 'loading' });
    setAttempt((n) => n + 1);
  }, []);

  const more = useCallback(() => {
    if (personId === null || state.status !== 'ready' || state.nextPage === null || state.more === 'loading') return;
    const mine = run.current;
    const page = state.nextPage;
    const patch = (change: Partial<Extract<PersonState, { status: 'ready' }>>) => setState((s) => (!mine.dead && s.status === 'ready' ? { ...s, ...change } : s));
    patch({ more: 'loading' });
    readPerson(personId, page)
      .then((body) => setState((s) => (!mine.dead && s.status === 'ready' ? { ...s, workspaces: [...s.workspaces, ...body.workspaces], nextPage: body.next_page, more: 'idle' } : s)))
      .catch((error: unknown) => {
        if (asApiError(error).kind === 'unauthenticated' && !mine.dead) setState({ status: 'error', error: asApiError(error) });
        else patch({ more: 'failed' });
      });
  }, [personId, state]);

  return { state, retry, more };
}
