// The client reads on the live contract (clients_directory, clients_group, workspaces_client, clients_contact_history).
// The one write is the project (primary client) contact; recording a billing contact stays held (no proof upload route yet).
import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, errorFromResponse } from '@/api/errors';
import type { paths } from '@/api/live-schema';

type Json<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer T } } } } } ? T : never;

export type Directory = Json<'/api/v1/clients'>;
export type GroupRow = Directory['groups'][number];
export type ProjectRow = Directory['projects'][number];
export type Group = Json<'/api/v1/clients/groups/{group}'>;
export type Debt = NonNullable<Group['debt']>;
export type Workspace = Json<'/api/v1/clients/{case_id}'>;
export type Contact = Workspace['contacts'][number];
export type History = Json<'/api/v1/clients/{case_id}/contacts/history'>;
export type Billing = ProjectRow['billing'];

export type DirectoryQuery = { q?: string; billing?: Billing; clients_page?: number; page?: number };

export const fetchDirectory = (query: DirectoryQuery): Promise<Directory> => call(liveApi.GET('/api/v1/clients', { params: { query } }));

export const fetchGroup = (group: string, page?: number): Promise<Group> =>
  call(liveApi.GET('/api/v1/clients/groups/{group}', { params: { path: { group }, query: page ? { page } : {} } }));

export const fetchWorkspace = (caseId: string): Promise<Workspace> => call(liveApi.GET('/api/v1/clients/{case_id}', { params: { path: { case_id: caseId } } }));

export const fetchHistory = (caseId: string, customer?: string, page?: number): Promise<History> =>
  call(liveApi.GET('/api/v1/clients/{case_id}/contacts/history', { params: { path: { case_id: caseId }, query: { purpose: 'billing', ...(customer ? { customer } : {}), ...(page ? { page } : {}) } } }));

export type ContactOptions = Json<'/api/v1/clients/{case_id}/contacts/options'>;
export type ContactProof = ContactOptions['proofs'][number];
export type ContactInput = { client_name: string; name: string; email: string; role: string };
export type SaveOutcome = { kind: 'ok' } | { kind: 'refused'; error: ApiError } | { kind: 'unsure' };

/** Only a person the server lets record project contacts gets an answer; anyone else is refused. */
export const fetchContactOptions = (caseId: string): Promise<ContactOptions> =>
  call(liveApi.GET('/api/v1/clients/{case_id}/contacts/options', { params: { path: { case_id: caseId }, query: { purpose: 'project' } } }));

/** Definitive refusals (4xx) say nothing was written; a network failure or 5xx may have been written and is never resent here. */
export async function saveProjectContact(caseId: string, revision: number, evidenceId: number, input: ContactInput): Promise<SaveOutcome> {
  try {
    const { response, error } = await liveApi.POST('/api/v1/clients/{case_id}/contacts', {
      params: { ...csrfHeader, path: { case_id: caseId } },
      body: { purpose: 'project', customer: '', ...input, evidence_id: evidenceId, expected_revision: revision },
    });
    if (response.ok) return { kind: 'ok' };
    if (response.status >= 500) return { kind: 'unsure' };
    return { kind: 'refused', error: errorFromResponse(response.status, error) };
  } catch (thrown) {
    if (thrown instanceof ApiError && thrown.kind === 'unauthenticated') return { kind: 'refused', error: thrown };
    return { kind: 'unsure' };
  }
}
