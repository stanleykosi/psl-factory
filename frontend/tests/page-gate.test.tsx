// @vitest-environment jsdom
// One "page ready" gate: a page shows one page-shaped skeleton until every first read has settled, then draws together.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { GateSlot, PageGate, PageSkeleton, shapeForPath, ToastProvider } from '@/components';
import { MyWork } from '@/features/my-work/MyWork';
import { ProjectLayoutFrame, ProjectTabBody } from '@/features/projects/ProjectJourney';
import { AppShell } from '@/shell/AppShell';
import { withoutBellFeed } from './bell-feed';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { projects } from '../mock/projects.mjs';
// @ts-expect-error plain ESM module without type declarations
import { COSTING_PATH, costingLive, resetCostingLive } from '../mock/costing-live.mjs';

vi.mock('@/shell/AppShell', async (original) => ({ ...(await original<typeof import('@/shell/AppShell')>()), usePhoneBack: () => undefined }));
const pathname = { value: '/work/4701' };
vi.mock('next/navigation', () => ({ usePathname: () => pathname.value, useSearchParams: () => new URLSearchParams(), useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('PageGate', () => {
  const Page = ({ a, b, ceilingMs }: { a: boolean; b: boolean; ceilingMs?: number }) => (
    <PageGate ceilingMs={ceilingMs}>
      <GateSlot settled={a} />
      <GateSlot settled={b} />
      <h1>The page</h1>
    </PageGate>
  );
  const body = () => document.querySelector('.cmp-pagegate__body') as HTMLElement;

  it('shows the skeleton, busy and one polite Loading until every slot has settled, then the page together', () => {
    const view = render(<Page a={false} b={false} />);
    expect(body().hidden).toBe(true);
    expect(document.querySelector('.cmp-pagegate')?.getAttribute('aria-busy')).toBe('true');
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(screen.getByRole('status').textContent).toBe('Loading…');
    view.rerender(<Page a b={false} />);
    expect(body().hidden).toBe(true);
    view.rerender(<Page a b />);
    expect(body().hidden).toBe(false);
    expect(document.querySelector('.cmp-pagegate')?.getAttribute('aria-busy')).toBeNull();
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByRole('heading', { name: 'The page' })).toBeTruthy();
  });

  it('stays open once open: a panel that goes back to reading does not bring the skeleton back', () => {
    const view = render(<Page a b />);
    expect(body().hidden).toBe(false);
    view.rerender(<Page a={false} b />);
    expect(body().hidden).toBe(false);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('opens after the ceiling with the panels that have not answered left in place', () => {
    vi.useFakeTimers();
    render(<Page a b={false} ceilingMs={8000} />);
    expect(body().hidden).toBe(true);
    act(() => void vi.advanceTimersByTime(7999));
    expect(body().hidden).toBe(true);
    act(() => void vi.advanceTimersByTime(2));
    expect(body().hidden).toBe(false);
  });

  it('a slot outside any gate does nothing', () => {
    render(<GateSlot />);
  });
});

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };

describe('the live work item page (4701, costing)', () => {
  /** Reads whose answer is held back, by path suffix; release() lets them through. */
  let held: Map<string, () => void>;
  let failing: Set<string>;
  let hold: string[];
  let reads: string[];

  beforeEach(() => {
    resetScopedWriteLocks();
    resetCostingLive();
    setCsrfToken('t');
    held = new Map();
    failing = new Set();
    hold = [];
    reads = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (request: Request) => {
        const url = new URL(request.url);
        if (url.pathname === '/api/v1/me') return json(200, me);
        if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
        if (!COSTING_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
        reads.push(url.pathname);
        const suffix = hold.find((s) => url.pathname.endsWith(s));
        if (suffix && !held.has(suffix)) await new Promise<void>((resolve) => held.set(suffix, resolve));
        if (failing.has(url.pathname)) return json(500, { code: 'server_error', message: 'No.' });
        const [status, body] = costingLive({ method: 'get', url, csrfOk: true, persona: 'finance_lead' }) as [number, unknown];
        return json(status, body);
      }),
    );
  });

  const open = () =>
    render(
      <ToastProvider>
        <LiveWorkItemView id="4701" tab="overview" />
      </ToastProvider>,
    );
  const release = async (suffix: string) => {
    await waitFor(() => expect(held.has(suffix)).toBe(true));
    await act(async () => held.get(suffix)!());
  };
  const gateBody = () => document.querySelector('.cmp-pagegate__body') as HTMLElement;

  it('keeps the title, callouts and cards off the page until the slowest panel arrives, then draws them together', async () => {
    hold = ['/bid-pricing'];
    open();
    await waitFor(() => expect(held.has('/bid-pricing')).toBe(true));
    // the item and every other read have answered, but nothing of the page shows yet
    await waitFor(() => expect(reads.length).toBeGreaterThan(1));
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(gateBody().hidden).toBe(true);
    expect(screen.queryByRole('heading', { level: 1 })).toBeNull();
    expect(document.querySelector('.cmp-pagegate')?.getAttribute('aria-busy')).toBe('true');
    expect(screen.getAllByRole('status')).toHaveLength(1);

    await release('/bid-pricing');
    expect(await screen.findByRole('heading', { level: 1 })).toBeTruthy();
    expect(gateBody().hidden).toBe(false);
    expect(screen.getAllByText(/Approvals/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('a panel that fails does not hold the page: it draws with that panel’s own error', async () => {
    failing.add('/api/v1/work/4701/bid-pricing');
    open();
    expect(await screen.findByRole('heading', { level: 1 })).toBeTruthy();
    expect(gateBody().hidden).toBe(false);
    expect(screen.getByText(/We couldn’t load this part of the page/)).toBeTruthy();
  });
});

describe('the project page', () => {
  const project = () => json(200, projects({ operationId: 'E-PROJECT', url: new URL('http://x/api/v1/projects/P-0101'), persona: 'finance_lead' }).body);
  const tree = () => (
    <AppShell>
      <ProjectLayoutFrame caseId="P-0101">
        <ProjectTabBody />
      </ProjectLayoutFrame>
    </AppShell>
  );
  const never = () => new Promise<Response>(() => {});
  let tabRead: 'never' | 'fail';

  beforeEach(() => {
    pathname.value = '/projects/P-0101/milestones';
    vi.stubGlobal(
      'fetch',
      withoutBellFeed(
        vi.fn(async (request: Request) => {
          const url = new URL(request.url);
          if (url.pathname === '/api/v1/me') return json(200, JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.finance_lead.json'), 'utf8')));
          if (url.pathname === '/api/v1/projects/P-0101') return project();
          return tabRead === 'never' ? never() : json(500, { code: 'server_error', message: 'No.' });
        }),
      ),
    );
  });

  it('keeps the title and tabs off the page while the tab’s own first read is out', async () => {
    tabRead = 'never';
    render(tree());
    await waitFor(() => expect(document.querySelector('.cmp-pagegate__body')).not.toBeNull());
    await act(async () => new Promise((r) => setTimeout(r, 100)));
    expect((document.querySelector('.cmp-pagegate__body') as HTMLElement).hidden).toBe(true);
    expect(screen.queryByRole('heading', { level: 1 })).toBeNull();
    expect(screen.queryByRole('tablist', { name: 'Project' })).toBeNull();
  });

  it('draws the page with the tab’s error state when that read fails', async () => {
    tabRead = 'fail';
    render(tree());
    expect(await screen.findByRole('heading', { level: 1 })).toBeTruthy();
    expect(screen.getByRole('tablist', { name: 'Project' })).toBeTruthy();
    expect((document.querySelector('.cmp-pagegate__body') as HTMLElement).hidden).toBe(false);
  });
});

describe('one skeleton from navigation to draw', () => {
  /** Every skeleton a reader can see: the page-shaped one, the card placeholder and the frame's old loading card. Hidden subtrees do not count. */
  const visibleSkeletons = () =>
    Array.from(document.querySelectorAll('.cmp-pageskel, .cmp-skeleton, .shell-loading, .psl-skel')).filter((el) => el.closest('[hidden]') === null && !el.parentElement?.closest('.cmp-pageskel, .cmp-skeleton'));
  const roots = () => Array.from(document.querySelectorAll('.cmp-pageskel')).filter((el) => el.closest('[hidden]') === null);
  const never = () => new Promise<Response>(() => {});
  let meAnswer: () => Promise<Response>;

  beforeEach(() => {
    pathname.value = '/my-work';
    meAnswer = () => Promise.resolve(json(200, JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.finance_lead.json'), 'utf8'))));
    vi.stubGlobal(
      'fetch',
      withoutBellFeed(
        vi.fn(async (request: Request) => {
          const url = new URL(request.url);
          if (url.pathname === '/api/v1/me') return meAnswer();
          return never();
        }),
      ),
    );
  });

  it('maps a route to the skeleton shape that fits it', () => {
    expect(shapeForPath('/work/4701')).toBe('work');
    expect(shapeForPath('/work/4701/history')).toBe('work');
    expect(shapeForPath('/my-work')).toBe('list');
    expect(shapeForPath('/projects')).toBe('list');
    expect(shapeForPath('/projects/P-0101/money')).toBe('page');
    expect(shapeForPath('/setup/costing-rule')).toBe('tabs');
    expect(shapeForPath('/overview')).toBe('page');
    expect(shapeForPath(null)).toBe('page');
  });

  it('draws each shape with the header and the parts that shape is made of', () => {
    const { container, rerender } = render(<PageSkeleton shape="list" />);
    expect(container.querySelectorAll('.cmp-pageskel__rows .psl-skel')).toHaveLength(6);
    rerender(<PageSkeleton shape="tabs" />);
    expect(container.querySelectorAll('.cmp-pageskel__tabs .psl-skel').length).toBeGreaterThan(0);
    rerender(<PageSkeleton shape="work" />);
    // 7 Dec 2026: a work page loads in the station layout's shape: nine neutral blocks, then the work and receipt columns, no extra cards
    expect(container.querySelectorAll('.cmp-pageskel__stations .psl-skel')).toHaveLength(9);
    expect(container.querySelectorAll('.cmp-stationskel__work, .cmp-stationskel__receipt')).toHaveLength(2);
    expect(container.querySelectorAll('.cmp-skeleton')).toHaveLength(0);
  });

  it('shows the same single skeleton while the account loads and while the page reads, never the frame’s own card', async () => {
    let answer: ((response: Response) => void) | undefined;
    meAnswer = () => new Promise<Response>((resolve) => (answer = resolve));
    render(
      <AppShell>
        <MyWork />
      </AppShell>,
    );
    // phase 1: the frame is still reading who the person is
    expect(roots()).toHaveLength(1);
    expect(document.querySelector('.shell-loading')).toBeNull();
    expect(roots()[0].classList.contains('cmp-pageskel--list')).toBe(true);
    expect(screen.getAllByRole('status')).toHaveLength(1);

    // phase 2: the page is mounted and its own read is out
    await waitFor(() => expect(answer).toBeDefined());
    await act(async () => answer!(json(200, JSON.parse(readFileSync(join(__dirname, '../mock/fixtures/me.finance_lead.json'), 'utf8')))));
    await waitFor(() => expect(document.querySelector('.cmp-pagegate__body')).not.toBeNull());
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(roots()).toHaveLength(1);
    expect(roots()[0].classList.contains('cmp-pageskel--list')).toBe(true);
    expect(visibleSkeletons()).toHaveLength(1);
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect((document.querySelector('.cmp-pagegate__body') as HTMLElement).hidden).toBe(true);
  });
});
