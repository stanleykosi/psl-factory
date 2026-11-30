// F-93: recording what happened to an uncertain send (contract 1.24.0): the proof call, the observation read, and the rule for
// which URLs may be used. The observation write itself goes through useWorkCommand (`work.observe.<job id>`, workItemCommands.ts).
// Nothing here sends by itself: each call is made from one press. Neither body has a key field, so a duplicate is stopped by
// the press lock, the uncertain lock and the revision check, and an unknown result is settled by reading the list.
import { call, liveApi } from '@/api/client';
import type { LiveTracking } from '@/api/types';

import { isPanelUrl } from './adapter';
import type { EvidenceId, UploadId } from './evidence';

export type Effect = LiveTracking['uncertain_effects'][number];
export type Outcome = 'delivered' | 'not_delivered' | 'unknown';
export type Observation = { id: number; effect: Effect; outcome: Outcome; proof_id: number; reason: string; recorded_at: string };
export type Proof = { evidence_id: number; kind: string; name: string | null; sha256: string | null; note: string | null; download_url: string | null };

/** The one URL of this work item's observations; anything else is not used. */
export const observationUrl = (workId: number) => `/api/v1/work/${workId}/delivery-observations`;
export const proofsUrl = (workId: number) => `/api/v1/work/${workId}/proofs`;

/** The served URL when it is exactly this work item's own path, else null (the panel is then not drawn). */
export function sameOriginUrl(served: string | null | undefined, expected: string): string | null {
  return typeof served === 'string' && served === expected && isPanelUrl(served) ? served : null;
}

/** POST {proofs_url} `{kind:'pdf_copy', upload_id, case_revision}`; resolves to the evidence id. Throws ApiError. */
export async function attachProof(url: string, uploadId: UploadId, caseRevision: number): Promise<EvidenceId> {
  // The path is not a typed route here: it was checked against the work item's own id.
  const made = await call(liveApi.POST(url as never, { body: { kind: 'pdf_copy', upload_id: uploadId, case_revision: caseRevision } } as never));
  return (made as { evidence_id: number }).evidence_id as EvidenceId;
}

/** GET {proofs_url}: what is already attached. */
export async function readProofs(url: string): Promise<Proof[]> {
  const read = await call(liveApi.GET(url as never, {} as never));
  return (read as { items: Proof[] }).items;
}

/** GET {delivery_observation_url}: the recorded observations (the newest 25). */
export async function readObservations(url: string): Promise<Observation[]> {
  const read = await call(liveApi.GET(url as never, {} as never));
  return (read as { items: Observation[] }).items;
}

/** The listed observation that is the one just sent (same effect, outcome, proof and reason), or null. */
export function findObservation(items: Observation[], sent: { effect: Effect; outcome: Outcome; proof_id: number; reason: string }): Observation | null {
  return (
    items.find((o) => o.effect.job_id === sent.effect.job_id && o.effect.job_type === sent.effect.job_type && o.outcome === sent.outcome && o.proof_id === sent.proof_id && o.reason === sent.reason) ?? null
  );
}

/** The proof of the file just sent, when the list holds it (same sha256, else same name). */
export function findProof(items: Proof[], file: { sha256: string; name: string }): Proof | null {
  return items.find((p) => p.kind === 'pdf_copy' && (p.sha256 !== null ? p.sha256 === file.sha256 : p.name === file.name)) ?? null;
}
