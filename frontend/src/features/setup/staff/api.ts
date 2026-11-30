// The two staff reads on the live contract (1.24.0). Each is one request; nothing here retries and nothing writes.
import { call, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations> = operations[K]['responses'] extends Record<200, { content: { 'application/json': infer B } }> ? B : never;

export type Roster = Json<'staff_access_roster'>;
export type StaffPerson = Roster['people'][number];
export type Invitation = Roster['invitations'][number];
export type PersonRead = Json<'staff_access_person'>;
export type PersonWorkspace = PersonRead['workspaces'][number];
export type StatusFilter = 'all' | 'active' | 'inactive';

export const MAX_SEARCH = 120;
const MAX_PAGE = 10000;
const validPage = (page: number | undefined) => (page !== undefined && Number.isInteger(page) && page >= 1 && page <= MAX_PAGE ? page : undefined);

/** The query the roster is asked with: a trimmed search cut at 120, no status for All, and only pages from 1 to 10000. */
export function rosterQuery({ q, status, page, invitationsPage }: { q: string; status: StatusFilter; page?: number; invitationsPage?: number }) {
  const search = q.trim().slice(0, MAX_SEARCH).trim();
  const people = validPage(page);
  const invites = validPage(invitationsPage);
  return {
    ...(search ? { q: search } : {}),
    ...(status !== 'all' ? { status } : {}),
    ...(people ? { page: people } : {}),
    ...(invites ? { invitations_page: invites } : {}),
  };
}

/** A person id from the address: a positive whole number, else null (and no request is made). */
export function personIdFrom(text: string): number | null {
  return /^[1-9]\d{0,14}$/.test(text) ? Number(text) : null;
}

export const readRoster = (query: ReturnType<typeof rosterQuery>) => call(liveApi.GET('/api/v1/staff', { params: { query } }));
export const readPerson = (personId: number, page?: number) =>
  call(liveApi.GET('/api/v1/staff/{person_id}', { params: { path: { person_id: personId }, query: validPage(page) ? { page } : {} } }));
