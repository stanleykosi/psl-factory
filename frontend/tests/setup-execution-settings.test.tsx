// @vitest-environment jsdom
// Setup, execution settings (6 Dec 2026, D-218): one read-only row per line, with the coordinator, the limits and the
// role each line takes its person from, and no component ids or buttons. The network is stubbed by answers in the live shape.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ageText, ExecutionSettingsPageView } from '@/features/setup/execution/ExecutionSettingsView';
import { SETUP_TABS } from '@/features/setup/SetupFrame';
import { SetupScopeProvider } from '@/features/setup/SetupScope';
import { AppShell } from '@/shell/AppShell';

import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

vi.mock('next/navigation', () => ({
  usePathname: () => '/setup/execution-settings',
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(''),
}));

it('preserves age limits smaller than a whole hour', () => {
  expect(ageText(5400)).toBe('90 minutes');
  expect(ageText(1)).toBe('1 second');
  expect(ageText(1800)).toBe('30 minutes');
});

const me = JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.admin.json'), 'utf8'));
const CASE = '11111111-1111-4111-8111-111111111111';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const scopes = { organisations: ['PSL Nigeria'], organisation_homes: [{ organisation: 'PSL Nigeria', case_id: CASE }], workspaces: [{ case_id: CASE, organisation: 'PSL Nigeria', name: 'PSL organisation', revision: 4, can_configure: true, rules_url: '', policy_scopes_url: '' }],
  organisation_policies: [], organisation_policies_limited: false, next_page: null };
const limits = { max_steps: 60, max_tokens: 20000, tokens_per_call: 100, max_children: 100, max_depth: 1, lease_seconds: 120, max_age_seconds: 2678400 };
const costing = { component: 'OPS.factory_commercial_execution', line: 'commercial/v1', title: 'Costing and commercial submission', in_force: true, version: 1,
  coordinator: 'Governed coordinator', enabled: true, limits, required_evidence: ['requirements'],
  people: [{ field: 'Information resolver', role: 'PM' }, { field: 'Publisher', role: 'PM' }] };
const planning = { ...costing, component: 'OPS.factory_planning_execution', line: 'planning/v1', title: 'Planning and delivery handoff', in_force: false, version: null, people: [] };
const coordination = { component: 'OPS.factory_coordinator', line: null, title: 'Agent coordination (all lines)', in_force: true, version: 1,
  coordinator: 'Governed coordinator', enabled: true, limits: null, required_evidence: [], people: [] };
const read = { organisation: 'psl', editable: false, note: 'Engineering defaults, not PSL business policy.', items: [costing, planning, coordination] };

beforeEach(() => {
  setCsrfToken('token');
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    if (isBellFeed(request)) return bellFeed();
    if (isRoleDashboard(request)) return roleDashboard();
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/setup/scopes') return json(200, scopes);
    if (url.pathname === `/api/v1/setup/${CASE}/execution-settings`) return json(200, read);
    return json(404, { code: 'not_found', message: 'Not found.' });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the execution settings', () => {
  it('is a Setup tab', () => {
    expect(SETUP_TABS.map((t) => t.key)).toContain('execution-settings');
  });

  it('shows each line with its coordinator, limits and people by role, read only and without component ids', async () => {
    render(<AppShell><SetupScopeProvider><ExecutionSettingsPageView /></SetupScopeProvider></AppShell>);
    expect(await screen.findByText('Costing and commercial submission')).toBeTruthy();
    expect(screen.getByText('Information resolver: Project manager; Publisher: Project manager')).toBeTruthy();
    expect(screen.getAllByText('60 steps, up to 100 supporting tasks, evidence up to 31 days old')).toHaveLength(2);
    expect(screen.queryByText(/tokens/i)).toBeNull();
    expect(screen.getByText('No person needed')).toBeTruthy();
    expect(screen.getByText('Whoever the work runs as')).toBeTruthy();
    expect(screen.getByText(/1 of 3 settings are not in force yet/)).toBeTruthy();
    expect(screen.queryByText(/OPS\.factory/)).toBeNull();
    expect(screen.queryByRole('button', { name: /save|edit|put in force/i })).toBeNull();
  });
});
