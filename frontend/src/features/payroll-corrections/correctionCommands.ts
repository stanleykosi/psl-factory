// F-109: the two writes of the payroll-corrections page, described with the shared adapter (F-85). Revision tokens and the key
// are not passed in `inputs`; the key is made once per command, so the same command re-sent after a lost answer carries the same key.
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';

import { decideBlock } from './model';
import type { Correction, HrList, Verdict } from './types';

type ListFacts = Pick<HrList, 'revision' | 'actions' | 'proofs'>;

/** POST hr-disclosures {action: decide_correction}. `revision` is the list read the person is looking at. */
export function decideCommand(caseId: string, list: ListFacts): CommandDescriptor {
  return makeCommand({
    id: 'correction.decide_correction',
    label: 'Record decision',
    url: `/api/v1/projects/${caseId}/hr-disclosures`,
    tokens: { revision: list.revision },
    keyField: 'operation_key',
    disabledReason: decideBlock(list) ?? undefined,
    successStatuses: [200],
  });
}

/** The inputs of a decision: `successor_id` is the matching correction's own, else null. */
export function decideInputs(a: { requestId: number; verdict: Verdict; proofId: number; correction?: Pick<Correction, 'successor_id'> }) {
  return { request_id: a.requestId, verdict: a.verdict, successor_id: a.correction?.successor_id ?? null, evidence_id: a.proofId };
}

/** POST finance-acknowledgement: the body is exactly the handoff's own `{snapshot_id, revision}`; this route has no key, action or proof. */
export function receiveCommand(workId: number, ack: { snapshot_id: number; revision: number }): CommandDescriptor {
  return makeCommand({
    id: 'handoff.finance_acknowledgement',
    label: 'Confirm receipt',
    url: `/api/v1/work/${workId}/department-handoff/finance-acknowledgement`,
    tokens: { revision: ack.revision },
    action: null,
    successStatuses: [200],
  });
}

export const receiveInputs = (ack: { snapshot_id: number }) => ({ snapshot_id: ack.snapshot_id });
