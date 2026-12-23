// @vitest-environment jsdom
// F-102B: the fixed asset page's writes on the live work item against the live-shaped mock (mock/assets-reviews-live.mjs): what is
// drawn from the read, one request per press, nothing preselected, no automatic retry, a lost answer locks, the result from the
// re-read, the server's words shown as given, and no write on load.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { ASSETS_WRITE_PATH, assetsLog, assetsWritesLive, resetAssetsWrites } from '../mock/assets-reviews-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8303', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
// jsdom's File cannot be read back through a Request body, so the parts of a multipart write are checked in the browser spec
// (e2e/fixed-assets-reviews.spec.ts); here the mock is given the parts the page was asked to send
const fakeParts = (path: string) => () =>
  path.endsWith('/dates')
    ? { fields: { case_revision: '9', evidence_id: '802', asset_id: 'FA-002', fraction_basis: 'reviewed_in_service_date' }, files: { file: { filename: 'proof.pdf', bytes: 8 } } }
    : { fields: { expected_revision: '4', case_revision: '9', target_id: '502', review_id: '77', reason: 'The new proof' }, files: { file: { filename: 'proof.pdf', bytes: 8 } } };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && ASSETS_WRITE_PATH.test(new URL(r.url).pathname));
const readsOf = (suffix: string) => fetchStub.mock.calls.filter(([r]) => r.method === 'GET' && new URL(r.url).pathname.endsWith(suffix)).length;

beforeEach(() => {
  resetScopedWriteLocks();
  resetAssetsWrites();
  scenario = undefined;
  sessionReads = 0;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    if (!ASSETS_WRITE_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const multipart = request.headers.get('content-type')?.startsWith('multipart/') === true;
    const rawBytes = request.method === 'POST' && !multipart ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    const reply = assetsWritesLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes, contentType: request.headers.get('Content-Type'), parseMultipart: fakeParts(url.pathname) }) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (id: number, wait: RegExp | string = 'Where it stands') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const choose = (label: string | RegExp, option: RegExp, form?: string) => {
  const scope = form ? within(screen.getByRole('region', { name: form })) : screen;
  fireEvent.click(scope.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const quiet = () => new Promise((r) => setTimeout(r, 30));
const pdf = () => new File(['%PDF-1.1'], 'proof.pdf', { type: 'application/pdf' });
const attach = (file: File) => fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file] } });

describe('what is drawn', () => {
  it('8303: the register review with only its verdicts, off until evidence is chosen; nothing is sent on load', async () => {
    await open(8303);
    expect(screen.getByRole('heading', { name: 'Review the asset register' })).toBeTruthy();
    for (const name of ['Approve register', 'Return with a note', 'Reject']) expect(button(name).disabled).toBe(true);
    expect(screen.queryByRole('button', { name: 'Withdraw approval' })).toBeNull();
    expect(screen.queryByText('Capture the register')).toBeNull();
    await quiet();
    expect(writes()).toEqual([]);
  });
  it('8301: no review form, no heading, and the line stays', async () => {
    await open(8301);
    expect(screen.getAllByText('No review is open for you.').length).toBeGreaterThan(0);
    expect(screen.queryByRole('heading', { name: /^Review the/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Approve|Reject/ })).toBeNull();
  });
  it('8306: no evidence listed, the buttons are off and say why', async () => {
    await open(8306);
    expect(screen.getAllByText('No evidence is available to attach.').length).toBeGreaterThan(0);
    expect(button('Approve schedule').disabled).toBe(true);
    expect(screen.getAllByRole('button', { name: 'Withdraw approval' }).length).toBe(1);
  });
  it('8307: the corrected proof form only where the read has a return; 8303 has none', async () => {
    await open(8307);
    expect(button('Correct and resubmit').disabled).toBe(true);
    cleanup();
    await open(8303);
    expect(screen.queryByRole('button', { name: 'Correct and resubmit' })).toBeNull();
  });
});

describe('a review', () => {
  it('Approve with an empty note sends one request with the chosen evidence, and Recorded comes from the re-read', async () => {
    await open(8303);
    choose('Evidence', /proof · version 2/);
    const before = readsOf('/assets');
    fireEvent.click(button('Approve register'));
    await waitFor(() => expect(writes().length).toBe(1));
    expect(await new Promise((r) => r(fetchStub.mock.calls.find(([q]) => q.method === 'POST')?.[0].clone().json()))).toEqual({ kind: 'asset', expected_revision: 4, case_revision: 9, target_id: 501, purpose: 'register', verdict: 'approve', evidence_id: 802, note: '' });
    await waitFor(() => expect(readsOf('/assets')).toBeGreaterThan(before));
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Review the asset register' })).toBeNull());
  });
  it('a double press sends one request', async () => {
    await open(8303);
    choose('Evidence', /register · version 1/);
    const approve = button('Approve register');
    fireEvent.click(approve);
    fireEvent.click(approve);
    await quiet();
    expect(writes().length).toBe(1);
  });
  it('Return with an empty note is refused in the form: no request', async () => {
    await open(8303);
    choose('Evidence', /register · version 1/);
    expect(button('Return with a note').disabled).toBe(true);
    fireEvent.click(button('Return with a note'));
    await quiet();
    expect(writes()).toEqual([]);
  });
  it('the schedule review sends kind schedule with no purpose, and Withdraw approval is revoke with a note', async () => {
    await open(8305);
    choose('Evidence', /register · version 1/);
    fireEvent.change(screen.getByRole('textbox', { name: /^Note/ }), { target: { value: 'Not right' } });
    fireEvent.click(button('Withdraw approval'));
    await waitFor(() => expect(writes().length).toBe(1));
    const body = await fetchStub.mock.calls.find(([q]) => q.method === 'POST')?.[0].clone().json();
    expect(body).toEqual({ kind: 'asset', purpose: 'schedule', expected_revision: 4, case_revision: 9, target_id: 504, verdict: 'revoke', evidence_id: 801, note: 'Not right' });
  });
  it('8308: the server hold is shown as returned, the form stays and nothing is resent', async () => {
    await open(8308);
    choose('Evidence', /register · version 1/);
    fireEvent.click(button('Approve register'));
    await screen.findByText(/A different person has to review this register/);
    await quiet();
    expect(writes().length).toBe(1);
    expect(button('Approve register')).toBeTruthy();
  });
  it('8309: a changed record re-reads, says so, and does not repeat the press', async () => {
    await open(8309);
    choose('Evidence', /register · version 1/);
    const before = readsOf('/assets');
    fireEvent.click(button('Approve register'));
    await screen.findByText(/This changed while you were working. Showing the latest version./);
    await waitFor(() => expect(readsOf('/assets')).toBeGreaterThan(before));
    expect(writes().length).toBe(1);
  });
  it('a lost answer locks the form and says to check the page', async () => {
    scenario = 'wdrop0';
    await open(8303);
    choose('Evidence', /register · version 1/);
    fireEvent.click(button('Approve register'));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    await waitFor(() => expect(button('Approve register').disabled).toBe(true));
    fireEvent.click(button('Approve register'));
    await quiet();
    expect(writes().length).toBe(1);
  });
  it('a stale session token refreshes the session once and does not resend by itself', async () => {
    scenario = 'w403csrf';
    await open(8303);
    choose('Evidence', /register · version 1/);
    fireEvent.click(button('Approve register'));
    await screen.findByText('Press the button again.');
    await quiet();
    expect(writes().length).toBe(1);
    expect(sessionReads).toBeGreaterThan(0);
  });
});

describe('capture, dates and the corrected proof', () => {
  it('8310: an invalid reference never leaves the form; a valid one answered 422 shows the server field message and keeps what was typed', async () => {
    await open(8310);
    choose('Evidence', /register · version 1/);
    fireEvent.change(screen.getByLabelText(/Register reference/), { target: { value: '-x' } });
    expect(button('Capture the register').disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Register reference/), { target: { value: 'REG-1' } });
    fireEvent.click(button('Capture the register'));
    await screen.findByText(/That reference is already used/);
    expect((screen.getByLabelText(/Register reference/) as HTMLInputElement).value).toBe('REG-1');
    expect(writes().length).toBe(1);
  });
  it('8302: capture sends the case from the item, the reference and the chosen evidence; the new register shows only from the re-read', async () => {
    await open(8302, 'No register has been captured yet.');
    choose('Evidence', /register · version 1/);
    fireEvent.change(screen.getByLabelText(/Register reference/), { target: { value: 'REG-1' } });
    fireEvent.click(button('Capture the register'));
    await waitFor(() => expect(writes().length).toBe(1));
    const [request] = fetchStub.mock.calls.find(([q]) => q.method === 'POST')!;
    expect(new URL(request.url).pathname).toBe('/api/v1/projects/00000000-0000-4000-8000-000000008302/asset-registers');
    await waitFor(() => expect(screen.queryByText('No register has been captured yet.')).toBeNull());
  });
  it('8304: dates go as one multipart post with a file part and no hand-set content type', async () => {
    await open(8304);
    choose('Asset', /FA-002/, 'Record the dates');
    choose('How the fraction is decided', /Reviewed in-service date/, 'Record the dates');
    choose('Evidence', /proof · version 2/, 'Record the dates');
    expect(button('Record the dates').disabled).toBe(true);
    attach(pdf());
    await waitFor(() => expect(button('Record the dates').disabled).toBe(false));
    fireEvent.click(button('Record the dates'));
    await waitFor(() => expect(writes().length).toBe(1));
    const [request] = fetchStub.mock.calls.find(([q]) => q.method === 'POST')!;
    expect(request.headers.get('Content-Type')).toMatch(/^multipart\/form-data; boundary=/);
    await waitFor(() => expect(assetsLog().length).toBe(1));
    expect(assetsLog()[0]).toMatchObject({ route: 'dates' });
  });
  it('8304: a file that is not a PDF is refused before sending', async () => {
    await open(8304);
    attach(new File(['x'], 'photo.png', { type: 'image/png' }));
    await quiet();
    expect(button('Record the dates').disabled).toBe(true);
    expect(writes()).toEqual([]);
  });
  it('8307: Correct and resubmit needs a reason and a file, then sends the return ids from the read', async () => {
    await open(8307);
    fireEvent.change(screen.getByLabelText(/Why the proof is corrected/), { target: { value: 'The new proof' } });
    expect(button('Correct and resubmit').disabled).toBe(true);
    attach(pdf());
    await waitFor(() => expect(button('Correct and resubmit').disabled).toBe(false));
    fireEvent.click(button('Correct and resubmit'));
    await waitFor(() => expect(assetsLog().length).toBe(1));
    expect(assetsLog()[0]).toMatchObject({ route: 'opening' });
    const [request] = writes()[0];
    expect(new URL(request.url).pathname).toBe('/api/v1/work/8307/assets/opening-proof');
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
  });
});

describe('unknown stays unknown', () => {
  it('8311: a held schedule with unknown amounts never shows 0 beside the forms', async () => {
    await open(8311);
    expect(screen.getByRole('heading', { name: 'Review the asset register' })).toBeTruthy();
    expect(screen.queryByText(/^0(\.00)?$/)).toBeNull();
  });
});
