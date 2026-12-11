// @vitest-environment jsdom
// L01 Log a received bid on the station boards (10 Dec 2026): Read the bid, Confirm and start Costing. The fetch stand-in is the received-bids
// mock itself (mock/received-bids.mjs), so the reads and the assignment's 201/409 are its own shapes.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ReceivedBidStations } from '@/features/rfp/ReceivedBidStations';

// @ts-expect-error plain ESM module without type declarations
import { receivedBids, resetReceivedBids } from '../mock/received-bids.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/received-bids/x', useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const TOKEN = 'mock-csrf-pm';
const CASE = '2f0c8a54-6b0e-4f7a-9d1a-0c5b2f6f1a11';
const RECEIPT: Record<string, unknown> = {
  id: 77, case_id: CASE, reference: 'RFP-2026-041', number: 1, current: true, received_at: '2026-11-20T09:30:00Z', deadline_status: 'stated',
  deadline_at: '2020-12-05T17:00:00Z', note: null, replacements: [],
  customer_instructions: { prospect_name: 'Northwind Bank plc', submission_method: 'email', submission_target: 'bids@northwind.example', source_version: 1 },
  original: { filename: 'rfp.pdf', bytes: 482113, download_url: '/api/v1/received-bids/original' },
};
let scenario: string | undefined;
let receiptBody: Record<string, unknown> | null = null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.map(([r]) => r).filter((r) => r.method === 'POST' && /\/assignment$/.test(new URL(r.url).pathname));

beforeEach(() => {
  resetReceivedBids();
  scenario = undefined;
  receiptBody = null;
  setCsrfToken(TOKEN);
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 'fresh', signed_in: true, next_url: '/' });
    if (receiptBody && /\/receipts\/77$/.test(url.pathname)) return json(200, receiptBody);
    const raw = request.method === 'GET' ? '' : await request.clone().text();
    const [status, body] = receivedBids({ method: request.method.toLowerCase(), url, raw, rawBytes: new Uint8Array(), contentType: null, scenario, csrfOk: request.headers.get('x-csrftoken') === TOKEN, persona: 'finance_lead' });
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
const open = async () => {
  render(<ReceivedBidStations caseId={CASE} />);
  await screen.findByRole('heading', { name: 'Log a received bid' });
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Bid stations in order/ });

describe('Read the bid', () => {
  it('two stations, the first the reader’s turn; the bid as logged in rows with Why?, no source chips, nothing to remove', async () => {
    receiptBody = { ...RECEIPT, customer_instructions: null };   // a bid whose receipt states no client or way to submit
    await open();
    const items = within(bar()).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain('Read the bid');
    expect(items[0].textContent).toContain('Your turn');
    expect(items[1].textContent).toContain('Confirm and start Costing');
    expect(items[1].textContent).toContain('Not yet');
    expect(screen.getByText('YOUR TURN')).toBeTruthy();
    for (const label of ['Client', 'Bid title', 'Reference', 'Received', 'Deadline', 'How to submit']) expect(screen.getByRole('group', { name: label })).toBeTruthy();
    // a value the bid does not give is marked, never filled in
    expect(screen.getAllByText('Not in the bid').length).toBeGreaterThan(0);
    expect(document.querySelector('.sl-source__chip')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)$/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Why? Reference' }));
    expect(screen.getByText(/can’t be changed after the bid is logged/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Bid document' }));
    expect(screen.getByRole('complementary', { name: 'Reference' })).toBeTruthy();
  });

  it('confirming the bid moves to the next station and sends nothing', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm the bid' }));
    await screen.findByText('Ready to start Costing · check and go');
    expect(within(bar()).getAllByRole('listitem')[0].textContent).toContain('Done');
    expect(posts()).toHaveLength(0);
  });

  it('every station is clickable: the first again from the second', async () => {
    await open();
    fireEvent.click(within(bar()).getByRole('button', { name: /Confirm and start Costing/ }));
    await screen.findByText('Ready to start Costing · check and go');
    fireEvent.click(screen.getByRole('button', { name: 'Back to the bid' }));
    expect(screen.getByText('The bid as logged')).toBeTruthy();
  });
});

describe('Confirm and start Costing', () => {
  const toStart = async () => {
    await open();
    fireEvent.click(within(bar()).getByRole('button', { name: /Confirm and start Costing/ }));
    await screen.findByText('Ready to start Costing · check and go');
  };

  it('the checks count matches the rows and no value is listed twice (finding 31)', async () => {
    await toStart();
    const count = Number(/(\d+) checks/.exec(document.body.textContent ?? '')?.[1]);
    const rows = document.querySelectorAll('#station-start .st-line');
    expect(rows.length).toBe(count);
    const titles = [...document.querySelectorAll('#station-start .st-line__body strong')].map((n) => n.textContent ?? '');
    for (const title of titles) expect(titles.filter((t) => t.split(', ').some((part) => title.split(', ').includes(part))).length).toBe(1);
  });

  it('Start Costing is held until an owner, a role and a reason are given; then it sends the assignment and says so from the re-read', async () => {
    await toStart();
    const start = screen.getByRole('button', { name: 'Start Costing' }) as HTMLButtonElement;
    fireEvent.click(start);
    expect(posts()).toHaveLength(0);
    expect(screen.getAllByText('Choose who costs it.').length).toBeGreaterThan(0);
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Costing owner' })).getAllByRole('radio')[0]);
    const roles = screen.queryByRole('radiogroup', { name: 'Acting as' });
    if (roles) fireEvent.click(within(roles).getAllByRole('radio')[0]);
    fireEvent.change(screen.getByLabelText('Why this person?'), { target: { value: 'Led the last Northwind bid.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start Costing' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const body = JSON.parse(await posts()[0].clone().text());
    expect(body).toMatchObject({ reason: 'Led the last Northwind bid.' });
    expect(Object.keys(body).sort()).toEqual(['candidate', 'intake', 'reason', 'revision', 'role']);
    await screen.findAllByText(/Costing has started/);
    expect(screen.queryByRole('button', { name: 'Start Costing' })).toBeNull();
  });

  it('a 409 shows the lasting notice and sends nothing more', async () => {
    scenario = 'assign_stale';
    await toStart();
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Costing owner' })).getAllByRole('radio')[0]);
    const roles = screen.queryByRole('radiogroup', { name: 'Acting as' });
    if (roles) fireEvent.click(within(roles).getAllByRole('radio')[0]);
    fireEvent.change(screen.getByLabelText('Why this person?'), { target: { value: 'Led the last bid.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start Costing' }));
    await waitFor(() => expect(document.body.textContent).toContain('This changed while you were working.'));
    expect(posts()).toHaveLength(1);
  });
});

describe('the phone page', () => {
  it('draws the compact station bar with its “n of N” list and the sticky action bar', async () => {
    phoneWidth();
    await open();
    const stations = screen.getByRole('region', { name: 'Stations' });
    expect(within(stations).getAllByRole('button', { name: /^Station 0\d,/ })).toHaveLength(2);
    expect(within(stations).getByText('1 of 2')).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByRole('button', { name: 'Confirm the bid' })).toBeTruthy();
    fireEvent.click(within(stations).getByRole('button', { name: /Station 02/ }));
    await screen.findByText(/Ready to start Costing/);
    expect(within(screen.getByRole('region', { name: 'Your action' })).getByRole('button', { name: 'Start Costing' })).toBeTruthy();
  });
});

// 11 Dec 2026 (findings 51 to 53): the review wait, the receipt's own values, and "Deadline passed".

describe('Waiting for the department review (finding 51)', () => {
  const toStart = async () => {
    await open();
    fireEvent.click(within(bar()).getByRole('button', { name: /Confirm and start Costing/ }));
  };

  it('says Tola is still reviewing and holds Start Costing, with no owner to choose and nothing sent', async () => {
    scenario = 'rb_review_pending';
    await toStart();
    await screen.findByText('Tola is still reviewing the RFP');
    expect(screen.queryByText('Ready to start Costing · check and go')).toBeNull();
    expect(screen.getAllByText('Tola is still reviewing the RFP. Start Costing unlocks when it’s done.').length).toBeGreaterThan(0);
    const start = screen.getByRole('button', { name: 'Start Costing' }) as HTMLButtonElement;
    expect(start.disabled || start.getAttribute('aria-disabled') === 'true').toBe(true);
    fireEvent.click(start);
    expect(screen.queryByRole('radiogroup', { name: 'Costing owner' })).toBeNull();
    expect(posts()).toHaveLength(0);
  });

  it('once the review has reached the department the station is ready as before', async () => {
    await toStart();
    await screen.findByText('Ready to start Costing · check and go');
    expect(screen.queryByText(/Tola is still reviewing/)).toBeNull();
  });
});

describe('The bid from its receipt (findings 52 and 53)', () => {
  it('shows the client and how to submit from the receipt, not "Not stated in the bid"', async () => {
    receiptBody = RECEIPT;
    await open();
    await screen.findAllByText('Northwind Bank plc');
    expect(screen.getByText('By email · bids@northwind.example')).toBeTruthy();
    expect(screen.queryByText('Not stated in the bid')).toBeNull();
    fireEvent.click(within(bar()).getByRole('button', { name: /Confirm and start Costing/ }));
    await screen.findAllByText('rfp.pdf');
    expect(screen.queryByText('Not read')).toBeNull();
  });

  it('says Deadline passed, never "Passed left"', async () => {
    receiptBody = RECEIPT;
    await open();
    await screen.findAllByText('Northwind Bank plc');
    fireEvent.click(within(bar()).getByRole('button', { name: /Confirm and start Costing/ }));
    await screen.findByText(/Deadline passed/);
    expect(document.body.textContent).not.toContain('Passed left');
  });

  it('a receipt that could not be read is said so, not shown as not stated in the bid', async () => {
    scenario = 'rb_receipt_down';
    await open();
    await waitFor(() => expect(screen.getAllByText('Couldn’t read the bid’s details').length).toBeGreaterThan(0));
    expect(screen.queryByText('Not stated in the bid')).toBeNull();
  });
});
