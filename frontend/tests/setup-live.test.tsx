// @vitest-environment jsdom
// F-74: the pure rules of Setup on the live contract (status words, the not-set count, the company-to-workspace choice, the scopes paging,
// the draft body, own-site links) and the proof sequence, with the network stubbed.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { DelegationItem, OrganisationPolicy, RuleItem, Workspace } from '@/features/setup/api';
import { draftBody, endOfDay, personName, startOfDay, statusWord } from '@/features/setup/delegation';
import { useProof } from '@/features/setup/ProofFields';
import { areaRoute, inArea, notSetCount, ownPage, roleNames, stateWord, statusText } from '@/features/setup/rules';
import { loadScopes, MAX_SCOPE_PAGES, resolveCompany, resolveHome, resolveWorkspace, type ScopeData } from '@/features/setup/scope';
import { kindWord, ownDownload, updatedText } from '@/features/setup/templates';

const rule = (status: string, patch: Partial<RuleItem> = {}): RuleItem => ({ label: 'Rule', area: 'Finance', component: status, status, version: null, value: null, details: [], roles: [], url: null, ...patch });
const workspace = (case_id: string, patch: Partial<Workspace> = {}): Workspace => ({ case_id, organisation: 'PSL Nigeria', name: case_id, revision: 1, can_configure: true, rules_url: '', policy_scopes_url: '', ...patch });
const policy = (organisation: string, case_id: string): OrganisationPolicy => ({ organisation, component: 'D05', case_id, configuration_id: 1, scope_id: 2, policy_scopes_url: '' });
const scopes = (patch: Partial<ScopeData> = {}): ScopeData => ({ organisations: ['PSL Nigeria'], workspaces: [workspace('a'), workspace('b', { can_configure: false })], policies: [policy('PSL Nigeria', 'a')], limited: false, ...patch });

describe('the rule rows', () => {
  it('say where every row stands, and never read unknown as set', () => {
    expect(statusText('ACTIVE')).toBe('Active');
    expect(statusText('MISSING')).toBe('Not set');
    expect(statusText('INVALID')).toBe('Not valid');
    expect(statusText('UNKNOWN')).toBe('Can’t be read');
    expect(statusText('UNAVAILABLE')).toBe('Only its department reads it');
    expect(statusText('SOMETHING_NEW')).toBe('Can’t be read');
  });

  it('count only MISSING as not set', () => {
    const items = ['ACTIVE', 'MISSING', 'MISSING', 'UNKNOWN', 'UNAVAILABLE', 'INVALID'].map((s) => rule(s));
    expect(notSetCount(items)).toBe(2);
    expect(notSetCount([])).toBe(0);
  });

  it('filter by area and turn role keys into names, leaving an unmatched key as returned', () => {
    const items = [rule('ACTIVE', { area: 'Finance' }), rule('ACTIVE', { area: 'Delivery' }), rule('ACTIVE', { area: 'All lines' })];
    expect(inArea(items, 'finance').map((r) => r.area)).toEqual(['Finance']);
    expect(inArea(items, 'delivery').map((r) => r.area)).toEqual(['Delivery']);
    expect(roleNames(['finance_lead', 'mystery'], new Map([['finance_lead', 'Finance Lead']]))).toEqual(['Finance Lead', 'mystery']);
    expect(areaRoute('Finance')).toBe('/setup/rules/finance');
    expect(areaRoute('All lines')).toBeUndefined();
  });

  it('use plain words for a version state', () => {
    expect(['draft', 'validated', 'active', 'revoked', 'superseded'].map((s) => stateWord(s as never))).toEqual(['Draft', 'Reviewed', 'In force', 'Withdrawn', 'Replaced']);
  });
});

describe('the delegation rows', () => {
  it('map the status and never invent a name', () => {
    expect((['scheduled', 'current_window', 'expired'] as DelegationItem['status'][]).map(statusWord)).toEqual(['Upcoming', 'Active', 'Ended']);
    expect(personName(null)).toBe('Person not listed');
    expect(personName('Ada Okafor')).toBe('Ada Okafor');
  });

  it('build the draft: effective is the start in Lagos, a blank reason is left out', () => {
    const entries = { role: 'Finance lead', principal: 11, delegate: 12, starts: '2026-12-01', ends: '2026-12-03', reason: '  ', evidence: 41 };
    const body = draftBody(entries, { revision: 12, source: null, key: 'k' });
    expect(body).toEqual({ revision: 12, source_configuration: null, submission_key: 'k', role: 'Finance lead', principal: 11, delegate: 12, starts: startOfDay('2026-12-01'), ends: endOfDay('2026-12-03'), effective: '2026-12-01T00:00:00+01:00', evidence: 41 });
    expect(draftBody({ ...entries, reason: ' Leave cover ' }, { revision: 12, source: 600, key: 'k' })).toMatchObject({ reason: 'Leave cover', source_configuration: 600 });
  });
});

describe('the company and its authority workspace', () => {
  it('takes the first company when none, or an unknown one, is asked for', () => {
    expect(resolveCompany(scopes(), null)?.company).toBe('PSL Nigeria');
    expect(resolveCompany(scopes({ organisations: ['A', 'B'] }), 'Nope')?.company).toBe('A');
    expect(resolveCompany(scopes({ organisations: ['A', 'B'] }), 'B')?.company).toBe('B');
    expect(resolveCompany(scopes({ organisations: [] }), null)).toBeUndefined();
  });

  it('reads through the case of the company’s own policies, the first when they differ', () => {
    const data = scopes({ organisations: ['A', 'B'], workspaces: [workspace('x'), workspace('y')], policies: [policy('B', 'y'), policy('B', 'x'), policy('A', 'x')] });
    expect(resolveCompany(data, 'A')).toEqual({ company: 'A', caseId: 'x', canConfigure: true });
    expect(resolveCompany(data, 'B')?.caseId).toBe('y');
  });

  it('a new company with no published organisation rule reads through its home workspace', () => {
    const data = scopes({ organisations: ['psl'], workspaces: [workspace('home')], policies: [], homes: [{ organisation: 'psl', case_id: 'home' }] });
    expect(resolveCompany(data, 'psl')).toEqual({ company: 'psl', caseId: 'home', canConfigure: true });
    expect(resolveCompany(scopes({ organisations: ['psl'], policies: [] }), 'psl')?.caseId).toBeUndefined();
  });

  it('the organisation’s templates are read once, through its home workspace, whoever the person is (5 Dec 2026)', () => {
    const data = scopes({ organisations: [], homes: [{ organisation: 'psl', case_id: 'home' }, { organisation: 'acme', case_id: 'acme-home' }] });
    expect(resolveHome(data, null)).toEqual({ company: 'psl', caseId: 'home' });
    expect(resolveHome(data, 'acme')).toEqual({ company: 'acme', caseId: 'acme-home' });
    expect(resolveHome(data, 'unknown')?.caseId).toBe('home');
    expect(resolveHome(scopes({ homes: [] }), null)).toBeUndefined();
  });

  it('can configure only when the matching workspace says so; not found means no', () => {
    expect(resolveCompany(scopes({ policies: [policy('PSL Nigeria', 'b')] }), null)?.canConfigure).toBe(false);
    expect(resolveCompany(scopes({ policies: [policy('PSL Nigeria', 'elsewhere')] }), null)).toMatchObject({ caseId: 'elsewhere', canConfigure: false });
  });

  it('a company with no policies has no case to read', () => {
    expect(resolveCompany(scopes({ policies: [] }), null)).toEqual({ company: 'PSL Nigeria', caseId: undefined, canConfigure: false });
  });

  it('the workspace choice defaults to the first, and tries one that is not listed', () => {
    expect(resolveWorkspace(scopes(), null)).toEqual({ caseId: 'a', canConfigure: true });
    expect(resolveWorkspace(scopes(), 'b')).toEqual({ caseId: 'b', canConfigure: false });
    expect(resolveWorkspace(scopes(), 'unlisted')).toEqual({ caseId: 'unlisted', canConfigure: false });
    expect(resolveWorkspace(scopes({ workspaces: [] }), null)).toEqual({ caseId: undefined, canConfigure: false });
  });
});

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let calls: { method: string; path: string; query: string; body: string }[];
let answer: (call: (typeof calls)[number]) => Response;
beforeEach(() => {
  calls = [];
  setCsrfToken('token');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const call = { method: request.method, path: url.pathname, query: url.search, body: request.headers.get('content-type')?.includes('json') ? await request.clone().text() : '' };
      calls.push(call);
      return answer(call);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe('reading the scopes', () => {
  const page = (n: number, next: number | null) => ({ organisations: n === 1 ? ['A'] : [], workspaces: [workspace(`w${n}`)], next_page: next, organisation_policies: n === 1 ? [policy('A', 'w1')] : [], organisation_policies_limited: false });

  it('follows next_page and keeps every workspace', async () => {
    answer = (c) => json(200, c.query === '' ? page(1, 2) : c.query === '?page=2' ? page(2, 3) : page(3, null));
    const data = await loadScopes();
    expect(data.workspaces.map((w) => w.case_id)).toEqual(['w1', 'w2', 'w3']);
    expect(calls.map((c) => c.query)).toEqual(['', '?page=2', '?page=3']);
    expect(data.organisations).toEqual(['A']);
  });

  it('stops after ten pages', async () => {
    answer = (c) => json(200, page(1, Number(new URLSearchParams(c.query).get('page') ?? 1) + 1));
    await loadScopes();
    expect(calls).toHaveLength(MAX_SCOPE_PAGES);
  });

  it('keeps what it read when a later page fails, and fails when the first does', async () => {
    answer = (c) => (c.query === '' ? json(200, page(1, 2)) : json(500, { code: 'server_error', message: 'x' }));
    expect((await loadScopes()).workspaces).toHaveLength(1);
    answer = () => json(500, { code: 'server_error', message: 'x' });
    await expect(loadScopes()).rejects.toMatchObject({ kind: 'server' });
  });
});

describe('the proof sequence', () => {
  const pdf = new File(['%PDF-1.4'], 'decision.pdf', { type: 'application/pdf' });
  const proofAnswer = (c: (typeof calls)[number]) => (c.path.endsWith('/files') ? json(200, { upload_id: 7, name: 'decision.pdf', size: 8, sha256: 'a'.repeat(64), download_url: '/x' }) : json(201, { id: 41, revision: 12 }));

  async function attached(existing: { id: number; label: string }[] = []) {
    const hook = renderHook(() => useProof('case-1', existing));
    return hook;
  }

  it('uploads the file, then records it as checked, and gives the evidence id and the new revision', async () => {
    answer = proofAnswer;
    const { result } = await attached();
    act(() => {
      result.current.fields.onChoice('new');
      result.current.fields.onFile(pdf);
      result.current.fields.onReference(' MD-1 ');
      result.current.fields.onChecked(true);
    });
    const revisions: number[] = [];
    let evidence = 0;
    expect(result.current.check()).toBe(true);
    await act(async () => {
      evidence = await result.current.attach(11, (r) => revisions.push(r));
    });
    expect(evidence).toBe(41);
    expect(revisions).toEqual([12]);
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/v1/cases/case-1/files', 'POST /api/v1/setup/case-1/decision-proofs']);
    expect(JSON.parse(calls[1].body)).toEqual({ revision: 11, upload_id: 7, checked: true, decision_reference: 'MD-1' });
    // the save after it is sent again: nothing is uploaded or recorded a second time
    await act(async () => {
      expect(await result.current.attach(12, () => undefined)).toBe(41);
    });
    expect(calls).toHaveLength(2);
  });

  it('does not upload the file again when only the recording failed', async () => {
    let record = 0;
    answer = (c) => (c.path.endsWith('/files') ? proofAnswer(c) : ++record === 1 ? json(500, { code: 'server_error', message: 'x' }) : proofAnswer(c));
    const { result } = await attached();
    act(() => {
      result.current.fields.onChoice('new');
      result.current.fields.onFile(pdf);
      result.current.fields.onReference('MD-1');
      result.current.fields.onChecked(true);
    });
    await act(async () => {
      await expect(result.current.attach(11, () => undefined)).rejects.toMatchObject({ kind: 'server' });
    });
    await act(async () => {
      expect(await result.current.attach(11, () => undefined)).toBe(41);
    });
    expect(calls.filter((c) => c.path.endsWith('/files'))).toHaveLength(1);
    expect(calls.filter((c) => c.path.endsWith('/decision-proofs'))).toHaveLength(2);
  });

  it('sends nothing for a proof already recorded, and asks for the tick, the file and the reference otherwise', async () => {
    answer = proofAnswer;
    const { result } = await attached([{ id: 41, label: 'Recorded decision 41' }]);
    const check = () => {
      let ok = false;
      act(() => {
        ok = result.current.check();
      });
      return ok;
    };
    expect(check()).toBe(false);
    expect(result.current.fields.problems.choice).toBe('Choose a proof.');
    act(() => result.current.fields.onChoice('41'));
    expect(check()).toBe(true);
    let evidence = 0;
    await act(async () => {
      evidence = await result.current.attach(11, () => undefined);
    });
    expect(evidence).toBe(41);
    expect(calls).toEqual([]);
    act(() => result.current.fields.onChoice('new'));
    expect(check()).toBe(false);
    expect(Object.keys(result.current.fields.problems).sort()).toEqual(['checked', 'file', 'reference']);
    act(() => result.current.fields.onReference('x'.repeat(161)));
    check();
    expect(result.current.fields.problems.reference).toBe('The reference can be up to 160 characters.');
  });
});

describe('links stay on this site', () => {
  const refused = ['//evil.example', '/\\evil.example', '\\\\evil.example', 'https://evil.example', 'HTTP://evil.example', 'http:evil.example', 'javascript:alert(1)', 'JaVaScRiPt:alert(1)', ' //evil.example', '/ /evil', '/\t/evil.example', '/\n/evil.example', '/\r/evil.example', '/\u0000/evil', 'evil.example/path', '', null];
  it.each(refused)('refuses %j', (url) => {
    expect(ownPage(url)).toBeUndefined();
    expect(ownDownload(url)).toBeUndefined();
  });
  it('keeps a plain path on this site', () => {
    expect(ownPage('/setup/costing-rule')).toBe('/setup/costing-rule');
    expect(ownDownload('/api/v1/projects/x/templates/301/download?v=2')).toBe('/api/v1/projects/x/templates/301/download?v=2');
  });
});

describe('the template rows', () => {
  it('say the kind in plain words, and who and when only when known', () => {
    expect(['minutes', 'project_artifact', 'rfp_response', 'sow', 'status_report'].map(kindWord)).toEqual(['Minutes', 'Project artifact', 'RFP response', 'Statement of work', 'Status report']);
    expect(kindWord('board_pack')).toBe('Board pack');
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-01T08:00:00Z') });
    try {
      expect(updatedText({ registered_by: 'Tunde Bello', registered_at: '2026-11-18T08:30:00Z' })).toBe('Updated by Tunde Bello, 18 Nov');
      vi.setSystemTime(new Date('2027-01-01T08:00:00Z'));
      expect(updatedText({ registered_by: 'Tunde Bello', registered_at: '2026-11-18T08:30:00Z' })).toBe('Updated by Tunde Bello, 18 Nov 2026');
    } finally {
      vi.useRealTimers();
    }
    expect(updatedText({ registered_by: 'Tunde Bello', registered_at: null })).toBe('Updated by Tunde Bello');
  });
});

describe('the old Setup writes are gone', () => {
  it('no component under src/features/setup imports a v7 save, upload or the Set a rule panel', () => {
    const dir = join(__dirname, '../src/features/setup');
    const sources = readdirSync(dir).filter((name) => /\.tsx?$/.test(name));
    expect(sources).not.toContain('SetRulePanel.tsx');
    for (const name of sources) {
      const text = readFileSync(join(dir, name), 'utf8');
      expect(text, name).not.toMatch(/\b(saveRule|addDelegation|uploadTemplateVersion|uploadEvidence|SetRulePanel)\b/);
      expect(text, name).not.toMatch(/from '@\/api\/schema'|\bapi\.(GET|PUT|POST)\(/);
    }
  });
});
