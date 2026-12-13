// @vitest-environment jsdom
// 7 Dec 2026: the CEO pressed Approve on the Approvals station and the page stayed as it was: no toast, the old chain, an empty note with a
// red "Write a note first.". Each check is one thing the design engineer saw. Against the live-shaped mock, with the write served here.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4721', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let recorded = false;
let posts: unknown[] = [];
let sowGone = false;
let bump = true;
let slowDecisions = false;
let responseBroken = false;

/** After the write the server's revision is 10 and the PMO Lead has approved; Finance is next, and not this reader. */
const after = (path: string, body: Record<string, unknown>): Record<string, unknown> => {
  if (path.endsWith('/commercial-decisions')) {
    const rows = body.approvals as Array<Record<string, unknown>>;
    return { ...body, ...(bump ? { expected_revision: 10 } : {}), approvals: rows.map((r) => (r.role === 'PMO Lead' ? { ...r, status: 'approved', by: 'Kemi Adebayo', at: '2026-12-07T09:00:00Z', can_decide: false } : r.role === 'Finance' ? { ...r, status: 'waiting' } : r)) };
  }
  if (path.endsWith('/sow') || path.endsWith('/proposal-discount')) return bump ? { ...body, expected_revision: 10 } : body;
  return bump ? { ...body, revision: 10, updated_at: '2026-12-07T09:00:01Z' } : body;
};

beforeEach(() => {
  recorded = false;
  posts = [];
  sowGone = false;
  bump = true;
  slowDecisions = false;
  responseBroken = false;
  resetScopedWriteLocks();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      if (responseBroken && url.pathname.endsWith('/commercial-response')) return json(500, { code: 'server_error', message: 'Something went wrong.' });
      if (url.pathname.endsWith('/commercial-response')) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
      if (!PSL_COSTING_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
      if (request.method === 'POST' && url.pathname.endsWith('/commercial-decisions')) {
        posts.push(await request.json());
        recorded = true;
        return json(201, { case_revision: 90, record_ids: [1] });
      }
      if (sowGone && url.pathname.endsWith('/sow')) return json(503, { code: 'read_limited', message: 'Try again.' });
      // a slow server: the panel's own re-read after the write takes a while to answer
      if (slowDecisions && recorded && url.pathname.endsWith('/commercial-decisions')) await new Promise((done) => setTimeout(done, 400));
      const [status, body] = pslCostingLive({ method: request.method.toLowerCase(), url, persona: 'finance_lead' }) as [number, Record<string, unknown>];
      return json(status, recorded ? after(url.pathname, body) : body);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async () => {
  render(
    <ToastProvider>
      <LiveWorkItemView id="4721" tab="overview" />
    </ToastProvider>,
  );
  await screen.findByRole('region', { name: 'Stations' });
  await screen.findByLabelText('What is being approved');
};
const receipt = () => within(screen.getByLabelText('Receipt'));

describe('the Approvals station', () => {
  it('shows the billing split when the SOW read has one', async () => {
    await open();
    await waitFor(() => expect(within(screen.getByLabelText('What is being approved')).queryByText('Not proposed')).toBeNull());
    expect(within(screen.getByLabelText('What is being approved')).getByText('Billing split').closest('li')?.textContent).toMatch(/%/);
  });

  it('says nothing about the note before a press, and the buttons can be pressed', async () => {
    await open();
    expect(screen.queryByText('Write a note first.')).toBeNull();
    expect(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }).hasAttribute('disabled')).toBe(false);
  });

  it('records an approval with no note (PSL, 23 Nov: the note on an approval is optional), with a plain line in its place', async () => {
    await open();
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    expect(await screen.findByText('Your approval is recorded.')).toBeTruthy();
    expect(posts).toEqual([expect.objectContaining({ action: 'decide', role: 'PMO Lead', verdict: 'approve', note: 'Approved.' })]);
    expect(screen.queryByText('Write a note first.')).toBeNull();
  });

  it('asks for the reason when Return is pressed with none, and sends nothing', async () => {
    await open();
    fireEvent.click(receipt().getByRole('button', { name: 'Return with a note: PMO Lead approval' }));
    expect((await receipt().findAllByText('Write a note first.')).length).toBeGreaterThan(0);
    expect(posts).toHaveLength(0);
    fireEvent.change(receipt().getByRole('textbox', { name: /Note/ }), { target: { value: 'The split is wrong.' } });
    expect(screen.queryByText('Write a note first.')).toBeNull();
  });

  it('after Approve with a note: a toast, the chain shows the approval, and the turn moves on', async () => {
    await open();
    fireEvent.change(receipt().getByRole('textbox', { name: /Note/ }), { target: { value: 'Price and split are right.' } });
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    expect(await screen.findByText('Your approval is recorded.')).toBeTruthy();
    expect(posts).toEqual([expect.objectContaining({ action: 'decide', role: 'PMO Lead', verdict: 'approve', note: 'Price and split are right.' })]);
    await waitFor(() => expect(screen.queryByText('Your approval is needed.')).toBeNull());
    expect(screen.getByText(/PM AND PMO LEAD HAVE APPROVED/)).toBeTruthy();
    expect(screen.queryByText('Write a note first.')).toBeNull();
  });

  it('updates the panel even when the write did not move the item’s revision or stamp', async () => {
    bump = false;
    await open();
    fireEvent.change(receipt().getByRole('textbox', { name: /Note/ }), { target: { value: 'Fine.' } });
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    await screen.findByText('Your approval is recorded.');
    await waitFor(() => expect(screen.queryByText('Your approval is needed.')).toBeNull());
    expect(screen.getByText(/PM AND PMO LEAD HAVE APPROVED/)).toBeTruthy();
  });

  it('keeps the billing split on screen when the page re-reads after the press and the SOW read fails', async () => {
    await open();
    sowGone = true;
    fireEvent.change(receipt().getByRole('textbox', { name: /Note/ }), { target: { value: 'Fine.' } });
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    await screen.findByText('Your approval is recorded.');
    await waitFor(() => expect(screen.queryByText('Your approval is needed.')).toBeNull());
    expect(within(screen.getByLabelText('What is being approved')).queryByText('Not proposed')).toBeNull();
  });

  it('finding 57: on a slow server the page already shows the new state when it says it is done, with no reload', async () => {
    await open();
    slowDecisions = true;
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    await screen.findByText('Your approval is recorded.');
    // no waitFor: the toast and the new chain arrive together
    expect(screen.queryByText('Your approval is needed.')).toBeNull();
    expect(screen.getByText(/PM AND PMO LEAD HAVE APPROVED/)).toBeTruthy();
  });

  it('finding 59: says "Waiting for Finance", not "the Finance"', async () => {
    await open();
    fireEvent.click(receipt().getByRole('button', { name: 'Approve: PMO Lead approval' }));
    await screen.findByText('Your approval is recorded.');
    expect(await screen.findByText('Waiting for Finance to approve the price and billing split.')).toBeTruthy();
  });

  it('finding 59: a reference record that cannot be read is left out, never "We couldn’t load this part of the page"', async () => {
    responseBroken = true;
    await open();
    await new Promise((done) => setTimeout(done, 100));
    expect(screen.queryByText(/We couldn’t load this part of the page/)).toBeNull();
  });
});
