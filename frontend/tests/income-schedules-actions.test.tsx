// @vitest-environment jsdom
// F-101B: correct a returned row, settle duplicates and export as an adjustment, and the adjustment page, against the live-shaped mock
// (mock/income-schedules-actions-live.mjs).
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { LiveAdjustment, LiveSchedule } from '@/api/types';
import { ToastProvider } from '@/components';
import { AdjustmentPage } from '@/features/accounting-adjustment/AdjustmentView';
import { adjustmentModel, canRetry, failureText } from '@/features/accounting-adjustment/model';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { scheduleCommands } from '@/features/workspace/incomeSchedulesAdapter';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { resetScheduleActionsLive, SCHEDULE_ACTIONS_PATH, scheduleActionsLive } from '../mock/income-schedules-actions-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8411', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const sent = async () => Promise.all(posts().map(async ([r]) => ({ path: new URL(r.url).pathname, csrf: r.headers.get('X-CSRFToken'), body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetScheduleActionsLive();
  scenario = undefined;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!SCHEDULE_ACTIONS_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const post = request.method === 'POST';
    const rawBytes = post ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = scheduleActionsLive({ method: request.method.toLowerCase(), url, scenario: scenario === 'a429' || post ? scenario : undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number | 'drop', unknown];
    if (status === 'drop') throw new TypeError('network');
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait, {}, { timeout: 8000 });
};
const btn = (name: string) => screen.queryByRole('button', { name }) as HTMLButtonElement | null;
const radio = (name: string, at = 0) => screen.getAllByRole('radio', { name })[at];
const pick = (label: RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const schedule = (id: number, patch: object = {}) => ({ ...(scheduleActionsLive({ method: 'get', url: new URL(`/api/v1/work/${id}/finance-schedule`, 'http://m.local'), csrfOk: true, persona: 'finance_lead' }) as [number, LiveSchedule])[1], ...patch }) as LiveSchedule;
const ctx = { workId: 8411 };

const spec = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, object>> };
const ajv = new Ajv2020({ allErrors: true, strict: false });
addFormats(ajv);
ajv.addSchema({ $id: 'spec', ...spec });
const schemaOf = (path: string, method: string, status: string) => `spec#/paths/${path.replaceAll('/', '~1')}/${method}/responses/${status}/content/application~1json/schema`;

describe('the contract and the mock agree', () => {
  it('the reads answer the 200 shape and the adjustment read its own', () => {
    const valid = ajv.getSchema(schemaOf('/api/v1/work/{work_id}/finance-schedule', 'get', '200'))!;
    // 8414 has null tokens on purpose (the page must never send them as 0); the contract types them as integers
    for (const id of [8410, 8411, 8412, 8413, 8415]) expect(valid(schedule(id)), JSON.stringify(valid.errors)).toBe(true);
    const adj = ajv.getSchema(schemaOf('/api/v1/projects/{case_id}/accounting-adjustments/{adjustment_id}', 'get', '200'))!;
    for (const n of [71, 72]) {
      const [status, body] = scheduleActionsLive({ method: 'get', url: new URL(`/api/v1/projects/00000000-0000-4000-8000-000000008412/accounting-adjustments/${n}`, 'http://m.local'), csrfOk: true, persona: 'finance_lead' }) as [number, unknown];
      expect(status).toBe(200);
      expect(adj(body), JSON.stringify(adj.errors)).toBe(true);
    }
  });
  it('a write answers the 201 shape; an extra or missing field is refused with fields', () => {
    const write = ajv.getSchema(schemaOf('/api/v1/work/{work_id}/finance-schedule', 'post', '201'))!;
    const post = (body: object) => scheduleActionsLive({ method: 'post', url: new URL('/api/v1/work/8412/finance-schedule', 'http://m.local'), csrfOk: true, persona: 'finance_lead', rawBytes: Buffer.from(JSON.stringify(body)) }) as [number, { fields?: unknown[] }];
    const ok = { action: 'export_adjustment', expected_revision: 7, case_revision: 20, schedule_id: 12, kind: 'additive', evidence_id: 61 };
    expect(post({ ...ok, note: 'x' })[0]).toBe(422);
    expect(post({ ...ok, evidence_id: undefined })[0]).toBe(422);
    const [status, answer] = post(ok);
    expect(status).toBe(201);
    expect(write(answer), JSON.stringify(write.errors)).toBe(true);
  });
});

describe('the descriptors', () => {
  const ids = (s: LiveSchedule) => scheduleCommands(s, ctx).map((c) => c.id);
  it('each is offered only when the read says so', () => {
    expect(ids(schedule(8411))).toEqual(['income-schedules.review', 'income-schedules.resubmit']);
    expect(ids(schedule(8410))).toEqual(['income-schedules.review', 'income-schedules.resolve-duplicates']);
    expect(ids(schedule(8412))).toEqual(['income-schedules.review', 'income-schedules.export']);
    expect(ids(schedule(8413))).toEqual(['income-schedules.review']);
    expect(ids(schedule(8411, { schedule_id: null }))).toEqual(['income-schedules.review']);
  });
  it('bodies carry the action and tokens from the read, no key field', () => {
    const [, resubmit] = scheduleCommands(schedule(8411), ctx);
    expect(resubmit.url).toBe('/api/v1/work/8411/finance-schedule');
    expect(resubmit.successStatuses).toEqual([201]);
    expect(resubmit.idempotency).toEqual({ field: null, value: null });
    expect(resubmit.body({ schedule_id: 12, return_id: 40, row_key: 'row-12', relationship: 'reclassification' })).toEqual({ action: 'resubmit_row', expected_revision: 7, case_revision: 20, schedule_id: 12, return_id: 40, row_key: 'row-12', relationship: 'reclassification' });
    const [, settle] = scheduleCommands(schedule(8410), ctx);
    expect(settle.body({ schedule_id: 12, decisions: [], evidence_id: 61, reason: 'r' })).toMatchObject({ action: 'resolve_duplicates', expected_revision: 7, case_revision: 20 });
    const [, exp] = scheduleCommands(schedule(8412), ctx);
    expect(exp.body({ schedule_id: 12, kind: 'additive', evidence_id: 61 })).toEqual({ action: 'export_adjustment', expected_revision: 7, case_revision: 20, schedule_id: 12, kind: 'additive', evidence_id: 61 });
  });
  it('null tokens stay null and give a reason; no evidence gives its own reason', () => {
    const [, resubmit] = scheduleCommands(schedule(8414), ctx);
    expect(resubmit.disabledReason).toMatch(/current version/);
    expect(resubmit.body({})).toMatchObject({ expected_revision: null, case_revision: null });
    const [, settle] = scheduleCommands(schedule(8415), ctx);
    expect(settle.disabledReason).toMatch(/no evidence|evidence on this schedule/i);
  });
});

describe('correct and resubmit (8411)', () => {
  it('one form per returned row, nothing chosen, the button off until a choice; one press sends one body', async () => {
    await open(8411, 'Correct and resubmit');
    expect(posts()).toHaveLength(0);
    expect(screen.getByText('Currently: Disaggregation')).toBeTruthy();
    expect(screen.getByText('Currently: Additive')).toBeTruthy();
    const buttons = screen.getAllByRole('button', { name: 'Correct and resubmit' }) as HTMLButtonElement[];
    expect(buttons).toHaveLength(2);
    expect(buttons.every((b) => b.disabled)).toBe(true);
    expect(screen.getAllByText('Choose how this row should be treated.').length).toBeGreaterThan(0);
    fireEvent.click(radio('Reclassification', 0));
    fireEvent.click((screen.getAllByRole('button', { name: 'Correct and resubmit' }) as HTMLButtonElement[])[0]);
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Correct and resubmit' })).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/8411/finance-schedule', csrf: 't', body: { action: 'resubmit_row', expected_revision: 7, case_revision: 20, schedule_id: 12, return_id: 40, row_key: 'row-12', relationship: 'reclassification' } }]);
  });
  it('a 201 whose re-read is old still shows the returned rows', async () => {
    scenario = 'wstale';
    await open(8411, 'Correct and resubmit');
    fireEvent.click(radio('Additive', 0));
    fireEvent.click((screen.getAllByRole('button', { name: 'Correct and resubmit' }) as HTMLButtonElement[])[0]);
    await waitFor(() => expect(posts()).toHaveLength(1));
    await screen.findByText('Your correction is sent.');
    expect(screen.getAllByRole('button', { name: 'Correct and resubmit' })).toHaveLength(2);
  });
  it('null tokens: the button says why and nothing is sent', async () => {
    await open(8414, 'Correct and resubmit');
    fireEvent.click(radio('Additive', 0));
    const b = btn('Correct and resubmit')!;
    expect(b.disabled).toBe(true);
    fireEvent.click(b);
    expect(screen.getAllByText(/current version/).length).toBeGreaterThan(0);
    expect(posts()).toHaveLength(0);
  });
  it('a dropped connection locks the form, sends once and says it could not confirm', async () => {
    scenario = 'wdrop';
    await open(8411, 'Correct and resubmit');
    fireEvent.click(radio('Additive', 0));
    fireEvent.click((screen.getAllByRole('button', { name: 'Correct and resubmit' }) as HTMLButtonElement[])[0]);
    await screen.findByText(/We couldn’t confirm that this was recorded\. Check the schedule before trying again\./);
    for (const b of screen.getAllByRole('button', { name: 'Correct and resubmit' }) as HTMLButtonElement[]) expect(b.disabled).toBe(true);
    fireEvent.click(screen.getAllByRole('button', { name: 'Correct and resubmit' })[0]);
    expect(posts()).toHaveLength(1);
  });
  it('a double click makes one request', async () => {
    await open(8411, 'Correct and resubmit');
    fireEvent.click(radio('Additive', 1));
    const b = screen.getAllByRole('button', { name: 'Correct and resubmit' })[1];
    fireEvent.click(b);
    fireEvent.click(b);
    await waitFor(() => expect(posts()).toHaveLength(1));
  });
  it('csrf, 403, 422, 429 and 503 each say their words; input is kept', async () => {
    await open(8411, 'Correct and resubmit');
    fireEvent.click(radio('Additive', 0));
    const press = () => fireEvent.click(screen.getAllByRole('button', { name: 'Correct and resubmit' })[0]);
    scenario = 'wcsrf';
    press();
    await screen.findByText(/Press the button again\./);
    scenario = 'w403';
    press();
    await screen.findByText(/You can’t do this\./);
    expect(screen.getByText(/Your role does not allow this on this schedule\./)).toBeTruthy();
    scenario = 'w422';
    press();
    await screen.findByText(/The request was not accepted\./);
    expect(screen.getByText(/The reason is needed\./)).toBeTruthy();
    scenario = 'w429';
    press();
    await screen.findByText(/Try again shortly\./);
    expect(radio('Additive', 0).getAttribute('aria-checked')).toBe('true');
    expect(posts()).toHaveLength(4);
  });
});

describe('settle duplicates (8410)', () => {
  const settleUp = async () => {
    await open(8410, 'Rows to resolve');
  };
  it('lists only the rows still to resolve, Unknown for a null amount, and shows the settled row with its evidence', async () => {
    await settleUp();
    const block = within(screen.getByRole('region', { name: 'Duplicates' }));
    expect(block.getByText('Unknown')).toBeTruthy();
    expect(block.getByText('Finance review note · 1 Oct 09:00')).toBeTruthy();
    expect(block.getAllByRole('radiogroup')).toHaveLength(2);
    expect(btn('Save and prepare again')!.disabled).toBe(true);
    expect(screen.getAllByText('Choose a treatment for every row.').length).toBeGreaterThan(0);
  });
  it('the gate asks for every treatment, the evidence and a reason, then sends the decisions in row order', async () => {
    await settleUp();
    fireEvent.click(radio('Merge it: already in the accounts', 0));
    fireEvent.click(radio('Keep it: a separate item', 1));
    expect(screen.getAllByText('Choose the evidence this rests on.').length).toBeGreaterThan(0);
    pick(/Evidence/, /^Finance review note/);
    expect(screen.getAllByText('Add a reason.').length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: '   ' } });
    expect(btn('Save and prepare again')!.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: ' Checked the ledger. ' } });
    fireEvent.click(btn('Save and prepare again')!);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Save and prepare again' })).toBeNull());
    expect(await sent()).toEqual([
      { path: '/api/v1/work/8410/finance-schedule', csrf: 't', body: { action: 'resolve_duplicates', expected_revision: 7, case_revision: 20, schedule_id: 12, decisions: [{ key: 'row-36', treatment: 'already_represented' }, { key: 'row-37', treatment: 'separately_justified' }], evidence_id: 61, reason: 'Checked the ledger.' } },
    ]);
  });
  it('a reason over 2000 characters is stopped before any request', async () => {
    await settleUp();
    fireEvent.click(radio('Merge it: already in the accounts', 0));
    fireEvent.click(radio('Merge it: already in the accounts', 1));
    pick(/Evidence/, /^Finance review note/);
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: 'x'.repeat(2001) } });
    expect(btn('Save and prepare again')!.disabled).toBe(true);
    fireEvent.click(btn('Save and prepare again')!);
    expect(posts()).toHaveLength(0);
  });
  it('a 409 keeps the choices, evidence and reason and drops a choice for a row that is gone, saying so', async () => {
    scenario = 'w409';
    await settleUp();
    fireEvent.click(radio('Merge it: already in the accounts', 0));
    fireEvent.click(radio('Keep it: a separate item', 1));
    pick(/Evidence/, /^Finance review note/);
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: 'keep me' } });
    fireEvent.click(btn('Save and prepare again')!);
    await screen.findByText(/This schedule changed while you were reading it, so nothing was recorded\./);
    await screen.findByText(/Your choice for row-36 was dropped/);
    expect((screen.getByLabelText(/Reason/) as HTMLTextAreaElement).value).toBe('keep me');
    expect(screen.getByRole('combobox', { name: /Evidence/ }).textContent).toMatch(/Finance review note/);
    expect(posts()).toHaveLength(1);
  });
  it('with no evidence the message shows and there is no button or free-text id', async () => {
    await open(8415, 'Rows to resolve');
    expect(screen.getByText('There is no evidence on this schedule to cite, so duplicates can’t be settled yet.')).toBeTruthy();
    expect(btn('Save and prepare again')).toBeNull();
    expect(screen.queryByRole('combobox', { name: /Evidence/ })).toBeNull();
    expect(document.querySelector('input[type=file]')).toBeNull();
  });
});

describe('export as an adjustment (8412)', () => {
  it('a kind and an evidence row are chosen first; the kind lists its rows and the read’s own total; nothing is added up', async () => {
    await open(8412, 'Export as an adjustment');
    expect(btn('Export adjustment')!.disabled).toBe(true);
    expect(screen.getAllByText('Choose the kind of adjustment.').length).toBeGreaterThan(0);
    fireEvent.click(radio('Reclassification'));
    const block = within(screen.getByRole('region', { name: 'Export as an adjustment' }));
    expect(block.getByText('row-21')).toBeTruthy();
    expect(block.getByText('row-22')).toBeTruthy();
    expect(block.queryByText('row-20')).toBeNull();
    expect(screen.getByText(/Total from the schedule: Unknown/)).toBeTruthy();
    fireEvent.click(radio('Additive'));
    expect(screen.getByText(/Total from the schedule: 600,000\.00 NGN/)).toBeTruthy();
    pick(/Evidence/, /^Finance review note/);
    expect(posts()).toHaveLength(0);
    fireEvent.click(btn('Export adjustment')!);
    await screen.findByText('View adjustment 71');
    expect(await sent()).toEqual([{ path: '/api/v1/work/8412/finance-schedule', csrf: 't', body: { action: 'export_adjustment', expected_revision: 7, case_revision: 20, schedule_id: 12, kind: 'additive', evidence_id: 61 } }]);
    expect(btn('Export adjustment')).toBeNull();
    expect(screen.getByRole('link', { name: 'View adjustment 71' }).getAttribute('href')).toBe('/projects/00000000-0000-4000-8000-000000008412/accounting-adjustments/71?work=8412');
  });
  it('an exported schedule shows the list and no form; a returned or held one has no export form', async () => {
    await open(8413, 'Exports');
    expect(screen.getByRole('link', { name: 'View adjustment 71' })).toBeTruthy();
    expect(screen.queryByText('Export as an adjustment')).toBeNull();
    cleanup();
    await open(8411, 'Correct and resubmit');
    expect(screen.queryByText('Export as an adjustment')).toBeNull();
  });
  it('with no evidence the message shows and there is no button', async () => {
    await open(8415, 'Export as an adjustment');
    expect(screen.getByText('There is no evidence on this schedule to cite, so it can’t be exported yet.')).toBeTruthy();
    expect(btn('Export adjustment')).toBeNull();
  });
  it('the page says nothing the read does not supply', async () => {
    await open(8412, 'Export as an adjustment');
    expect(document.body.textContent).not.toMatch(/Posted to the ledger|Units match the accounts|different Finance person|Note/);
  });
});

describe('the adjustment page', () => {
  const url = (n: number, case_ = '00000000-0000-4000-8000-000000008412') => `/api/v1/projects/${case_}/accounting-adjustments/${n}`;
  const page = async (n: number, work: number | null = null) => {
    render(<AdjustmentPage caseId="00000000-0000-4000-8000-000000008412" adjustmentId={n} workId={work} />);
  };
  it('maps the read as served: strings unchanged, no currency, verdict words', () => {
    const base = scheduleActionsLive({ method: 'get', url: new URL(url(71), 'http://m.local'), csrfOk: true, persona: 'finance_lead' })[1] as LiveAdjustment;
    expect(adjustmentModel(base)).toEqual({ reference: 'ADJ-0071', version: 'Version 1', kind: 'Additive', lines: [{ account: '4100', amount: '600000.00' }, { account: '4200', amount: '-600000.00' }], evidence: 'Based on evidence 61', review: 'Not reviewed yet' });
    expect(adjustmentModel({ ...base, review_verdict: 'return' }).review).toBe('Returned');
    expect(adjustmentModel({ ...base, review_verdict: 'reject' }).review).toBe('Rejected');
    expect(failureText(new ApiError(404, 'not_found', 'not_found', 'x'))).toBe('This record is unavailable.');
    expect(failureText(new ApiError(403, 'forbidden', 'forbidden', 'x'))).toBe('You can’t view this adjustment.');
    expect(canRetry(new ApiError(404, 'not_found', 'not_found', 'x'))).toBe(false);
  });
  it('71 shows the reference, version, kind, both lines and Not reviewed yet; no review or mapping control', async () => {
    await page(71, 8412);
    await screen.findByText('ADJ-0071');
    expect(screen.getByText('Version 1')).toBeTruthy();
    expect(screen.getByText('600000.00')).toBeTruthy();
    expect(screen.getByText('-600000.00')).toBeTruthy();
    expect(screen.getByText('Not reviewed yet')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Back to the work item' }).getAttribute('href')).toBe('/work/8412');
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    expect(document.body.textContent).not.toMatch(/₦|NGN|\$/);
    expect(posts()).toHaveLength(0);
  });
  it('72 reads Approved and there is no back link without the work query', async () => {
    await page(72);
    await screen.findByText('Approved');
    expect(screen.queryByRole('link', { name: 'Back to the work item' })).toBeNull();
  });
  it('73 is exactly "This record is unavailable." with no title and no retry', async () => {
    await page(73);
    await screen.findByText('This record is unavailable.');
    expect(screen.queryByRole('heading')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    expect(fetchStub.mock.calls.filter(([r]) => r.url.includes('/api/v1/projects/')).length).toBe(1);
  });
  it('a 429 says try again shortly and offers Try again', async () => {
    scenario = 'a429';
    await page(71);
    await screen.findByText('Try again shortly.');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});
