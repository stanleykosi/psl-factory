// @vitest-environment jsdom
// 10 Dec 2026: station pages for Lines 14–18 (Go-live acceptance, Hypercare, Support handover, Project archive, Project closure) against
// their live-shaped mocks with tracking station payloads: desktop station bar, clickable station switching, Reference drawer and phone bar.
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { GO_LIVE_PATH, goLiveLive, resetGoLiveLive } from '../mock/go-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { HYPERCARE_PATH, hypercareLive, resetHypercareLive } from '../mock/hypercare-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { HANDOVER_PATH, handoverLive, resetHandoverLive } from '../mock/handover-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { ARCHIVE_PATH, archiveLive, resetArchiveLive } from '../mock/archive-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { CLOSURE_PATH, closureLive, resetClosureLive } from '../mock/closure-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4411', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

type StationSpec = { key: string; label: string; role: string; agent: boolean; status: 'done' | 'current' | 'todo' | 'skipped' };

const TRACKING: Record<number, { stations: StationSpec[]; current: string | null; text: string; for_you: boolean }> = {
  4411: {
    current: 'signatures',
    text: 'Record the PM’s and the client’s signatures with their proof.',
    for_you: true,
    stations: [
      { key: 'document', label: 'Go-live document', role: 'Tola', agent: true, status: 'done' },
      { key: 'review', label: 'Review', role: 'the document reviewer', agent: false, status: 'done' },
      { key: 'send', label: 'Send to the client', role: 'the configured publisher', agent: false, status: 'done' },
      { key: 'signatures', label: 'Signatures', role: 'the PM', agent: false, status: 'current' },
    ],
  },
  5202: {
    current: 'observations',
    text: 'Record the release, acceptance and stability observations.',
    for_you: true,
    stations: [
      { key: 'observations', label: 'Observations', role: 'the PM, Engineering and Infrastructure', agent: false, status: 'current' },
      { key: 'evaluate', label: 'Evaluate', role: 'Tola', agent: true, status: 'todo' },
    ],
  },
  6101: {
    current: 'send',
    text: 'Publish to Support.',
    for_you: true,
    stations: [
      { key: 'pack', label: 'Handover pack', role: 'Tola', agent: true, status: 'done' },
      { key: 'review', label: 'Review', role: 'the document reviewer', agent: false, status: 'done' },
      { key: 'send', label: 'Send', role: 'the configured publisher', agent: false, status: 'current' },
      { key: 'ack', label: 'Support acknowledges', role: 'Support', agent: false, status: 'todo' },
    ],
  },
  5304: {
    current: 'inventory',
    text: 'Check the project’s artifacts.',
    for_you: true,
    stations: [
      { key: 'inventory', label: 'Inventory', role: 'Tola', agent: true, status: 'current' },
      { key: 'archive', label: 'Archive', role: 'the project’s PM', agent: false, status: 'todo' },
    ],
  },
  6204: {
    current: 'decision',
    text: 'Review the closure report, then close the project or return it.',
    for_you: true,
    stations: [
      { key: 'report', label: 'Closure report', role: 'Tola', agent: true, status: 'done' },
      { key: 'finance', label: 'Finance confirms', role: 'Finance', agent: false, status: 'done' },
      { key: 'decision', label: 'Closure decision', role: 'the PMO Lead', agent: false, status: 'current' },
      { key: 'closed', label: 'Closed', role: 'the configured PM operator', agent: false, status: 'todo' },
    ],
  },
};

function trackingBody(id: number) {
  const t = TRACKING[id];
  return {
    work_id: id,
    started_by: 'Camala Chelsea',
    started_at: '2026-12-10T08:00:00Z',
    stations: [],
    facts: [],
    last_activity: null,
    line: {
      stations: t.stations,
      current_station: t.current,
      next_step: { text: t.text, for_you: t.for_you, target: null, button: null },
      closed: false,
    },
  };
}

beforeEach(() => {
  resetScopedWriteLocks();
  resetGoLiveLive();
  resetHypercareLive();
  resetHandoverLive();
  resetArchiveLive();
  resetClosureLive();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const method = request.method.toLowerCase();
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      const tm = /^\/api\/v1\/work\/(\d+)\/tracking$/.exec(url.pathname);
      if (tm && TRACKING[Number(tm[1])]) return json(200, trackingBody(Number(tm[1])));
      const args = { method, url, scenario: undefined, csrfOk: true, persona: 'finance_lead', rawBytes: undefined };
      const reply = GO_LIVE_PATH.test(url.pathname)
        ? goLiveLive(args)
        : HYPERCARE_PATH.test(url.pathname)
          ? hypercareLive(args)
          : HANDOVER_PATH.test(url.pathname)
            ? handoverLive(args)
            : ARCHIVE_PATH.test(url.pathname)
              ? archiveLive(args)
              : CLOSURE_PATH.test(url.pathname)
                ? closureLive(args)
                : [404, { code: 'not_found', message: 'Not found.' }];
      const [status, body] = reply as [number, Record<string, unknown>];
      const workMatch = /^\/api\/v1\/work\/(\d+)$/.exec(url.pathname);
      if (workMatch && status === 200 && TRACKING[Number(workMatch[1])]) {
        return json(200, { ...body, tracking_url: `/api/v1/work/${workMatch[1]}/tracking` });
      }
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
  await screen.findAllByLabelText('Receipt');
};

describe('Lines 14–18 station pages', () => {
  it('Line 14 (Go-live): four stations, clickable bar, and switches cleanly to Go-live document and Send', async () => {
    await open(4411);
    const bar = screen.getByRole('list', { name: /Go-live acceptance stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByRole('region', { name: 'Signatures' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^01/ }));
    expect(await screen.findByRole('region', { name: 'Go-live document' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^03/ }));
    expect(await screen.findByRole('region', { name: 'Send to the client' })).toBeTruthy();
  });

  it('Line 15 (Hypercare): two stations, switches between Observations and Evaluate', async () => {
    await open(5202);
    const bar = screen.getByRole('list', { name: /Hypercare stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByRole('region', { name: 'Hypercare observations' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^02/ }));
    expect(await screen.findByRole('region', { name: 'Hypercare evaluation' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Criteria' })).toBeTruthy();
  });

  it('Line 16 (Support handover): four stations, switches from Send to Handover pack and Support acknowledges', async () => {
    await open(6101);
    const bar = screen.getByRole('list', { name: /Support handover stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByRole('region', { name: 'Send to support' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^01/ }));
    expect(await screen.findByRole('region', { name: 'Handover pack' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^04/ }));
    expect(await screen.findByRole('region', { name: 'Support acknowledges' })).toBeTruthy();
  });

  it('Line 17 (Project archive): two stations, switches from Inventory to Archive', async () => {
    await open(5304);
    const bar = screen.getByRole('list', { name: /Project archive stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByRole('region', { name: 'Project inventory' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^02/ }));
    expect(await screen.findByRole('region', { name: 'Archive' })).toBeTruthy();
  });

  it('Line 18 (Project closure): four stations, switches between Closure decision, Finance check and Closed, including phone bar', async () => {
    await open(6204);
    const bar = screen.getByRole('list', { name: /Project closure stations in order/ });
    expect(within(bar).getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByRole('region', { name: 'Closure decision' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^02/ }));
    expect(await screen.findByRole('region', { name: 'Finance check' })).toBeTruthy();
    fireEvent.click(within(bar).getByRole('button', { name: /^04/ }));
    expect(await screen.findByRole('region', { name: 'Closed' })).toBeTruthy();
    cleanup();
    phoneWidth();
    await open(6204);
    expect(screen.getByRole('region', { name: 'Stations' })).toBeTruthy();
    expect(screen.getByText('3 of 4')).toBeTruthy();
  });
});
