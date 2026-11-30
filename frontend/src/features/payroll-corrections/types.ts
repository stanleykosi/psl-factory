// F-109: the shapes of the payroll-correction reads, taken from the live contract (1.24.0). Nothing is added to them here.
import type { paths } from '@/api/live-schema';

type Ok<P extends keyof paths, M extends 'get' | 'post'> = paths[P][M] extends { responses: { 200: infer R } } ? (R extends { content: { 'application/json': infer B } } ? B : never) : never;

export type HrList = Ok<'/api/v1/projects/{case_id}/hr-disclosures', 'get'>;
export type HrDisclosure = Ok<'/api/v1/projects/{case_id}/hr-disclosures/{contract_id}', 'get'>;
export type SnapshotRows = Ok<'/api/v1/projects/{case_id}/hr-disclosures/snapshots/{snapshot_id}/rows', 'get'>;
export type HandoffList = Ok<'/api/v1/projects/{case_id}/department-handoffs', 'get'>;
export type Handoff = Ok<'/api/v1/work/{work_id}/department-handoff', 'get'>;

export type Pending = HrList['pending_corrections'][number];
export type Proof = HrList['proofs']['decide_correction'][number];
export type Correction = HrDisclosure['corrections'][number];
export type Verdict = 'approve' | 'return' | 'reject';

/** A handoff that is waiting for the named Finance reader's confirmation. */
export type Awaiting = { workId: number; title: string; snapshotId: number; revision: number; done: boolean };
