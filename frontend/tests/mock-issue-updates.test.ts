import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { describe, expect, it } from 'vitest';

// @ts-expect-error plain ESM module without type declarations
import { issueUpdatesLive, resetIssueUpdates } from '../mock/issue-updates-live.mjs';
import { assignCommand, emptyOwner, emptyUpdate, issueFollowupCommands, respondCommand, ownerInputs, replyCommand, replyInputs, updateInputs } from '@/features/issue-followup/issueFollowupCommands';
import type { Readback } from '@/features/issue-followup/model';

// F-111B: the mock's reads and answers, and the bodies the page builds, against the live contract (1.26.0).
type Op = { requestBody?: { content: { 'application/json': { schema: object } } }; responses: Record<string, { content?: { 'application/json': { schema: object } } }> };
const contract = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, Op>> };
const ajv = new Ajv2020({ allErrors: true, strict: true, allowUnionTypes: true });
addFormats(ajv);
const res = (path: string, method: string, status: string) => ajv.compile(contract.paths[path][method].responses[status].content!['application/json'].schema);
const req = (path: string, method = 'post') => ajv.compile(contract.paths[path][method].requestBody!.content['application/json'].schema);

const call = (method: string, path: string, body?: unknown, scenario?: string) =>
  issueUpdatesLive({ method, url: new URL(path, 'http://m.local'), scenario, csrfOk: true, persona: 'pmo_lead', rawBytes: Buffer.from(JSON.stringify(body ?? {})) }) as [number, Record<string, unknown>];
const caseOf = (id: number) => `00000000-0000-4000-8000-00000000${id}`;
function readback(id: number): Readback {
  const followup = call('get', `/api/v1/work/${id}/issue-followup`)[1] as never as Readback['followup'];
  const base = `/api/v1/projects/${caseOf(id)}/issues/${followup.issue.id}`;
  return { followup, workState: 'waiting', detail: call('get', base)[1] as never, messages: call('get', `${base}/messages`)[1] as never };
}
const ctx = (id: number) => ({ workId: id, caseId: caseOf(id), revision: 3 });
const P = { followup: '/api/v1/work/{work_id}/issue-followup', messages: '/api/v1/projects/{case_id}/issues/{issue_id}/messages', register: '/api/v1/projects/{case_id}/issues', replies: '/api/v1/projects/{case_id}/issues/{issue_id}/team-replies', assign: '/api/v1/projects/{case_id}/issues/{issue_id}/assignment' };

describe('the reads are the live shape', () => {
  it.each([7901, 7902, 7903, 7904, 7905, 7906, 7907, 7908, 7909, 7910])('work %i', (id) => {
    resetIssueUpdates();
    const work = res('/api/v1/work/{work_id}', 'get', '200');
    const [, w] = call('get', `/api/v1/work/${id}`);
    expect(work(w), ajv.errorsText(work.errors)).toBe(true);
    const f = res(P.followup, 'get', '200');
    const [, fu] = call('get', `/api/v1/work/${id}/issue-followup`);
    expect(f(fu), ajv.errorsText(f.errors)).toBe(true);
    const m = res(P.messages, 'get', '200');
    const [, msgs] = call('get', `/api/v1/projects/${caseOf(id)}/issues/${(fu as { issue: { id: number } }).issue.id}/messages`);
    expect(m(msgs), ajv.errorsText(m.errors)).toBe(true);
    const reg = res(P.register, 'get', '200');
    const [, r] = call('get', `/api/v1/projects/${caseOf(id)}/issues`);
    expect(reg(r), ajv.errorsText(reg.errors)).toBe(true);
  });
});

describe('the bodies the page builds are valid and accepted, and the re-read shows the change', () => {
  it('7901 update', () => {
    resetIssueUpdates();
    const r = readback(7901);
    const c = respondCommand(r, ctx(7901))!;
    const body = c.body(updateInputs({ ...emptyUpdate('Test the third model'), operation: 'progress', note: 'n', proof: '41' }, false));
    const v = req('/api/v1/work/{work_id}/issue-followup');
    expect(v(body), ajv.errorsText(v.errors)).toBe(true);
    expect(call('post', c.url, body)[0]).toBe(200);
    expect(call('post', c.url, body)[0]).toBe(409);
    expect(readback(7901).followup.next_action).toBe('Test the third model');
  });
  it('7902 reply', () => {
    resetIssueUpdates();
    const c = replyCommand(readback(7902), ctx(7902))!;
    const body = c.body(replyInputs({ ...emptyUpdate('x'), operation: 'start', note: 'n', proof: '41', party: 'p', channel: 'email', sourceRef: 's' }));
    const v = req(P.replies);
    expect(v(body), ajv.errorsText(v.errors)).toBe(true);
    expect(call('post', c.url, body)[0]).toBe(201);
  });
  it('7903 set an owner', () => {
    resetIssueUpdates();
    const reg = call('get', `/api/v1/projects/${caseOf(7903)}/issues`)[1] as { case_revision: number };
    const c = assignCommand(readback(7903), ctx(7903), reg)!;
    const body = c.body(ownerInputs({ ...emptyOwner(), owner: '4' }));
    expect(body).not.toHaveProperty('evidence_id');
    expect(call('post', c.url, body)[0]).toBe(201);
    expect(readback(7903).followup.team.label).toBe('Ada Okafor');
  });
  it('7911 serves the assignment lists; a team and role from them are accepted, others refused; 7903 serves none', () => {
    resetIssueUpdates();
    expect(readback(7903).followup.assignment).toBeUndefined();
    expect(readback(7911).followup.assignment).toEqual({ teams: [{ key: 'engineering', label: 'Engineering' }, { key: 'vendor-support', label: 'Vendor support' }], recorder_roles: ['PM', 'Engineering Lead'] });
    const reg = call('get', `/api/v1/projects/${caseOf(7911)}/issues`)[1] as { case_revision: number };
    const c = assignCommand(readback(7911), ctx(7911), reg)!;
    const mine = { ...emptyOwner(), owner: '4', reason: 'r', proof: '41', kind: 'team' };
    expect(call('post', c.url, c.body(ownerInputs({ ...mine, team: 'nope', role: 'PM' })))[0]).toBe(422);
    expect(call('post', c.url, c.body(ownerInputs({ ...mine, team: 'engineering', role: 'PM' })))[0]).toBe(201);
    expect(readback(7911).followup.team.label).toBe('Engineering');
  });
  it('7906 release then lookup: no receipt until a read serves one', () => {
    resetIssueUpdates();
    const v = req(P.messages);
    const send = (id: string, inputs: Record<string, unknown>, n = 7906) => {
      const c = issueFollowupCommands(readback(n), ctx(n)).find((x) => x.id === id)!;
      const body = c.body(inputs);
      expect(v(body), ajv.errorsText(v.errors)).toBe(true);
      return call('post', c.url, body);
    };
    expect(send('issue-followup.release', { role: 'PMO Lead', channel: 'email' })[0]).toBe(201);
    const after = readback(7906).messages as { items: { dispatch_id: number; receipt: unknown }[] };
    expect(after.items[0]).toMatchObject({ dispatch_id: 8, receipt: null });
    expect(send('issue-followup.lookup', { role: 'PMO Lead' })[0]).toBe(201);
    expect((readback(7906).messages as { items: { receipt: { delivered: boolean } }[] }).items[0].receipt.delivered).toBe(true);
  });
  it('scenarios: 403 csrf, 409, 422, drop and a status for every route', () => {
    resetIssueUpdates();
    const c = replyCommand(readback(7902), ctx(7902))!;
    const body = c.body(replyInputs({ ...emptyUpdate('x'), operation: 'start', note: 'n', proof: '41', party: 'p', channel: 'email', sourceRef: 's' }));
    expect(call('post', c.url, body, 'w409')[0]).toBe(409);
    expect(call('post', c.url, body, 'w422')[0]).toBe(422);
    expect(call('post', c.url, body, 'wdrop0')[0]).toBe('drop');
    expect(call('get', `/api/v1/work/7902`, undefined, '503')[0]).toBe(503);
    expect(issueUpdatesLive({ method: 'post', url: new URL(c.url, 'http://m.local'), csrfOk: false, persona: 'pmo_lead', rawBytes: Buffer.from('{}') })[1]).toMatchObject({ code: 'csrf_failed' });
  });
});
