// The people and team calls on the live contract (1.35.0): invite someone, read and create teams, change a primary role. One request each; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type InviteOptions = Json<'staff_access_invitations'>;
export type InviteBody = operations['staff_access_invite']['requestBody']['content']['application/json'];
export type Invited = Json<'staff_access_invite', 201>;
export type MyTeams = Json<'staff_access_my_teams'>;
export type MyTeam = MyTeams['teams'][number];
export type TeamsRead = Json<'roles_team_list'>;
export type Team = TeamsRead['teams'][number];
export type TeamMember = Team['members'][number];
export type TeamRole = Team['role'];
export type RoleReview = Json<'roles_review'>;
export type RoleApplied = Json<'roles_apply'>;

const path = (caseId: string) => ({ path: { case_id: caseId } });
const write = (caseId: string) => ({ ...path(caseId), ...csrfHeader });

/** `teamId` reads a team lead's own authority and that team's member invitations; without it, the administrator's. */
export const readInviteOptions = (caseId: string, teamId?: number) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/invitations', { params: { ...path(caseId), query: teamId === undefined ? {} : { team_id: teamId } } }));
export const readMyTeams = () => call(liveApi.GET('/api/v1/setup/my-teams'));
export const sendInvitation = (caseId: string, body: InviteBody) => call(liveApi.POST('/api/v1/setup/{case_id}/invitations', { params: write(caseId), body }));

export const readTeams = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/teams', { params: path(caseId) }));
export const createTeam = (caseId: string, body: { role: TeamRole; name: string }) => call(liveApi.POST('/api/v1/setup/{case_id}/teams', { params: write(caseId), body }));

/** `role` undefined reads the person's current role; '' previews removing it; a key previews that role. */
export const readRoleReview = (caseId: string, personId: number, role?: string) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/people/{person_id}/primary-role', { params: { path: { case_id: caseId, person_id: personId }, query: role === undefined ? {} : { role } } }));
export const applyRole = (caseId: string, personId: number, body: { role_key: string | null; fingerprint: string; reason: string; operation: string }) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/people/{person_id}/primary-role', { params: { path: { case_id: caseId, person_id: personId }, ...csrfHeader }, body: { ...body, confirmed: true } }));

/** Roles that stand alone, with no team. The server decides who may be invited; this only chooses which fields to draw. */
export const STANDALONE: readonly string[] = ['cto', 'ceo'];

/** The full link to send: the server's path on this site's own address (an absolute link from the server is kept as it is). */
export function joinLink(joinUrl: string, origin: string): string {
  return /^https?:\/\//.test(joinUrl) ? joinUrl : `${origin}${joinUrl}`;
}

/** How long the invitation lasts, in whole minutes, from the two times the server returned. */
export const minutesValid = (invited: Pick<Invited['invitation'], 'created_at' | 'expires_at'>) =>
  Math.max(1, Math.round((new Date(invited.expires_at).getTime() - new Date(invited.created_at).getTime()) / 60_000));

/** How long a join link lasts, in plain words: "7 days", "2 hours", "45 minutes". */
export function validFor(invited: Pick<Invited['invitation'], 'created_at' | 'expires_at'>): string {
  const minutes = minutesValid(invited);
  const [n, unit] = minutes >= 1440 ? [Math.round(minutes / 1440), 'day'] : minutes >= 60 ? [Math.round(minutes / 60), 'hour'] : [minutes, 'minute'];
  return `${n} ${unit}${n === 1 ? '' : 's'}`;
}
