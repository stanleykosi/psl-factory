// @vitest-environment jsdom
// 7 Dec 2026 (CON-SP-F, Live receipt), the phone boards: one-line rows that open in place on a tap, and the sticky bottom bar with the key total
// and the primary action. Against the live-shaped mock, on a phone-width viewport.
// (the old top of this file:) the top of a work page on PSL's Costing line: PSL's own stations instead of the generic five steps and figures, one
// real next step for the reader with a button to its form, the current station's form first, and the engine's controls in a More menu
// that offers only what fits. Against the live-shaped mock (mock/psl-costing-live.mjs), whose reads are checked against the contract.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4720', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };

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
  vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findByRole('region', { name: 'Stations' });
  await screen.findByLabelText('Receipt');
};

describe('the phone page', () => {
  it('shows the mini station bar with its words, and the three-dot button beside the title', async () => {
    await open(4731);
    expect(screen.getByText('2 of 9 · Estimates')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'More actions' })).toHaveLength(1);
    expect(screen.getByRole('tab', { name: 'History' })).toBeTruthy();
  });

  it('Estimates: each line is one row, and a tap opens that row in place to People and Days each', async () => {
    await open(4731);
    const row = await screen.findByRole('button', { name: /^PM \/ BA\s*1 × 60 · ₦3,600,000$/ });
    expect(row.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('textbox', { name: 'People' })).toBeNull();
    fireEvent.click(row);
    expect(row.getAttribute('aria-expanded')).toBe('true');
    expect((screen.getByRole('textbox', { name: 'People' }) as HTMLInputElement).value).toBe('1');
    expect((screen.getByRole('textbox', { name: 'Days each' }) as HTMLInputElement).value).toBe('60');
    // only the tapped row is open: opening another closes it
    fireEvent.click(screen.getByRole('button', { name: /^Senior Developer/ }));
    expect(row.getAttribute('aria-expanded')).toBe('false');
  });

  it('Estimates: a changed row opens by itself with Changed, the old figures and Undo', async () => {
    await open(4723);
    fireEvent.click(await screen.findByRole('button', { name: /Ask Tola to propose the estimate/ }));
    const dev = await screen.findByRole('button', { name: /^Developer\s*2 × 40/ });
    fireEvent.click(dev);
    fireEvent.click(screen.getByRole('button', { name: 'Fewer people' }));
    expect(await screen.findByText('Changed')).toBeTruthy();
    expect(screen.getByText('was 2 × 40')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByText('Changed')).toBeNull());
  });

  it('holds the primary action and the key total in a sticky bar at the bottom, with the reason under the button', async () => {
    await open(4723);
    fireEvent.click(await screen.findByRole('button', { name: /Ask Tola to propose the estimate/ }));
    const bar = await screen.findByRole('region', { name: 'Your action' });
    expect(bar.className).toContain('sl-sticky');
    expect(within(bar).getByRole('button', { name: /Confirm the estimate/ }).hasAttribute('disabled')).toBe(true);
    expect(within(bar).getByText(/Team \+ running/)).toBeTruthy();
    expect(within(bar).getByText(/enter 0 if there is none/)).toBeTruthy();
    // the receipt in the page holds no second copy of the button
    expect(screen.getAllByRole('button', { name: /Confirm the estimate/ })).toHaveLength(1);
  });

  it('Scope: rows are one line and a tap opens the edit', async () => {
    await open(4730);
    const row = await screen.findByRole('button', { name: 'Driver app screens' });
    expect(screen.queryByRole('textbox', { name: 'Design deliverables, row 1' })).toBeNull();
    fireEvent.click(row);
    expect((screen.getByRole('textbox', { name: 'Design deliverables, row 1' }) as HTMLInputElement).value).toBe('Driver app screens');
    expect(within(screen.getByRole('region', { name: 'Your action' })).getByRole('button', { name: 'Confirm scope' })).toBeTruthy();
  });
});
