// F-104: the calls this panel makes outside useWorkCommand. `recordEvidence` is step 1 of recording an observation. The other two
// are the source capture and the line start: no board draws them, so no page here calls them (part 1: functions and tests only).
// Each sends one request and never retries; an error is the ApiError `call` throws.
import { call, csrfHeader, liveApi } from '@/api/client';
import type { LedgerSourceBody, LedgerStartBody, LedgerVerificationBody } from '@/api/types';
import { newIdempotencyKey } from '@/features/start-work/intake';

/** POST incumbent-evidence; resolves to the new evidence id. */
export async function recordEvidence(caseId: string, body: LedgerVerificationBody | LedgerSourceBody): Promise<number> {
  const made = await call(liveApi.POST('/api/v1/projects/{case_id}/incumbent-evidence', { params: { path: { case_id: caseId }, ...csrfHeader }, body }));
  return made.id;
}

export const captureLedgerSource = (caseId: string, caseRevision: number, value: LedgerSourceBody['value']) =>
  recordEvidence(caseId, { kind: 'ledger_source', case_revision: caseRevision, value });

/** POST /work for the ledger line; a new idempotency key for each attempt. */
export async function startLedgerWork(args: { caseId: string; caseRevision: number; evidenceId: number; predecessorId: number | null }) {
  const body: LedgerStartBody = {
    line: 'finance-ledger/v1',
    case_id: args.caseId,
    case_revision: args.caseRevision,
    idempotency_key: newIdempotencyKey(),
    intake: { evidence_id: args.evidenceId, predecessor_id: args.predecessorId },
  };
  return call(liveApi.POST('/api/v1/work', { params: { ...csrfHeader }, body }));
}
