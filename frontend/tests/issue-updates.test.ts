import { describe, expect, it } from 'vitest';

// @ts-expect-error plain ESM module without type declarations
import { issueUpdatesLive } from '../mock/issue-updates-live.mjs';
import {
  assignCommand, attestHeld, OWNER_REASON, confirmation, controls, editHeld, emptyAttest, emptyOwner, emptyUpdate, IDS, issueFollowupCommands, ownerHeld, ownerInputs, releaseHeld, replyCommand, replyInputs, respondCommand, reviewHeld, updateHeld, updateInputs, NO_VERSION,
} from '@/features/issue-followup/issueFollowupCommands';
import { messageSteps } from '@/features/issue-followup/messageSteps';
import type { Readback } from '@/features/issue-followup/model';

// F-111B: descriptors, the visibility table, step derivation, form rules and the re-read confirmations, on the mock's live shapes.
const get = (path: string) => issueUpdatesLive({ method: 'get', url: new URL(path, 'http://m.local'), persona: 'pmo_lead' })[1];
function readback(id: number): Readback {
  const work = get(`/api/v1/work/${id}`);
  const followup = get(`/api/v1/work/${id}/issue-followup`);
  const base = `/api/v1/projects/${work.case_id}/issues/${followup.issue.id}`;
  return { followup, workState: work.state, detail: get(base), messages: get(`${base}/messages`) };
}
const ctx = (id: number, caseId?: string) => ({ workId: id, caseId: caseId ?? get(`/api/v1/work/${id}`).case_id, revision: 3 });
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const none = (o: Record<string, unknown>) => expect(Object.keys(o).filter((k) => /revision|key|case|issue|task_id|assignment/.test(k))).toEqual([]);

describe('which control is drawn', () => {
  it.each([
    [7901, { update: true, reply: false, assign: true, message: true }],
    [7902, { update: false, reply: true, assign: true, message: true }],
    [7903, { update: false, reply: false, assign: true, message: true }],
    [7909, { update: false, reply: false, assign: false, message: false }],
  ])('work %i', (id, want) => expect(controls(readback(id))).toEqual(want));

  it('a Resolved issue has no write control, and a failed messages read hides Message owner', () => {
    const r = readback(7901);
    const done = { ...r, followup: { ...r.followup, issue: { ...r.followup.issue, status: 'Resolved' as const } } };
    expect(controls(done)).toEqual({ update: false, reply: false, assign: false, message: false });
    expect(controls({ ...r, messages: { error: new Error('x') as never } }).message).toBe(false);
  });
});

describe('update and reply bodies', () => {
  it('7901: an internal owner update carries the tokens and task, team_reply null, and no key', () => {
    const r = readback(7901);
    const c = respondCommand(r, ctx(7901))!;
    const form = { ...emptyUpdate('Test the third model'), operation: 'progress', note: ' Fix verified ', proof: '41' };
    const body = c.body(updateInputs(form, false));
    expect(body).toEqual({ action: 'respond', operation: 'progress', note: 'Fix verified', next_action: 'Test the third model', evidence_id: 41, task_id: 88, task_revision: 3, expected_revision: 3, case_revision: 57, team_reply: null });
    expect(c.url).toBe('/api/v1/work/7901/issue-followup');
    expect(c.disabledReason).toBeUndefined();
  });

  it('7910: a team owner update carries team_reply with the assignment, one uuid and a null time when blank', () => {
    const c = respondCommand(readback(7910), ctx(7910))!;
    const form = { ...emptyUpdate('x'), operation: 'start', note: 'n', proof: '41', party: 'Ife', channel: 'email', sourceRef: 'mail 12' };
    const a = c.body(updateInputs(form, true));
    const b = c.body(updateInputs(form, true));
    expect(a.team_reply).toEqual({ assignment_id: 7, operation_key: c.idempotency.value, party: 'Ife', channel: 'email', responded_at: null, source_ref: 'mail 12' });
    expect((a.team_reply as { operation_key: string }).operation_key).toMatch(uuid);
    expect(b).toEqual(a);
    expect(a).not.toHaveProperty('operation_key');
  });

  it('7902: the reply goes to team-replies with a uuid, assignment 7 and the case and issue of the loaded item; never when a task exists', () => {
    const r = readback(7902);
    const c = replyCommand(r, ctx(7902))!;
    const form = { ...emptyUpdate('x'), operation: 'progress', note: 'n', proof: '42', party: 'Ife', channel: 'phone', respondedAt: '2026-11-26T10:00', sourceRef: 'call' };
    const body = c.body(replyInputs(form));
    expect(c.url).toBe(`/api/v1/projects/${r.followup && get('/api/v1/work/7902').case_id}/issues/${r.followup.issue.id}/team-replies`);
    expect(body).toMatchObject({ case_revision: 57, state_id: r.followup.issue.state_id, assignment_id: 7, operation_key: c.idempotency.value, channel: 'phone', responded_at: '2026-11-26T10:00:00+01:00', fix_id: null, root_cause_id: null, resolution_role: null });
    expect(body).not.toHaveProperty('action');
    expect(replyCommand(readback(7901), ctx(7901))).toBeNull();
    expect(respondCommand(readback(7902), ctx(7902))).toBeNull();
  });

  it('the URL follows the loaded case id, and no input holds a revision or key', () => {
    const c = replyCommand(readback(7902), ctx(7902, '00000000-0000-4000-8000-000000009999'))!;
    expect(c.url).toContain('/projects/00000000-0000-4000-8000-000000009999/');
    const form = { ...emptyUpdate('x'), operation: 'start', note: 'n', proof: '41', party: 'p', channel: 'email', sourceRef: 's' };
    none(replyInputs(form));
    none(updateInputs(form, false));
  });

  it('a missing token or revision holds the command with the reload text', () => {
    const r = readback(7901);
    expect(respondCommand(r, { ...ctx(7901), revision: null })!.disabledReason).toBe(NO_VERSION);
    expect(respondCommand({ ...r, followup: { ...r.followup, response_task: { id: 88, revision: null as never } } }, ctx(7901))!.disabledReason).toBe(NO_VERSION);
    expect(assignCommand(readback(7903), ctx(7903), null)!.disabledReason).toBe(NO_VERSION);
  });
});

describe('set an owner', () => {
  it('sends the register read’s revision, an internal mode and the work id, with no external team', () => {
    const r = readback(7903);
    const reg = get(`/api/v1/projects/${get('/api/v1/work/7903').case_id}/issues`);
    const c = assignCommand(r, ctx(7903), reg)!;
    // no proof and no typed reason: the issue's own record is the source (API 1.102.0)
    expect(c.body(ownerInputs({ ...emptyOwner(), owner: '4' }))).toEqual({
      recorder_id: 4, reason: OWNER_REASON, case_revision: 57, state_id: r.followup.issue.state_id, mode: 'internal', team_key: '', recorder_role: '', work_id: 7903, source_id: r.followup.source_id,
    });
    expect(c.disabledReason).toBeUndefined();
  });
  it('with the lists served: held until who owns it is chosen, and for a team the team and the role; the body carries them, never empties', () => {
    const lists = { teams: [{ key: 'engineering', label: 'Engineering' }], recorder_roles: ['PM' as const] };
    const base = { ...emptyOwner(), owner: '4', reason: 'r', proof: '41' };
    expect(ownerHeld(base, 2, 3, lists)).toBe('Choose who owns it.');
    expect(ownerHeld({ ...base, kind: 'team' }, 2, 3, lists)).toBe('Choose the team.');
    expect(ownerHeld({ ...base, kind: 'team', team: 'engineering' }, 2, 3, lists)).toBe('Choose the role they record as.');
    expect(ownerHeld({ ...base, kind: 'team', team: 'other', role: 'PM' }, 2, 3, lists)).toBe('Choose the team.');
    expect(ownerHeld({ ...base, kind: 'team', team: 'engineering', role: 'PM' }, 2, 3, lists)).toBeNull();
    expect(ownerHeld({ ...base, kind: 'person' }, 2, 3, lists)).toBeNull();
    expect(ownerInputs({ ...base, kind: 'team', team: 'engineering', role: 'PM' })).toMatchObject({ mode: 'team', team_key: 'engineering', recorder_role: 'PM', recorder_id: 4 });
    expect(ownerInputs({ ...base, kind: 'person', team: 'engineering', role: 'PM' })).toMatchObject({ mode: 'internal', team_key: '', recorder_role: '' });
  });
  it('a person needs no proof and no reason; an external team still does', () => {
    expect(ownerHeld({ ...emptyOwner(), reason: 'r', proof: '41' }, 0, 3)).toBe('No one can be chosen.');
    expect(ownerHeld({ ...emptyOwner() }, 2, 0)).toBe('Choose who will own this issue.');
    expect(ownerHeld({ ...emptyOwner(), owner: '4' }, 2, 0)).toBeNull();
    expect(ownerInputs({ ...emptyOwner(), owner: '4', proof: '41', reason: 'typed' })).not.toHaveProperty('evidence_id');
    const team = { ...emptyOwner(), owner: '4', kind: 'team', team: 'engineering', role: 'PM' };
    const lists = { teams: [{ key: 'engineering', label: 'Engineering' }], recorder_roles: ['PM' as const] };
    expect(ownerHeld({ ...team, reason: 'r' }, 2, 3, lists)).toBe('Choose a proof.');
    expect(ownerHeld({ ...team, reason: 'r' }, 2, 0, lists)).toBe('No proof is available to attach.');
    expect(ownerHeld({ ...team, proof: '41' }, 2, 3, lists)).toBe('Say why.');
    expect(ownerHeld({ ...team, reason: 'r', proof: '41' }, 2, 3, lists)).toBeNull();
    expect(ownerInputs({ ...team, reason: 'r', proof: '41' })).toMatchObject({ evidence_id: 41, reason: 'r' });
  });
});

describe('message steps follow the structure, never the status text', () => {
  const steps = (id: number) => messageSteps(readback(id).messages as never).steps;
  it.each([
    [7904, ['prepare']],
    [7905, ['edit', 'review']],
    [7906, ['release']],
    [7907, ['check', 'manual', 'cancel']],
    [7908, ['prepare']],
  ])('work %i', (id, want) => expect(steps(id)).toEqual(want));

  it('a returned draft offers Edit only; the newest item (first) is the current one', () => {
    const m = readback(7905).messages as never as { items: Record<string, unknown>[] };
    expect(messageSteps({ items: [{ ...m.items[0], review_id: 3, verdict: 'return' }] } as never).steps).toEqual(['edit']);
    expect(messageSteps({ items: [{ ...m.items[0], review_id: 3, verdict: 'approve', dispatch_id: 8, receipt: null, status: 'zzz' }, { ...m.items[0], receipt: { id: 1 } }] } as never).steps).toEqual(['check', 'manual', 'cancel']);
  });

  it('the descriptors exist only for the offered steps and carry the messages read’s revision', () => {
    const ids = (id: number) => issueFollowupCommands(readback(id), ctx(id)).map((c) => c.id);
    expect(ids(7904)).toEqual([IDS.prepare]);
    expect(ids(7906)).toEqual([IDS.release]);
    expect(ids(7907)).toEqual([IDS.lookup, IDS.beginManual, IDS.attest, IDS.cancel]);
    expect(ids(7909)).toEqual([]);
    const release = issueFollowupCommands(readback(7906), ctx(7906))[0];
    expect(release.body({ role: 'PMO Lead', channel: 'email' })).toEqual({ action: 'release', case_revision: 57, review_id: 3, role: 'PMO Lead', channel: 'email', not_before: null });
    const prepare = issueFollowupCommands(readback(7904), ctx(7904))[0].body({ kind: 'request' });
    expect(prepare).toMatchObject({ action: 'prepare', kind: 'request', case_revision: 57 });
    expect(prepare.operation_key).toMatch(uuid);
  });
});

describe('form rules', () => {
  const ok = { ...emptyUpdate('next'), operation: 'start', note: 'n', proof: '41' };
  it('names the first thing missing and enforces the limits', () => {
    expect(updateHeld(emptyUpdate('x'), false)).toBe('Choose the type of update.');
    expect(updateHeld({ ...ok, note: ' ' }, false)).toBe('Write the update.');
    expect(updateHeld({ ...ok, note: 'x'.repeat(2001) }, false)).toMatch(/over 2000/);
    expect(updateHeld({ ...ok, nextAction: '' }, false)).toBe('Write the next action.');
    expect(updateHeld({ ...ok, proof: '' }, false)).toBeNull();
    expect(updateHeld({ ...ok, proof: '', party: 'p', channel: 'email', sourceRef: 's' }, true)).toBe('Choose a proof.');
    expect(updateHeld(ok, false)).toBeNull();
    expect(updateHeld(ok, true)).toBe('Say who replied.');
    expect(updateInputs({ ...ok, proof: '' }, false)).not.toHaveProperty('evidence_id');
    expect(updateInputs(ok, false)).toHaveProperty('evidence_id', 41);
    expect(updateHeld({ ...ok, party: 'p' }, true)).toBe('Choose how they replied.');
    expect(updateHeld({ ...ok, party: 'p', channel: 'email' }, true)).toBe('Add the source reference.');
    expect(updateHeld({ ...ok, party: 'p', channel: 'email', sourceRef: 's' }, true)).toBeNull();
  });
  it('messages: role, channel, proof, reason and the 3000 limit', () => {
    expect(releaseHeld('', 'email')).toBe('Choose who you are acting as.');
    expect(releaseHeld('PMO Lead', '')).toBe('Choose how to send it.');
    expect(releaseHeld('PMO Lead', 'meeting')).toBe('Choose how to send it.');
    expect(releaseHeld('PMO Lead', 'email')).toBeNull();
    expect(reviewHeld('PMO Lead', '', 'r', 2)).toBe('Choose a proof.');
    expect(reviewHeld('PMO Lead', '51', 'r', 0)).toBe('No proof is available to attach.');
    expect(editHeld('x'.repeat(3001), '51', 'r', 2)).toMatch(/over 3000/);
    expect(attestHeld('PMO Lead', { ...emptyAttest(), proof: '51', reference: 'r' }, 2)).toBe('Say whether it was delivered.');
    expect(attestHeld('PMO Lead', { ...emptyAttest(), proof: '51', reference: 'r', delivered: 'no' }, 2)).toBeNull();
  });
});

describe('what is said after a press comes from the re-read', () => {
  it('Delivered only when a receipt says so; no receipt is said as such', () => {
    expect(confirmation('release', readback(7906))).toBe('Sent. Waiting for the receipt');
    expect(confirmation('lookup', readback(7907))).toBe('No receipt yet');
    expect(confirmation('lookup', readback(7908))).toBe('Receipt recorded: delivered');
    expect(confirmation('prepare', readback(7905))).toBe('Draft saved');
    expect(confirmation('update', readback(7901))).toMatch(/^Update recorded\. The issue is In Progress\. Next: /);
    expect(confirmation('assign', readback(7903))).toMatch(/still shows no owner/);
  });
});
