// @vitest-environment jsdom
// 6 Dec 2026 ("Yes, all lines"): every line's work page draws its own stations and one real next step from the tracking read's `line`,
// instead of the generic five steps and the figures strip. Against the live-shaped mock (mock/line-stations-live.mjs), whose reads are
// checked against the contract; a panel's read comes from the weekly report and change request mocks.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { linePageOf } from '@/features/work-item/live/LineStations';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { LINE_STATIONS_PATH, lineStationsLive } from '../mock/line-stations-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { workLive } from '../mock/work-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { CHANGE_PATH, changeLive } from '../mock/change-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4731', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Ada Obi', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const reply = (path: string) => lineStationsLive({ method: 'get', url: new URL(path, 'http://m.local'), persona: 'finance_lead' }) as [number, unknown];

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const method = request.method.toLowerCase();
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      const [status, body] = (LINE_STATIONS_PATH.test(url.pathname)
        ? lineStationsLive({ method, url, persona: 'finance_lead' })
        : CHANGE_PATH.test(url.pathname)
          ? changeLive({ method, url, scenario: undefined, csrfOk: true, persona: 'pmo_lead' })
          : workLive({ method, url, scenario: undefined, csrfOk: true, persona: 'finance_lead' })) as [number, unknown];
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
const texts = () => [...document.querySelectorAll('.psl-station span')].map((n) => n.textContent);

describe('every line’s own stations and next step', () => {
  it('minutes at Confirm: the line’s stations, the reader’s turn and no generic bar or figures', async () => {
    await open(4730);
    expect(names()).toEqual(['Suggest decisions & actions', 'Confirm decisions & actions', 'Draft the minutes', 'Review for the client', 'Publish', 'Verify']);
    expect(document.querySelector('.psl-station--person strong')?.textContent).toBe('Confirm decisions & actions');
    expect(screen.getByText('Confirm the meeting’s decisions and actions.')).toBeTruthy();
    expect(screen.getByText('Your next step.')).toBeTruthy();
    expect(document.querySelector('.work-facts')).toBeNull();
    expect(screen.queryByText('Continue eligible work or wait for the current owner')).toBeNull();
  });

  it('the button goes to the station’s panel: the weekly report review', async () => {
    await open(4731);
    const button = screen.getByRole('button', { name: 'Go to the review' });
    const panel = document.getElementById('station-weekly-report') as HTMLElement;
    expect(panel).toBeTruthy();
    panel.scrollIntoView = vi.fn();
    fireEvent.click(button);
    expect(panel.scrollIntoView).toHaveBeenCalled();
  });

  it('a reader with nothing to do is told who the line waits for, with no button', async () => {
    await open(4732);
    expect(screen.queryByRole('button', { name: /^Go to/ })).toBeNull();
    // 10 Dec 2026: the change line draws the station page (no next-step card); its seven stations are the board's
    expect(screen.getAllByText('Close with signatures').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Decide').length).toBeGreaterThan(0);
  });

  it('stations a path does not take say so, and a finished line says it is done', async () => {
    await open(4733);
    expect(texts()).toEqual(['Done', 'Done', 'Not on this path', 'Not on this path', 'Not on this path', 'Not on this path', 'Not on this path']);
    expect(screen.getByText('Done. Nothing more is needed on this line.')).toBeTruthy();
  });

  it('an agent’s station shows the agent at work', async () => {
    await open(4734);
    expect(screen.getAllByText('The issue').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Owner acknowledges and reports').length).toBeGreaterThan(0);
  });

  it('a tracking read without a line keeps the generic top', () => {
    expect(linePageOf(null)).toBeNull();
    const [, read] = reply('/api/v1/work/4735/tracking');
    expect(linePageOf({ ...(read as object), line: null } as never)).toBeNull();
    expect(linePageOf(read as never)?.current).toBe('outcome');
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
    ['/api/v1/work/{work_id}/tracking', '/tracking'],
  ])('%s', (path, part) => {
    for (const id of [4730, 4731, 4732, 4733, 4734, 4735]) {
      const [status, body] = reply(`/api/v1/work/${id}${part}`);
      expect(status).toBe(200);
      const validate = ajv.getSchema(schemaOf(path))!;
      expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
    }
  });
});
