// Line 9: the one-step escalation start asks for the issue, where it goes and why; the project, request id and revision are the page's.
import { describe, expect, it } from 'vitest';

import { ESCALATION_KEY, isEscalation, pmoEscalation } from '@/features/start-work/lines/pmoEscalation';

const ctx = { caseId: 'case-1', caseRevision: 7, idempotencyKey: 'key-1' } as never;

describe('pmoEscalation start', () => {
  it('names each missing answer in plain words', () => {
    expect(pmoEscalation.key).toBe(ESCALATION_KEY);
    expect(pmoEscalation.missing({}, ctx).map((m) => m.label)).toEqual(['From issue', 'Escalate to', 'Why this is being escalated']);
    expect(pmoEscalation.missing({ issue_id: '4', to: 'client', reason: '   ' }, ctx).map((m) => m.label)).toEqual(['Why this is being escalated']);
    expect(pmoEscalation.missing({ issue_id: '4', to: 'internal', reason: 'Late.' }, ctx)).toEqual([]);
  });

  it('builds the one-step body from the page, never from typed project facts', () => {
    const prepared = pmoEscalation.buildBody({ issue_id: '4', to: 'client', reason: ' The client has gone quiet. ' }, ctx);
    expect(isEscalation(prepared)).toBe(true);
    expect(prepared).toEqual({
      caseId: 'case-1',
      escalation: { case_revision: 7, request_id: 'key-1', issue_id: 4, to: 'client', reason: 'The client has gone quiet.', background: true },
    });
    expect((pmoEscalation.buildBody({ issue_id: '4', to: 'anywhere', reason: 'x' }, ctx) as { escalation: { to: string } }).escalation.to).toBe('internal');
  });
});
