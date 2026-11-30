// @vitest-environment jsdom
// F-109 SCR-37 against the contract mock (mock/payroll-corrections.mjs, 1.24 shapes): the fetch stub stands in for the backend and
// records every request, so the tests prove what is sent (one request per press, the same key after a lost answer) and what is shown.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// @ts-expect-error plain ESM module without type declarations
import { payrollCorrectionsLive, resetPayrollCorrections } from '../mock/payroll-corrections.mjs';
import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { PayrollCorrectionsView } from '@/features/payroll-corrections/PayrollCorrectionsView';

vi.mock('next/navigation', () => ({ usePathname: () => '/x', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn(), back: vi.fn() }) }));

const CASE = '00000000-0000-4000-8000-000000009300';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
type Call = { method: string; path: string; body: Record<string, unknown> | null };
let persona = 'hr_lead';
let scenario: string | undefined;
let calls: Call[];
let gate: Promise<void> | null;

const TOKEN = 'tok';
beforeEach(() => {
  persona = 'hr_lead';
  scenario = undefined;
  calls = [];
  gate = null;
  resetPayrollCorrections();
  setCsrfToken(TOKEN);
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const raw = request.method === 'POST' ? await request.text() : '';
      calls.push({ method: request.method, path: url.pathname + url.search, body: raw ? JSON.parse(raw) : null });
      if (request.method === 'POST' && gate) await gate;
      const path = url.pathname.replace('/projects/00000000-0000-4000-8000-000000009300', '/projects/P-9300');
      url.pathname = path;
      const reply = payrollCorrectionsLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('x-csrftoken') === TOKEN, persona, rawBytes: Buffer.from(raw) });
      if (reply[0] === 'drop') throw new TypeError('Failed to fetch');
      return json(reply[0], reply[1]);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const posts = () => calls.filter((c) => c.method === 'POST');
const open = async () => {
  render(
    <ToastProvider>
      <PayrollCorrectionsView caseId={CASE} />
    </ToastProvider>,
  );
  await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull());
};
const pick = async (word: string) => {
  fireEvent.click(screen.getByRole('radio', { name: word }));
};
async function chooseAll(verdict = 'Approve') {
  fireEvent.click(await screen.findByRole('button', { name: /Correction #14/ }));
  await screen.findByText('PSL-NG');
  await pick(verdict);
  fireEvent.click(screen.getByRole('combobox', { name: /Proof/ }));
  fireEvent.click(await screen.findByRole('option', { name: /Evidence 301/ }));
}
const record = () => screen.getByRole('button', { name: 'Record decision' });

describe('HR Lead', () => {
  it('lists the waiting corrections with dates and an as-of line, and nothing the API does not give', async () => {
    await open();
    expect(screen.getByText('Correction #14')).toBeTruthy();
    expect(screen.getByText('Requested 10 Nov')).toBeTruthy();
    expect(screen.getByText('Requested 08 Nov')).toBeTruthy();
    expect(screen.getAllByText('Waiting for you')).toHaveLength(2);
    expect(screen.getByText(/^As of /)).toBeTruthy();
    const text = document.body.textContent ?? '';
    for (const banned of ['S-●●●', '3 corrections', 'Note', 'Proof: signed']) expect(text).not.toContain(banned);
    expect(calls.some((c) => /snapshots|finance-acknowledgement/.test(c.path))).toBe(false);
    expect(screen.queryByText('Confirm receipt')).toBeNull();
  });

  it('shows the disclosure and enables Record decision only after a verdict and a proof', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: /Correction #14/ }));
    await screen.findByText('PSL-NG');
    expect(screen.getByText('2026-10')).toBeTruthy();
    expect(screen.getByText(/Employee ID, Business unit, Effective from, Role/)).toBeTruthy();
    expect((record() as HTMLButtonElement).disabled).toBe(true);
    await pick('Approve');
    expect((record() as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: /Proof/ }));
    fireEvent.click(await screen.findByRole('option', { name: /Evidence 301/ }));
    expect((record() as HTMLButtonElement).disabled).toBe(false);
  });

  it('sends one decision per press, re-reads, and says it only from the re-read', async () => {
    await open();
    await chooseAll('Return');
    let release!: () => void;
    gate = new Promise((r) => (release = r));
    const button = record();
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(screen.queryByText(/Decision recorded/)).toBeNull();
    release();
    await screen.findByText('Decision recorded: Returned');
    expect(posts()).toHaveLength(1);
    expect(posts()[0].body).toMatchObject({ action: 'decide_correction', revision: 7, request_id: 14, verdict: 'return', successor_id: null, evidence_id: 301 });
    expect(screen.queryByRole('button', { name: /Correction #14/ })).toBeNull();
    expect(screen.getByRole('button', { name: /Correction #13/ })).toBeTruthy();
  });

  it('re-sends the same key after a lost answer, then uses a new one after an answer', async () => {
    scenario = 'wdrop';
    await open();
    await chooseAll();
    fireEvent.click(record());
    await screen.findByText('We couldn’t confirm. Check before trying again.');
    scenario = undefined;
    fireEvent.click(record());
    await screen.findByText('Decision recorded: Approved');
    const keys = posts().map((p) => p.body?.operation_key);
    expect(posts()).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it('keeps the verdict and says so on a 409, with no success message', async () => {
    scenario = 'stale';
    await open();
    await chooseAll('Reject');
    fireEvent.click(record());
    await screen.findByText('This changed while you were looking. Check it and decide again.');
    expect((screen.getByRole('radio', { name: 'Reject' }) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByText(/Decision recorded/)).toBeNull();
    await waitFor(() => expect(calls.filter((c) => c.method === 'GET' && c.path.endsWith('/hr-disclosures')).length).toBeGreaterThan(1));
    // the next attempt carries the new revision and a new key
    await waitFor(() => expect((record() as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(record());
    await screen.findByText('Decision recorded: Rejected');
    expect(posts()[1].body?.revision).toBe(8);
    expect(posts()[1].body?.operation_key).not.toBe(posts()[0].body?.operation_key);
  });

  it('does not claim the new state when the re-read fails', async () => {
    scenario = 'reread_fails';
    await open();
    await chooseAll();
    fireEvent.click(record());
    await screen.findByText('Recorded. We couldn’t refresh the list.');
    expect(screen.queryByText(/Decision recorded/)).toBeNull();
  });

  it('asks for a second press after a csrf failure and does not show the no-access state', async () => {
    scenario = 'w403csrf';
    await open();
    await chooseAll();
    fireEvent.click(record());
    await screen.findByText(/Press the button again/);
    expect(screen.queryByText('This isn’t available to you.')).toBeNull();
  });

  it('disables the controls with a reason when the read has no decide_correction', async () => {
    scenario = 'noaction';
    await open();
    fireEvent.click(screen.getByRole('button', { name: /Correction #14/ }));
    await screen.findByText('PSL-NG');
    expect(screen.getByText('You can’t decide corrections here')).toBeTruthy();
    expect((record() as HTMLButtonElement).disabled).toBe(true);
    for (const r of screen.getAllByRole('radio')) expect((r as HTMLInputElement).disabled).toBe(true);
  });

  it('says there is no proof when none is served', async () => {
    scenario = 'noproofs';
    await open();
    fireEvent.click(screen.getByRole('button', { name: /Correction #14/ }));
    await screen.findByText('PSL-NG');
    expect(screen.getByText('No proof is available to attach.')).toBeTruthy();
    expect((record() as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the empty state', async () => {
    scenario = 'empty';
    await open();
    expect(screen.getByText('No corrections are waiting for you.')).toBeTruthy();
  });
});

describe('no access', () => {
  it('shows one sentence and no payroll value, for any status that means not yours', async () => {
    persona = 'pm';
    await open();
    expect(screen.getByRole('heading', { name: 'This isn’t available to you.' })).toBeTruthy();
    const text = document.body.textContent ?? '';
    for (const word of ['PSL-NG', '2026-10', 'Correction', 'Employee', 'waiting']) expect(text).not.toContain(word);
    expect(posts()).toHaveLength(0);
  });
  it('reads a 404 the same way', async () => {
    scenario = '404';
    await open();
    expect(screen.getByRole('heading', { name: 'This isn’t available to you.' })).toBeTruthy();
  });
});

describe('named Finance reader', () => {
  beforeEach(() => {
    persona = 'finance_lead';
  });
  it('shows the export, pages of rows, Partial, 30 rows and Not recorded for a null pay', async () => {
    await open();
    await screen.findByText('HR export awaiting your confirmation');
    await screen.findByRole('table');
    expect(screen.getByText('Partial')).toBeTruthy();
    expect(screen.getByText('30 rows')).toBeTruthy();
    expect(screen.getByText('As of')).toBeTruthy();
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(26);
    expect(screen.getAllByText('Not recorded')).toHaveLength(1);
    expect(screen.queryByText('No corrections are waiting for you.')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(6));
    expect(calls.some((c) => c.path.endsWith('rows?page=2'))).toBe(true);
    expect(screen.queryByRole('button', { name: 'Next page' })).toBeNull();
  });
  it('words unknown completeness as Not known', async () => {
    scenario = 'unknown';
    await open();
    await screen.findByText('Not known');
  });
  it('sends exactly {snapshot_id, revision}, re-reads, and says Receipt recorded from the receipt', async () => {
    await open();
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm receipt' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm receipt' })).toBeNull());
    expect(posts()).toHaveLength(1);
    expect(posts()[0].path).toBe('/api/v1/work/9301/department-handoff/finance-acknowledgement');
    expect(posts()[0].body).toEqual({ snapshot_id: 201, revision: 3 });
    await waitFor(() => expect(screen.getAllByText('Receipt recorded').length).toBeGreaterThan(0));
  });
  it('shows no tick when the receipt stays null, and does not offer a second press', async () => {
    scenario = 'receipt_null';
    await open();
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm receipt' }));
    await screen.findByText(/receipt isn’t showing yet/);
    expect(screen.queryByText('Receipt recorded')).toBeNull();
    expect((screen.getByRole('button', { name: 'Confirm receipt' }) as HTMLButtonElement).disabled).toBe(true);
  });
  it('locks after a lost answer', async () => {
    scenario = 'wdrop';
    await open();
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm receipt' }));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect((screen.getByRole('button', { name: 'Confirm receipt' }) as HTMLButtonElement).disabled).toBe(true);
    expect(posts()).toHaveLength(1);
  });
  it('shows no-access inside the section only when the rows are refused', async () => {
    scenario = 'rows403';
    await open();
    await screen.findByText('This isn’t available to you.');
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.getByText('HR export awaiting your confirmation')).toBeTruthy();
  });
});
