// F-104B: the three calls of the resolution and its review. Each sends one request and never retries; an error is the ApiError
// `call` throws. These are the only writes this feature makes outside useWorkCommand, and each runs from a press.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { ResolutionEvidenceBody, ResolutionProposeBody, ResolutionReviewBody } from '@/api/types';

import type { Resolutions } from './resolutionModel';

export const readResolutions = (caseId: string): Promise<Resolutions> => call(liveApi.GET('/api/v1/projects/{case_id}/incumbent-resolutions', { params: { path: { case_id: caseId } } }));

/** POST incumbent-evidence; resolves to the new evidence id. */
export async function makeEvidence(caseId: string, body: ResolutionEvidenceBody): Promise<number> {
  const made = await call(liveApi.POST('/api/v1/projects/{case_id}/incumbent-evidence', { params: { path: { case_id: caseId }, ...csrfHeader }, body }));
  return made.id;
}

/** POST incumbent-resolutions (propose or review); resolves to the 201's `{ id, case_revision }`. */
export const postResolution = (caseId: string, body: ResolutionProposeBody | ResolutionReviewBody) =>
  call(liveApi.POST('/api/v1/projects/{case_id}/incumbent-resolutions', { params: { path: { case_id: caseId }, ...csrfHeader }, body }));
