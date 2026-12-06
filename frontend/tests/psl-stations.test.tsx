// @vitest-environment jsdom
// 6 Dec 2026: the top of a work page on PSL's Costing line: PSL's own stations instead of the generic five steps and figures, one
// real next step for the reader with a button to its form, the current station's form first, and the engine's controls in a More menu
// that offers only what fits. Against the live-shaped mock (mock/psl-costing-live.mjs), whose reads are checked against the contract.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { panelFor, pslPageOf } from '@/features/costing/stationPage';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

import { control, queryControl } from './controls';
// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4720', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const reply = (path: string) => pslCostingLive({ method: 'get', url: new URL(path, 'http://m.local'), persona: 'finance_lead' }) as [number, unknown];

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      if (!PSL_COSTING_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
      const [status, body] = pslCostingLive({ method: request.method.toLowerCase(), url, persona: 'finance_lead' }) as [number, unknown];
      return json(status, body);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findByRole('region', { name: 'Stations' });
};
const names = () => [...document.querySelectorAll('.psl-station strong')].map((n) => n.textContent);
const headings = () => [...document.querySelectorAll('h2, h3')].map((h) => h.textContent);

describe('the stations and the next step', () => {
  it('at Scope the PM sees PSL’s stations, the real next step and its button; the generic bar and figures are gone', async () => {
    await open(4720);
    expect(names()).toEqual(['Scope', 'Estimates', 'Costing', 'Price & billing split', 'Approvals', 'SOW', 'SOW review', 'Client signs']);
    expect(document.querySelector('.psl-station--person strong')?.textContent).toBe('Scope');
    expect(document.querySelectorAll('.psl-station--todo')).toHaveLength(7);
    expect(screen.getByText('Ask Tola to propose the scope, then check and confirm it.')).toBeTruthy();
    expect(screen.queryByText('Continue eligible work or wait for the current owner')).toBeNull();
    expect(document.querySelector('.work-facts')).toBeNull();
    expect(screen.queryByText('Agent and team work')).toBeNull();
    expect(screen.getByRole('button', { name: 'Go to the scope' })).toBeTruthy();
  });

  it('the button goes to the form: the scope form takes focus', async () => {
    await open(4720);
    const form = document.getElementById('station-scope') as HTMLElement;
    form.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole('button', { name: 'Go to the scope' }));
    expect(form.scrollIntoView).toHaveBeenCalled();
    expect(document.activeElement && form.contains(document.activeElement)).toBe(true);
  });

  it('at Approvals the approver’s form comes first, then the reference cards', async () => {
    await open(4721);
    expect(document.querySelector('.psl-station--done')).toBeTruthy();
    expect(screen.getByText(/Your approval is needed/)).toBeTruthy();
    const order = headings();
    expect(order.indexOf('Your approval as PMO Lead')).toBeGreaterThan(-1);
    expect(order.indexOf('Your approval as PMO Lead')).toBeLessThan(order.findIndex((h) => /Rates on this project/i.test(h ?? '')));
    expect(document.getElementById('station-approvals')).toBeTruthy();
  });

  it('a reader with no action is told who it waits for, with no button to a form', async () => {
    await open(4722);
    expect(screen.getByText('Waiting for the PMO Lead to approve the price and billing split.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Go to/ })).toBeNull();
    expect(document.querySelector('.psl-station--waiting strong')?.textContent).toBe('Approvals');
  });

  it('the current station’s form leads: at Estimates the estimates form is before the scope form', async () => {
    await open(4723);
    const at = (id: string) => [...document.querySelectorAll('section[id^="station-"]')].map((s) => s.id).indexOf(id);
    expect(at('station-estimates')).toBe(0);
    expect(at('station-scope')).toBeGreaterThan(0);
  });

  it('a page that is not in PSL’s layout keeps the generic top', () => {
    expect(pslPageOf({ psl_layout: false, stations: [], current_station: null, next_step: null })).toBeNull();
    expect(pslPageOf({ psl_layout: true, stations: [], current_station: null, next_step: null })).toBeNull();
    expect(pslPageOf(undefined)).toBeNull();
    const page = pslPageOf(reply('/api/v1/work/4721/sow')[1]);
    expect(page && panelFor(page)).toBe('commercial-decisions');
    const done = pslPageOf({ ...(reply('/api/v1/work/4721/sow')[1] as object), current_station: null });
    expect(done && panelFor(done)).toBeNull();
  });
});

describe('the More menu', () => {
  it('holds Cancel and the background controls, not draws them as buttons; Cancel keeps its confirm', async () => {
    await open(4720);
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Pause background work' })).toBeNull();
    fireEvent.click(control('Cancel'));
    const dialog = await screen.findByRole('alertdialog', { name: 'Cancel this work?' });
    expect(within(dialog).getByRole('button', { name: 'Cancel this work' })).toBeTruthy();
  });

  it('while background work runs it offers Pause (and Cancel), not Resume or Continue', async () => {
    await open(4720);
    expect(control('Pause background work')).toBeTruthy();
    expect(queryControl('Continue background work')).toBeNull();
    expect(queryControl('Resume')).toBeNull();
  });

  it('while it is paused it offers Resume and Continue, not Pause', async () => {
    await open(4723);
    expect(control('Continue background work')).toBeTruthy();
    expect(queryControl('Resume')).toBeTruthy();
    await waitFor(() => expect(queryControl('Pause background work')).toBeNull());
  });
});

describe('the mock and the contract agree', () => {
  const spec = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, object>> };
  const ajv = new Ajv2020({ allErrors: true, strict: false });
  addFormats(ajv);
  ajv.addSchema({ $id: 'spec', ...spec });
  const schemaOf = (path: string) => `spec#/paths/${path.replaceAll('/', '~1')}/get/responses/200/content/application~1json/schema`;
  it.each([
    ['/api/v1/work/{work_id}', ''],
    ['/api/v1/work/{work_id}/sow', '/sow'],
    ['/api/v1/work/{work_id}/commercial-decisions', '/commercial-decisions'],
    ['/api/v1/work/{work_id}/project-rates', '/project-rates'],
    ['/api/v1/work/{work_id}/proposal-discount', '/proposal-discount'],
  ])('%s', (path, part) => {
    for (const id of [4720, 4721, 4722, 4723]) {
      const [status, body] = reply(`/api/v1/work/${id}${part}`);
      expect(status).toBe(200);
      const validate = ajv.getSchema(schemaOf(path))!;
      expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
    }
  });
});
