// @vitest-environment jsdom
// F-108: the payroll import pages against the live-shaped mock (mock/payroll-import.mjs): the list and the start form, the request page's
// upload, refusal board, template and start, the matching rows, the report and the questions, and the rule that a person without payroll
// access sees nothing: no name, amount, provider or control, in the page, in storage, in an address or in the console.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import PayrollError from '@/app/projects/[caseId]/payroll/error';
import { ReportPage } from '@/features/finance/payroll/ReportPage';
import { RequestPage } from '@/features/finance/payroll/RequestPage';
import { RequestsPage } from '@/features/finance/payroll/RequestsPage';
import { RowsPage } from '@/features/finance/payroll/RowsPage';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { isPayrollImportStart, PAYROLL_IMPORT_PATH, payrollImportLive, resetPayrollImport } from '../mock/payroll-import.mjs';

const push = vi.fn();
vi.mock('next/navigation', () => ({ usePathname: () => '/projects/x/payroll', useRouter: () => ({ replace: vi.fn(), push, prefetch: vi.fn() }) }));

const CASE = '00000000-0000-4000-8000-000000009201';
const CASE2 = '00000000-0000-4000-8000-000000009202';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const SECRETS = /Ada Example|Bola Sample|Chidi Test|1,?200,?000|300,?000|31,?200,?000|12,?900,?000|44,?100,?000|Payroll provider|HR system|PAY-0010/;
let scenario: string | undefined;
let persona = 'hr';
let appended: [string, unknown][] = [];
// the request body of a multipart POST cannot be read back through a Request here: the parts the page appended are recorded instead
class RecordingFormData extends FormData {
  append(name: string, value: string | Blob, fileName?: string) {
    appended.push([name, value]);
    if (fileName === undefined) super.append(name, value as string);
    else super.append(name, value as Blob, fileName);
  }
}
const multipart = () => ({
  contentType: 'multipart/form-data; boundary=BND',
  bytes: Buffer.from(appended.map(([k, v]) => (typeof v === 'string' ? `--BND\r\nContent-Disposition: form-data; name="${k}"\r\n\r\n${v}\r\n` : `--BND\r\nContent-Disposition: form-data; name="${k}"; filename="${(v as File).name}"\r\n\r\nxx\r\n`)).join('') + '--BND--\r\n', 'latin1'),
});
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.map(([r]) => r).filter((r) => r.method === 'POST');
const urls = () => fetchStub.mock.calls.map(([r]) => r.url);

beforeEach(() => {
  resetScopedWriteLocks();
  resetPayrollImport();
  scenario = undefined;
  persona = 'hr';
  push.mockClear();
  appended = [];
  vi.stubGlobal('FormData', RecordingFormData);
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    url.pathname = url.pathname.replace(/^(\/api\/v1\/projects\/)00000000-0000-4000-8000-0000000092(\d\d)/, '$1P-92$2');
    const isPayroll = PAYROLL_IMPORT_PATH.test(url.pathname) || (request.method === 'POST' && url.pathname === '/api/v1/work');
    if (!isPayroll) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const isUpload = request.method === 'POST' && /\/inputs$/.test(url.pathname);
    const rawBytes = isUpload ? multipart().bytes : request.method === 'POST' ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    if (request.method === 'POST' && url.pathname === '/api/v1/work' && !isPayrollImportStart(rawBytes?.toString('utf8') ?? '')) return json(404, { code: 'not_found', message: 'x' });
    const reply = payrollImportLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona, rawBytes, contentType: isUpload ? multipart().contentType : (request.headers.get('content-type') ?? undefined) }) as [number | 'drop' | 'file', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    if (reply[0] === 'file') return new Response('a,b\n', { status: 200, headers: { 'Content-Type': 'application/octet-stream' } });
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

const wrap = (node: React.ReactNode) => render(<ToastProvider>{node}</ToastProvider>);
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const quiet = () => new Promise((r) => setTimeout(r, 30));
const nothingLeaks = () => {
  expect(document.body.innerHTML).not.toMatch(SECRETS);
  expect(JSON.stringify({ ...localStorage })).not.toMatch(SECRETS);
  expect(JSON.stringify({ ...sessionStorage })).not.toMatch(SECRETS);
  expect(urls().join(' ')).not.toMatch(/Ada|Bola|Chidi|r-1|r-2|r-3|1200000/);
};

/** Fills the start form the way a person does: typed text, a month from the calendar, and options from the lists. Returns the month chosen. */
function fillRequest(form: HTMLElement, who: { first: string; second: string }) {
  fireEvent.change(within(form).getByLabelText('Reference'), { target: { value: 'PAY-0011' } });
  fireEvent.change(within(form).getByLabelText('Entity'), { target: { value: 'PSL' } });
  fireEvent.click(within(form).getByRole('button', { name: /Period/ }));
  const month = document.querySelector<HTMLElement>('[data-month$="-11"]')!;
  fireEvent.click(month);
  const choose = (name: string, option: string) => {
    fireEvent.click(within(form).getByRole('combobox', { name }));
    fireEvent.click(screen.getByRole('option', { name: option }));
  };
  choose('Currency', 'Nigerian naira');
  choose('First provider', who.first);
  choose('Second provider', who.second);
  return month.getAttribute('data-month')!;
}

describe('the list and the start form', () => {
  it('lists the requests and starts one: one POST with the contract keys, then opens it', async () => {
    wrap(<RequestsPage caseId={CASE} />);
    await screen.findByText('PAY-0010');
    const form = screen.getByRole('form', { name: 'New payroll request' });
    const period = fillRequest(form, { first: 'Payroll provider', second: 'HR system' });
    fireEvent.click(within(form).getByRole('combobox', { name: 'Payroll need' }));
    fireEvent.click(screen.getByRole('option', { name: /version 1/ }));
    expect(within(form).queryByLabelText('Evidence number')).toBeNull();
    expect(within(form).queryByLabelText('Currency')).toBeTruthy();
    fireEvent.click(button('Start a payroll request'));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(posts()).toHaveLength(1);
    const body = JSON.parse(await posts()[0].clone().text());
    expect(Object.keys(body).sort()).toEqual(['evidence_id', 'metadata', 'reference', 'revision']);
    expect(body.metadata).toEqual({ entity: 'PSL', period, currency: 'NGN', providers: ['Payroll provider', 'HR system'], purpose: 'bu_staff_cost' });
    expect(push.mock.calls[0][0]).toMatch(/\/payroll\/\d+$/);
  });

  it('is held until a need is chosen; nothing is preselected', async () => {
    wrap(<RequestsPage caseId={CASE} />);
    await screen.findByText('PAY-0010');
    const form = screen.getByRole('form', { name: 'New payroll request' });
    expect(within(form).getByRole('combobox', { name: 'Payroll need' }).textContent).toMatch(/Choose a recorded need/);
    fillRequest(form, { first: 'Payroll provider', second: 'HR system' });
    expect((button('Start a payroll request') as HTMLButtonElement).disabled).toBe(true);
    expect(posts()).toHaveLength(0);
  });

  it('a read that serves no needs asks for no evidence number and holds the request', async () => {
    wrap(<RequestsPage caseId="00000000-0000-4000-8000-000000009202" />);
    await screen.findByText('PAY-0010');
    const form = screen.getByRole('form', { name: 'New payroll request' });
    expect(within(form).queryByLabelText('Evidence number')).toBeNull();
    expect(within(form).queryByRole('combobox', { name: 'Payroll need' })).toBeNull();
    expect(screen.getByText(/payroll needs are not available yet/)).toBeTruthy();
    expect((button('Start a payroll request') as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps what was typed on a 409 and sends nothing again', async () => {
    scenario = 'w409';
    wrap(<RequestsPage caseId={CASE} />);
    await screen.findByText('PAY-0010');
    const form = screen.getByRole('form', { name: 'New payroll request' });
    fillRequest(form, { first: 'Payroll provider', second: 'HR system' });
    fireEvent.click(within(form).getByRole('combobox', { name: 'Payroll need' }));
    fireEvent.click(screen.getByRole('option', { name: /version 1/ }));
    fireEvent.click(button('Start a payroll request'));
    await screen.findByText(/This changed while you were working/);
    expect((within(form).getByLabelText('Reference') as HTMLInputElement).value).toBe('PAY-0011');
    expect(posts()).toHaveLength(1);
    expect(push).not.toHaveBeenCalled();
  });

  it('a member without the payroll grant sees the refusal and nothing else', async () => {
    persona = 'pm';
    wrap(<RequestsPage caseId={CASE} />);
    await screen.findByText('Payroll is restricted. You aren’t admitted to this payroll record.');
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByText(/No payroll requests/)).toBeNull();
    expect(document.querySelector('form')).toBeNull();
    nothingLeaks();
  });

  it('an outsider and an absent record read the same words', async () => {
    persona = 'none';
    const first = wrap(<RequestPage caseId={CASE} requestSegment="1" />);
    await screen.findByText('This payroll record wasn’t found.');
    const outsider = first.container.innerHTML;
    cleanup();
    persona = 'hr';
    const second = wrap(<RequestPage caseId={CASE} requestSegment="999" />);
    await screen.findByText('This payroll record wasn’t found.');
    expect(second.container.innerHTML).toBe(outsider);
  });
});

describe('the request page', () => {
  const open = async () => {
    wrap(<RequestPage caseId={CASE} requestSegment="1" />);
    await screen.findByText('Provider files');
    await screen.findAllByText('Problems');
  };
  const choose = (name: string, size = 10) => {
    const file = new File(['x'.repeat(size)], name, { type: 'text/csv' });
    const input = document.querySelector('input[type=file]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [file] } });
  };

  it('draws one row per provider file with version, state and the held rows from the protected read', async () => {
    await open();
    expect(screen.getAllByText(/Payroll provider · version 1|HR system · version 1/)).toHaveLength(2);
    expect(screen.getAllByText('Held').length).toBeGreaterThan(0);
    expect(screen.getByText('row_held')).toBeTruthy();
    expect(screen.getByText('Bola Sample')).toBeTruthy();
    expect(screen.getByText('Chidi Test')).toBeTruthy();
    expect(screen.getAllByText('Unknown').length).toBeGreaterThan(0);
    expect(screen.getByText('300,000.00')).toBeTruthy();
    await screen.findByRole('button', { name: 'Continue to matching · 1 row' });
  });

  it('sends one multipart upload with the contract fields and no Content-Type of its own', async () => {
    await open();
    choose('may.csv');
    fireEvent.click(button('Upload file'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const request = posts()[0];
    expect(request.headers.get('content-type')).toMatch(/^multipart\/form-data; boundary=/);
    expect(request.headers.get('X-CSRFToken')).toBe('t');
    expect(appended.map(([k]) => k).sort()).toEqual(['file', 'operation_key', 'provider', 'revision']);
  });

  it('sends nothing for a file over the limit or in a format the provider does not list', async () => {
    await open();
    choose('big.csv', 11 * 1024 * 1024);
    expect(posts()).toHaveLength(0);
    choose('may.exe');
    expect(posts()).toHaveLength(0);
    expect(button('Upload file').disabled).toBe(true);
  });

  it('shows the file error board for a refused file, with the sentence only because the API said it was refused', async () => {
    await open();
    choose('bad.csv');
    fireEvent.click(button('Upload file'));
    const board = await screen.findByRole('region', { name: 'This file wasn’t imported' });
    expect(within(board).getByText('The sheet Inputs was not found in the file.')).toBeTruthy();
    expect(within(board).getByText('Nothing was imported and nothing was changed.')).toBeTruthy();
    expect(within(board).getByText('What we expected: a sheet called Inputs.')).toBeTruthy();
    expect(within(board).getByRole('button', { name: 'Upload again' })).toBeTruthy();
    expect(within(board).getAllByRole('button', { name: /Download template/ }).length).toBeGreaterThan(0);
    expect(within(board).queryByText(/What we found/)).toBeNull();
  });

  it('downloads the template for a listed format only', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    (URL as unknown as { createObjectURL: () => string }).createObjectURL = () => 'blob:x';
    (URL as unknown as { revokeObjectURL: () => void }).revokeObjectURL = () => undefined;
    await open();
    expect(screen.queryByRole('button', { name: 'Download template (xlsx)', hidden: false })).not.toBeNull();
    expect(screen.queryAllByRole('button', { name: 'Download template (json)' })).toHaveLength(1);
    fireEvent.click(screen.getAllByRole('button', { name: 'Download template (json)' })[0]);
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(urls().some((u) => /template\?provider=Payroll(%20|\+)provider&format=json/.test(u))).toBe(true);
    expect(document.body.innerHTML).not.toMatch(/provider,period,amount/);
  });

  it('does not repeat an upload whose answer was lost, and says to check the page', async () => {
    await open();
    scenario = 'wdrop';
    choose('may.csv');
    fireEvent.click(button('Upload file'));
    await screen.findByRole('alert');
    expect(screen.getByRole('alert').textContent).toBe('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(posts()).toHaveLength(1);
    await quiet();
    expect(posts()).toHaveLength(1);
    expect(button('Upload file').disabled).toBe(true);
  });

  it('starts matching once on a double press, with the start-choices revision and a fresh key, then opens the work item', async () => {
    await open();
    const go = await screen.findByRole('button', { name: /^Continue to matching/ });
    fireEvent.click(go);
    fireEvent.click(go);
    await waitFor(() => expect(push).toHaveBeenCalledWith('/work/9201'));
    expect(posts()).toHaveLength(1);
    const body = JSON.parse(await posts()[0].clone().text());
    expect(body).toMatchObject({ line: 'finance-payroll/v1', case_id: CASE, case_revision: 41, intake: { request_id: 1, inputs: { input_ids: [11, 12], hr_snapshot_id: null } } });
    expect(typeof body.idempotency_key).toBe('string');
    expect(body.intake.inputs).not.toHaveProperty('expected_revision');
  });
});

describe('the matching rows', () => {
  it('draws the served counts only for the keys sent, and the rows', async () => {
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Ada Example');
    const counts = screen.getByLabelText('Match counts');
    expect(within(counts).getByText('Matched')).toBeTruthy();
    expect(within(counts).getByText('136')).toBeTruthy();
    expect(screen.getByText('Ready')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Left 30 Sep|paid after leaving/);
    expect((await screen.findAllByRole('button', { name: 'Compare the two names' })).length).toBe(2);
  });

  it('clears counts and name controls when the first page answers 403', async () => {
    wrap(<RowsPage caseId={CASE2} kind="run" idSegment="402" workSegment="9202" />);
    await screen.findByText('Payroll is restricted. You aren’t admitted to this payroll record.');
    expect(screen.queryByLabelText('Match counts')).toBeNull();
    expect(screen.queryByText('Ada Example')).toBeNull();
    expect(urls().some((u) => /name-checks/.test(u))).toBe(false);
  });

  it.each([401, 403, 404])('drops rows and names when restoration answers %i', async (status) => {
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Name checks');
    fetchStub.mockResolvedValueOnce(json(status, { code: 'denied', message: 'Unavailable' }));
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(screen.queryByText('Ada Example')).toBeNull());
    expect(screen.queryByLabelText('Match counts')).toBeNull();
    expect(screen.queryByText('Name checks')).toBeNull();
  });

  it.each([[403, true], [403, false], [404, true], [404, false]] as const)('never masks a %i with a transient sibling (denial first %s)', async (status, first) => {
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Name checks');
    const denied = () => json(status, { code: 'denied', message: 'Unavailable' });
    const transient = () => status === 403 ? json(503, {}) : Promise.reject(new TypeError('offline'));
    fetchStub.mockImplementation(async request => {
      const isDenial = request.url.includes('working-rows');
      if (isDenial !== first) await new Promise(resolve => setTimeout(resolve, 15));
      return isDenial ? denied() : transient();
    });
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(screen.queryByText('Ada Example')).toBeNull());
    expect(screen.queryByLabelText('Match counts')).toBeNull();
  });

  it('discards all loaded pages and checks when a later page denies access', async () => {
    const real = fetchStub.getMockImplementation()!;
    let page = 0;
    fetchStub.mockImplementation(async (request) => {
      if (!request.url.includes('working-rows')) return real(request);
      page++;
      if (page === 3) return json(403, { code: 'forbidden', message: 'Unavailable' });
      const data = await (await real(request)).json();
      if (page === 2) data.rows = [{ ...data.rows[0], position: 99, employee: 'Later employee' }];
      return json(200, { ...data, next_page: page + 1 });
    });
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Name checks');
    fireEvent.click(screen.getByRole('button', { name: 'Show more rows' }));
    await screen.findByText('Later employee');
    fireEvent.click(screen.getByRole('button', { name: 'Show more rows' }));
    await screen.findByText(/Payroll is restricted/);
    expect(screen.queryByText('Later employee')).toBeNull();
    expect(screen.queryByText('Ada Example')).toBeNull();
    expect(screen.queryByText('Name checks')).toBeNull();
    expect(screen.queryByLabelText('Match counts')).toBeNull();
  });

  it.each(['run', 'request'])('rejects a different %s before showing counts or enabling attestations', async (field) => {
    const real = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (request) => {
      const response = await real(request);
      if (!request.url.includes('payroll-operations')) return response;
      expect(new URL(request.url).searchParams.get('run_id')).toBe('402');
      const data = await response.json();
      if (field === 'run') data.working[1].id = 403;
      else data.request_id = 2;
      return json(200, data);
    });
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('This matching run is unavailable for this work item.');
    expect(screen.queryByLabelText('Match counts')).toBeNull();
    expect(screen.queryByText('Ada Example')).toBeNull();
    expect(urls().some((url) => url.includes('name-checks'))).toBe(false);
  });

  it('shows the Finance reader the refusal for the run rows and the input rows, and nothing else', async () => {
    persona = 'finance_lead';
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment={null} />);
    await screen.findByText('Payroll is restricted. You aren’t admitted to this payroll record.');
    nothingLeaks();
    cleanup();
    wrap(<RowsPage caseId={CASE} kind="input" idSegment="12" workSegment={null} />);
    await screen.findByText('Payroll is restricted. You aren’t admitted to this payroll record.');
    nothingLeaks();
    expect(urls().some((u) => /name-checks|hr-disclosures/.test(u))).toBe(false);
  });

  it('compares names with the contract body and offers the difference once', async () => {
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Name checks');
    const second = screen.getByText(/Row 3 · Bola Sample/).closest('li') as HTMLElement;
    fireEvent.click(within(second).getByRole('button', { name: 'Compare the two names' }));
    await within(second).findByText('Names differ');
    const body = JSON.parse(await posts()[0].clone().text());
    expect(Object.keys(body).sort()).toEqual(['input_id', 'revision', 'row_key', 'run_id']);
    expect(body).toMatchObject({ run_id: 402, input_id: 12, row_key: 'r-2' });
    fireEvent.click(within(second).getByRole('button', { name: 'Send the difference to HR' }));
    await within(second).findByText('Sent to HR');
    expect(posts()).toHaveLength(2);
    expect(within(second).queryByRole('button', { name: 'Send the difference to HR' })).toBeNull();
  });

  it('draws no name check when it is not configured', async () => {
    wrap(<RowsPage caseId="00000000-0000-4000-8000-000000009203" kind="run" idSegment="402" workSegment={null} />);
    await screen.findByText('Ada Example');
    await quiet();
    expect(screen.queryByText('Name checks')).toBeNull();
  });
});

describe('the report and the questions (Finance)', () => {
  const report = async (id = '501') => {
    persona = 'finance_lead';
    wrap(<ReportPage caseId={CASE} publicationSegment={id} />);
    await screen.findByText('Total (eligible)');
  };

  it('shows units, the eligible total and the restricted note; never reads rows, name checks or HR snapshots', async () => {
    await report();
    expect(screen.getAllByText('2026-10 staff costs by business unit').length).toBeGreaterThan(0);
    expect(screen.getByText('31,200,000.00')).toBeTruthy();
    expect(screen.getByText('44,100,000.00')).toBeTruthy();
    expect(screen.getByText('Individual pay is restricted.')).toBeTruthy();
    expect(screen.queryByText(/Staff count|Staff$/)).toBeNull();
    await screen.findByText('Questions to HR');
    expect(urls().some((u) => /working-rows|name-checks|hr-disclosures/.test(u))).toBe(false);
  });

  it.each([403, 404])('rechecks a readable report only once when questions keep returning %i', async status => {
    const send = fetchStub.getMockImplementation()!;
    let resume!: () => void;
    const refresh = new Promise<void>(resolve => { resume = resolve; });
    let questions = 0;
    fetchStub.mockImplementation(async request => {
      // Let the loading state unmount Questions before the refreshed aggregate arrives.
      if (questions && request.url.endsWith('/reports/501')) await refresh;
      if (!request.url.includes('/payroll/questions')) return send(request);
      // Bound the failure path too, so a regression cannot spin the test runner.
      if (++questions > 2) return json(503, {});
      return json(status, { code: status === 403 ? 'forbidden' : 'not_found', message: 'Unavailable' });
    });
    persona = 'finance_lead';
    wrap(<ReportPage caseId={CASE} publicationSegment="501" />);
    await waitFor(() => expect(urls().filter(url => url.endsWith('/reports/501'))).toHaveLength(2));
    expect(screen.queryByText('Total (eligible)')).toBeNull();
    await act(async () => resume());
    await screen.findByText(status === 403 ? /Payroll is restricted/ : /This payroll record wasn’t found/);
    await quiet();
    expect(urls().filter(url => url.endsWith('/reports/501'))).toHaveLength(2);
    expect(questions).toBe(2);
    expect(screen.getByText('44,100,000.00')).toBeTruthy();
    expect(screen.queryByText('Questions to HR')).toBeNull();
  });

  it('clears the report when the verification read after a question is denied', async () => {
    await report();
    await screen.findByText('Questions to HR');
    const send = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(request => request.method === 'GET'
      ? Promise.resolve(json(403, { code: 'denied', message: 'Unavailable' })) : send(request));
    fireEvent.click(button('Send to HR'));
    await waitFor(() => expect(screen.queryByText('Total (eligible)')).toBeNull());
    expect(screen.queryByText('44,100,000.00')).toBeNull();
  });

  it.each([401, 403, 404])('clears costs and questions after a denied write (%i)', async status => {
    await report();
    await screen.findByText('Questions to HR');
    fetchStub.mockImplementation(async () => json(status, { code: 'denied', message: 'Unavailable' }));
    fireEvent.click(button(status === 404 ? 'Send to HR' : 'Confirm you received this report'));
    await waitFor(() => expect(screen.queryByText('Total (eligible)')).toBeNull());
    expect(screen.queryByText('44,100,000.00')).toBeNull();
    expect(screen.queryByText('Questions to HR')).toBeNull();
  });

  it('confirms receipt with exactly one POST of the report revision and says it from the re-read', async () => {
    await report();
    const go = button('Confirm you received this report');
    fireEvent.click(go);
    fireEvent.click(go);
    await screen.findByText('You confirmed you received this report.');
    const ack = posts().filter((r) => /reports\/501$/.test(r.url));
    expect(ack).toHaveLength(1);
    expect(JSON.parse(await ack[0].clone().text())).toEqual({ revision: 3 });
    expect(posts().some((r) => /aggregate-receipt/.test(r.url))).toBe(false);
    expect(screen.queryByRole('button', { name: 'Confirm you received this report' })).toBeNull();
  });

  it('draws no confirm button when the API did not allow it', async () => {
    await report('502');
    expect(screen.queryByRole('button', { name: 'Confirm you received this report' })).toBeNull();
    expect(screen.getByText('You confirmed you received this report.')).toBeTruthy();
  });

  it('asks from the closed topics, and draws only the buttons each question’s flags allow', async () => {
    await report();
    await screen.findByRole('form', { name: 'Ask HR a question' });
    expect(document.querySelector('textarea')).toBeNull();
    const first = (await screen.findByText('Is the coverage complete?', { selector: 'h3' })).closest('li') as HTMLElement;
    expect(within(first).getByRole('button', { name: 'Send to HR' })).toBeTruthy();
    expect(within(first).getByRole('button', { name: 'Cancel question' })).toBeTruthy();
    expect(within(first).queryByRole('button', { name: 'Mark as received' })).toBeNull();
    const second = screen.getByText('Which basis was used?').closest('li') as HTMLElement;
    expect(within(second).getByRole('button', { name: 'Mark as received' })).toBeTruthy();
    expect(within(second).queryByRole('button', { name: 'Send to HR' })).toBeNull();
    fireEvent.click(within(first).getByRole('button', { name: 'Send to HR' }));
    await within(first).findByText('Sent to HR');
    expect(JSON.parse(await posts()[0].clone().text())).toMatchObject({ head: 1, action: 'dispatched', revision: 3 });
  });

  it('draws no ask control and no empty sentence for a reader who cannot ask', async () => {
    persona = 'hr';
    wrap(<ReportPage caseId={CASE} publicationSegment="501" />);
    await screen.findByText('Total (eligible)');
    await screen.findByText('Questions to HR');
    expect(screen.queryByRole('form', { name: 'Ask HR a question' })).toBeNull();
  });

  it('a member without access sees the refusal and no payroll text', async () => {
    persona = 'pm';
    wrap(<ReportPage caseId={CASE} publicationSegment="501" />);
    await screen.findByText('Payroll is restricted. You aren’t admitted to this payroll record.');
    nothingLeaks();
  });
});

describe('leaks', () => {
  it('writes nothing about a row to the console, storage or the address bar across the error cases', async () => {
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => undefined));
    for (const s of ['403', '404', '503', 'w409', 'w503', 'w500']) {
      scenario = s;
      wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
      await quiet();
      await quiet();
      cleanup();
    }
    scenario = undefined;
    wrap(<RowsPage caseId={CASE} kind="run" idSegment="402" workSegment="9201" />);
    await screen.findByText('Ada Example');
    cleanup();
    const logged = spies.flatMap((s) => s.mock.calls).flat().join(' ');
    expect(logged).not.toMatch(/Ada|Bola|Chidi|777|1200000/);
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toMatch(SECRETS);
    expect(urls().join(' ')).not.toMatch(/Ada|Bola|Chidi|r-1|r-2|1200000/);
  });

  it('the error boundary prints nothing of what was thrown', () => {
    wrap(<PayrollError error={new Error('Ada Example was paid 1,200,000')} reset={() => undefined} />);
    expect(document.body.textContent).not.toMatch(/Ada|1,200,000/);
    expect(screen.getByText('We couldn’t show this page. Try again.')).toBeTruthy();
  });

  it('a signed-out read shows the sign-in link and no payroll text', async () => {
    scenario = '401';
    wrap(<RequestsPage caseId={CASE} />);
    const link = await screen.findByRole('link', { name: 'Sign in' });
    expect(link.getAttribute('href')).toContain('/sign-in?next=');
    nothingLeaks();
  });
});
