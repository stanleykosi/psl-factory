import { describe, expect, it } from 'vitest';

import { controls } from '@/features/issue-followup/issueFollowupCommands';
import { lineTitle } from '@/features/work-list';

// 10 Dec 2026, live round 3: the named-person owner gets the report form; My work uses the Start menu's plain line names.
const readback = (mode: 'internal' | 'team', canRecord: boolean, task: unknown) =>
  ({ followup: { issue: { status: 'Open' }, team: { mode, can_record: canRecord, assignment_id: 7 }, response_task: task, can_request_update: false, can_report: false }, messages: [] }) as never;

describe('owner report form', () => {
  const task = { id: 1, revision: 1 };
  it('is offered to a named-person owner, who has no team recorder', () => expect(controls(readback('internal', false, task)).update).toBe(true));
  it('is not offered when the server sent no response task', () => expect(controls(readback('internal', false, null)).update).toBe(false));
  it('still needs the recorder for an external team', () => {
    expect(controls(readback('team', false, task)).update).toBe(false);
    expect(controls(readback('team', true, task)).update).toBe(true);
  });
});

describe('My work line names', () => {
  const lines = [
    { key: 'pmo-minutes/v1', title: 'Formal minutes and action handoff' },
    { key: 'pmo-issues/v1', title: 'Issue investigation and owner follow-up' },
  ] as never;
  it('uses the Start menu names', () => {
    expect(lineTitle(lines, 'pmo-minutes/v1')).toBe('Minutes from a meeting');
    expect(lineTitle(lines, 'pmo-issues/v1')).toBe('Log an issue');
  });
  it('shows an unlisted key as received', () => expect(lineTitle(lines, 'x/v1')).toBe('x/v1'));
});
