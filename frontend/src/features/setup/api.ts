// The Setup calls on the live contract (1.24.0). Each is one request; nothing here retries.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';
import { uploadCaseFile } from '@/features/workspace/evidence';

type Json<K extends keyof operations, S extends number = 200> = operations[K]['responses'] extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

export type ScopesPage = Json<'setup_scope_options'>;
export type Workspace = ScopesPage['workspaces'][number];
export type OrganisationPolicy = ScopesPage['organisation_policies'][number];
export type RulesRead = Json<'setup_rules'>;
export type RuleItem = RulesRead['items'][number];
export type VersionsPage = Json<'policy_reviews_versions'>;
export type Version = VersionsPage['items'][number];
export type Transition = Version['actions'][number];
export type DelegationsRead = Json<'workspaces_delegations'>;
export type DelegationItem = DelegationsRead['items'][number];
export type DelegationOptions = Json<'setup_delegation_options'>;
export type DraftBody = operations['setup_draft_delegation']['requestBody']['content']['application/json'];
export type DraftSaved = Json<'setup_draft_delegation', 201>;
export type TemplatesRead = Json<'documents_catalogue'>;
export type TemplateItem = TemplatesRead['items'][number];
export type ProofRecorded = Json<'setup_decision_proof', 201>;
export type ReplacedTemplate = Json<'documents_replace_template'>;

const path = (caseId: string) => ({ path: { case_id: caseId } });
const writePath = (caseId: string) => ({ ...path(caseId), ...csrfHeader });

export const readScopes = (page?: number) => call(liveApi.GET('/api/v1/setup/scopes', { params: { query: page ? { page } : {} } }));
export const readRules = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/rules', { params: path(caseId) }));
export const readPrimaryRoles = () => call(liveApi.GET('/api/v1/setup/primary-roles'));

export const readVersions = (caseId: string, component?: string, page?: number) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/policy-configurations', { params: { ...path(caseId), query: { ...(component ? { component } : {}), ...(page ? { page } : {}) } } }));

export const reviewVersion = (caseId: string, configurationId: number, body: { case_revision: number; state_id: number; transition: Transition }) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/policy-configurations/{configuration_id}/review', { params: { path: { case_id: caseId, configuration_id: configurationId }, ...csrfHeader }, body }));

export const readDelegations = (caseId: string) => call(liveApi.GET('/api/v1/setup/{case_id}/delegations', { params: path(caseId) }));
export const readDelegationOptions = (caseId: string, role?: string) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/delegations/options', { params: { ...path(caseId), query: role ? { role } : {} } }));
export const saveDelegationDraft = (caseId: string, body: DraftBody) => call(liveApi.POST('/api/v1/setup/{case_id}/delegations/drafts', { params: writePath(caseId), body }));

/** The first step of the proof: the signed decision file, held by the server for this workspace. Returns the upload id. */
export async function uploadProofFile(caseId: string, file: File): Promise<number> {
  return (await uploadCaseFile(caseId, file)).upload_id;
}

/** The second step: the held file recorded as the signed decision. `checked` is true only from the person's own tick. */
export const recordProof = (caseId: string, body: { revision: number; upload_id: number; decision_reference: string }) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/decision-proofs', { params: writePath(caseId), body: { ...body, checked: true } }));

export const readTemplates = (caseId: string, cursor?: string | null) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/templates', { params: { ...path(caseId), query: cursor ? { templates: cursor } : {} } }));

export type ReplaceFields = { previous: number; proof: number; revision: number; request_key: string; file: File };

/** One multipart request; the browser sets the boundary. */
export function replaceTemplate(caseId: string, fields: ReplaceFields) {
  const form = new FormData();
  form.append('previous', String(fields.previous));
  form.append('proof', String(fields.proof));
  form.append('revision', String(fields.revision));
  form.append('request_key', fields.request_key);
  form.append('file', fields.file);
  return call(
    liveApi.POST('/api/v1/projects/{case_id}/templates/replacements', {
      params: writePath(caseId),
      body: { previous: 0, proof: 0, revision: 0, request_key: '', file: '' },
      bodySerializer: () => form,
    }),
  );
}

export type AppointmentsRead = Json<'policy_reviews_appointments'>;
export type AppointmentBody = operations['policy_reviews_draft_appointments']['requestBody']['content']['application/json'];
export type AppointmentSaved = Json<'policy_reviews_draft_appointments', 201>;
export const readAppointments = (caseId: string, page?: number) =>
  call(liveApi.GET('/api/v1/setup/{case_id}/decision-appointments', { params: { ...path(caseId), query: page ? { page } : {} } }));
export const saveAppointmentDraft = (caseId: string, body: AppointmentBody) =>
  call(liveApi.POST('/api/v1/setup/{case_id}/decision-appointments', { params: writePath(caseId), body }));
