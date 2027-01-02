// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { setImmediate as realImmediate } from 'node:timers';

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProjectJourneyPage } from '@/features/projects/ProjectJourney';
import { AppShell } from '@/shell/AppShell';

// @ts-expect-error plain ESM module without type declarations
import { moneyRoute } from '../mock/money.mjs';
// @ts-expect-error plain ESM module without type declarations
import { normaliseProjectPath, projects, uuidOf } from '../mock/projects.mjs';
import { destinationList } from './destinations';
import { bellFeed, isBellFeed, isRoleDashboard, roleDashboard } from './bell-feed';

// F01 Money tab (the PM's billing record) on the live project and money reads, against the contract mock's own handlers
// with the billing stages and invoice states the backend now sends added. Every rule is a test here: each state tag, the
// record line, the empty state, Unknown when an amount is null, nothing is totalled, and a refused read names no stage.
const nav = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  let params = new URLSearchParams();
  const set = (search: string) => {
    params = new URLSearchParams(search);
    listeners.forEach((l) => l());
  };
  const router = {
    replace: vi.fn((url: string) => set(new URL(url, 'http://localhost').search)),
    push: vi.fn(),
    prefetch: vi.fn(),
  };
  return { listeners, get: () => params, set, router };
});
vi.mock('next/navigation', async () => {
  const { useSyncExternalStore } = await import('react');
  const subscribe = (cb: () => void) => {
    nav.listeners.add(cb);
    return () => nav.listeners.delete(cb);
  };
  return {
    usePathname: () => '/projects/P-0101/money',
    useRouter: () => nav.router,
    useSearchParams: () => useSyncExternalStore(subscribe, nav.get),
  };
});

type Body = Record<string, unknown>;
const me = (persona: string) => JSON.parse(readFileSync(join(__dirname, `../mock/fixtures/me.${persona}.json`), 'utf8'));
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const STATUSES = ['200', '401', '403', '404'];

/** The mock's own answer for a request: the project from projects.mjs, money from money.mjs. */
function fromMock(raw: URL, who: string): Response {
  // the mock server names a project by its P-nnnn id for the money fixtures (normaliseProjectPath)
  const url = new URL(normaliseProjectPath(raw.pathname) + raw.search, raw);
  const parts = url.pathname.split('/');
  const cookies = { psl_mock_persona: who };
  if (parts[5] === 'money') return json(...(moneyRoute({ route: { operationId: 'E-PROJECT-TAB', statuses: STATUSES }, url, req: { headers: {} }, cookies }) as [number, Body]));
  const r = projects({ operationId: 'E-PROJECT', url, persona: who }) as { status: number; body: Body };
  return json(r.status, r.body);
}

let persona = 'finance_lead';
let destinations: string[] | undefined;
let startable: string[] | undefined;
let respond: (url: URL) => Response | Promise<Response>;
let calls: URL[];

beforeEach(() => {
  persona = 'finance_lead';
  destinations = undefined;
  startable = undefined;
  calls = [];
  respond = (url) => fromMock(url, persona);
  nav.router.replace.mockClear();
  nav.set('');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      if (isBellFeed(request)) return bellFeed();
      if (isRoleDashboard(request)) return roleDashboard();
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, { ...me(persona), ...(destinations ? { destinations: destinationList(destinations) } : {}), ...(startable ? { startable_lines: startable } : {}) });
      calls.push(url);
      return respond(url);
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
});

async function until(check: () => void, tries = 100) {
  for (let i = 0; ; i++) {
    try {
      check();
      return;
    } catch (error) {
      if (i >= tries) throw error;
    }
    await act(async () => {
      await new Promise((r) => realImmediate(r));
    });
  }
}

const settle = () => until(() => expect(document.querySelector('.psl-loading')).toBeNull());

async function open(caseId = 'P-0101', search = '') {
  nav.set(search);
  render(
    <AppShell>
      <ProjectJourneyPage caseId={caseId} tab="money" />
    </AppShell>,
  );
  await until(() => expect(calls.length).toBeGreaterThan(0));
  await settle();
}

const MONEY = `/api/v1/projects/${uuidOf('P-0101')}/money`;
const panel = () => screen.getByRole('tabpanel', { name: 'Money' });
const stages = () => [...panel().querySelectorAll('.money__stage')] as HTMLElement[];
const text = () => panel().textContent ?? '';
const paths = () => calls.map((u) => u.pathname);

type State = { code: string; label: string; detail: string; due_date: string | null; days_overdue: number | null; paid: string | null; owed: string | null };
const state = (code: string, label: string, detail: string, over: Partial<State> = {}): State => ({ code, label, detail, due_date: null, days_overdue: null, paid: null, owed: null, ...over });
const stage = (position: number, name: string, percent: string, st: State, over: Record<string, unknown> = {}) => ({
  position,
  name,
  percent,
  on_signing: position === 1,
  milestone: position === 1 ? 'Signed SOW received' : `${name} milestone`,
  amount: `${position}000000.00`,
  currency: 'NGN',
  invoice_reference: null,
  state: st,
  ...over,
});
const item = (position: number, over: Record<string, unknown> = {}) => ({
  key: `stage-1-${position}`,
  label: `Stage ${position}`,
  amount: `${position}000000.00`,
  currency: 'NGN',
  due_date: ['2026-12-07', '2027-04-16', '2027-05-16'][position - 1],
  milestone_id: null,
  stage_position: position,
  completed_at: null,
  contract_stage: true,
  missing_reason: null,
  invoices: [],
  sources: [],
  changes: [],
  ...over,
});
const SIGNED = { label: 'From the signed SOW', django_url: '/x', at: '2026-12-07T09:00:00Z', kind: 'agreement', record_id: 1, reference: null, api_url: null };

const BILLING = [
  stage(1, 'Contract signed', '30', state('paid', 'Paid', 'Paid in full.', { due_date: '2026-12-07', paid: '1000000.00', owed: '0.00' }), { invoice_reference: 'INV-0001' }),
  stage(2, 'Pilot live', '40', state('overdue', 'Overdue', '3 days overdue.', { due_date: '2027-04-16', days_overdue: 3, owed: '2000000.00' }), { invoice_reference: 'INV-0002' }),
  stage(3, 'Full rollout', '30', state('waiting', 'Not due yet', 'Bills when Full rollout milestone is complete.', { due_date: '2027-05-16' })),
];
const ITEMS = [
  item(1, { completed_at: '2026-12-07T09:00:00Z', sources: [SIGNED] }),
  item(2, { completed_at: '2027-04-14T09:00:00Z', invoices: [{ id: 7, reference: 'INV-0002', version: 1, currency: 'NGN', paid: null, owed: null, status: 'Issued', at: '2027-04-15T09:00:00Z', api_url: `/api/v1/projects/${uuidOf('P-0101')}/billing-invoices/7` }] }),
  item(3),
];

/** The mock's project and money reads with the billing stages and money items this test names. */
function serve(billing: unknown[] | null, items: unknown[] | 'mock' = ITEMS, record?: unknown, limited = false, canReadInvoices?: boolean) {
  respond = (url) => {
    const real = fromMock(url, persona);
    if (url.pathname.endsWith('/money') && items !== 'mock' && real.status === 200) return real.clone().json().then((body: Body) => json(200, { ...body, items, limited, as_of: '2027-04-19T08:10:00Z' }));
    if (/\/projects\/[^/]+$/.test(url.pathname) && billing && real.status === 200) {
      return real.clone().json().then((body: { facts: Body }) => json(200, { ...body, facts: { ...body.facts, finance: { stages: billing.length, delivered: 0, next: null, limited: false, billing, can_read_invoices: canReadInvoices, ...(record === undefined ? {} : { record }) } } }));
    }
    return real;
  };
}

describe('the billing record', () => {
  it('reads the project and the money once each and draws the record read only, marked as from the signed SOW', async () => {
    serve(BILLING);
    await open();
    expect(paths()).toEqual(['/api/v1/projects/P-0101', MONEY]);
    expect(within(panel()).getByText('Billing record · read only')).toBeTruthy();
    expect(within(panel()).getByText('FROM THE SIGNED SOW')).toBeTruthy();
    expect(panel().querySelector('.money__note strong')!.textContent).toBe('From the signed SOW · created automatically when Lagoon Health signed on 7 Dec 2026.');
    expect(text()).toContain('Read only for the PM. Finance prepares, sends and marks invoices paid');
    expect(within(panel()).getByText('3 STAGES')).toBeTruthy();
  });

  it('draws each stage with its share, amount, milestone, planned due date and invoice state', async () => {
    serve(BILLING);
    await open();
    const [first, second, third] = stages();
    expect(first.textContent).toContain('Contract signed');
    expect(first.textContent).toContain('30%');
    expect(first.textContent).toContain('₦1,000,000');
    expect(first.textContent).toContain('Signed SOW received');
    expect(first.textContent).toContain('Met Mon 7 Dec 2026');
    expect(second.textContent).toContain('Completed Wed 14 Apr 2027');
    expect(second.textContent).toContain('Fri 16 Apr 2027');
    expect(third.textContent).toContain('Planned');
    expect(third.textContent).toContain('Planned due Sun 16 May 2027');
  });

  it.each([
    ['ready', state('ready', 'Ready to prepare', 'Complete; Finance is preparing it.'), 'Ready to prepare', 'ready'],
    ['draft', state('draft', 'Draft', 'Waiting for approval.'), 'Draft', 'draft'],
    ['sent with its due date', state('sent', 'Sent', 'Due 16 Apr 2027.', { due_date: '2027-04-16' }), 'Sent · due 16 Apr', 'sent'],
    ['overdue with its days', state('overdue', 'Overdue', '3 days overdue.', { due_date: '2027-04-16', days_overdue: 3 }), 'Overdue · 3 days', 'overdue'],
    ['one day overdue', state('overdue', 'Overdue', '1 day overdue.', { days_overdue: 1 }), 'Overdue · 1 day', 'overdue'],
    ['paid', state('paid', 'Paid', 'Paid in full.'), 'Paid', 'paid'],
    ['not due yet', state('waiting', 'Not due yet', 'Bills when its milestone is complete.'), 'Not due yet', 'waiting'],
  ])('the %s state is a %s tag in its own colour', async (_, st, words, tone) => {
    serve([stage(1, 'Contract signed', '100', st)]);
    await open();
    const tag = stages()[0].querySelector('.money__invoice .money__tag')!;
    expect(tag.textContent).toBe(words);
    expect(tag.className).toContain(`money__tag--${tone}`);
    expect(stages()[0].textContent).toContain(st.detail);
  });

  const READY = [
    stage(1, 'Contract signed', '30', state('ready', 'Ready to prepare', 'The SOW is signed. Invoice ₦1,000,000 for Contract signed is ready to prepare.')),
    stage(2, 'Pilot live', '40', state('ready', 'Ready to prepare', 'Pilot live milestone is complete. Invoice ₦2,000,000 is ready to prepare.')),
    BILLING[2],
  ];
  const READY_ITEMS = [item(1, { sources: [SIGNED] }), item(2, { completed_at: '2027-04-14T09:00:00Z' }), item(3)];

  it('lets the person who prepares invoices start one from each stage that is ready, and no other', async () => {
    startable = ['pmo-finance/v1'];
    serve(READY, READY_ITEMS);
    await open();
    expect(within(stages()[0]).getByRole('button', { name: 'Prepare an invoice for Contract signed' })).toBeTruthy();
    expect(within(stages()[1]).getByRole('button', { name: 'Prepare an invoice for Pilot live' })).toBeTruthy();
    expect(within(stages()[2]).queryByRole('button')).toBeNull();
  });

  it('gives no such button to someone who can’t start an invoice', async () => {
    startable = [];
    serve(READY, READY_ITEMS);
    await open();
    expect(within(panel()).queryByRole('button', { name: /Prepare an invoice/ })).toBeNull();
  });

  it('never asks for a milestone that is already complete, and says the signed SOW is met', async () => {
    serve(READY, READY_ITEMS);
    await open();
    expect(stages()[0].textContent).toContain('Signed SOW receivedMet Mon 7 Dec 2026');
    expect(screen.getByText(/ready to invoice\. Finance/).textContent).toMatch(/^Contract signed and Pilot live are ready to invoice\. Finance prepares the invoices next\. /);
    expect(text()).not.toContain('Pilot live milestone is planned to end');
    expect(text()).toContain('When you mark it complete, Finance is alerted at once to prepare the Full rollout invoice.');
    expect(screen.getByRole('complementary', { name: 'Summary' }).textContent).toContain('Contract signed · ₦1,000,000, ready to invoice now.');
  });

  it('does not call a milestone planned when the plan has no place for it', async () => {
    serve([stage(2, 'Pilot live', '40', state('waiting', 'Not due yet', 'Bills when its milestone is complete; the confirmed plan does not place it yet.'), { milestone: null })], [item(2, { due_date: null })]);
    await open();
    expect(stages()[0].querySelector('.money__milestone')!.textContent).toBe('Unknown');
  });

  it('puts the invoice reference with the state detail, linked to the printable invoice when the money read has it', async () => {
    serve(BILLING);
    await open();
    const second = stages()[1];
    expect(second.querySelector('a')!.getAttribute('href')).toBe('/finance/invoices/00000000-0000-4000-8000-000000000101/7');
    expect(second.textContent).toContain('INV-0002 · 3 days overdue.');
    expect(stages()[0].querySelector('a')).toBeNull();
    expect(stages()[0].textContent).toContain('INV-0001 · Paid in full.');
  });

  it('draws no coloured edge bar or accent border on a row or card', () => {
    const css = readFileSync(join(__dirname, '../src/features/projects/money.css'), 'utf8');
    expect(css).not.toMatch(/border-left|box-shadow:\s*inset/);
  });

  it('the summary says what is overdue and what is next from the stages, adding nothing together', async () => {
    serve(BILLING);
    await open();
    const summary = screen.getByRole('complementary', { name: 'Summary' });
    expect(summary.textContent).toContain('Invoiced so far2 of 3 stages');
    expect(summary.textContent).toContain('Pilot live · due Fri 16 Apr 2027');
    expect(summary.textContent).toContain('3 days');
    expect(summary.textContent).toContain('₦2,000,000');
    expect(summary.textContent).toContain('Next stage');
    expect(summary.textContent).toContain('16 May');
    expect(summary.textContent).toContain('Updated 19 Apr 09:10');
    expect(text()).not.toMatch(/total|₦6,000,000|₦3,000,000\.00/i);
  });
});

const RECORD = {
  reference: 'LH-SOW-2026-014',
  version: 1,
  signed_on: '2026-12-07',
  recorded_by: 'Camala Chelsea',
  contact: { name: 'Adaora Nwosu', role: 'Operations Director' },
  approvers: ['PM', 'PMO Lead', 'Finance Lead', 'CEO'],
  plan_version: 1,
  currency: 'NGN',
  basis: 'fixed price, billed by milestone',
  contract: '28600000.00',
  invoiced: '20020000.00',
  paid: '8580000.00',
  left_to_invoice: '8580000.00',
};
const SENT = BILLING.map((s, i) => ({ ...s, sent_on: i === 0 ? '2026-12-14' : i === 1 ? '2027-04-15' : null, paid_on: i === 0 ? '2026-12-19' : null }));

describe('the totals and facts the API sends', () => {
  it('shows the contract value, the Total row and every summary amount the record carries', async () => {
    serve(SENT, ITEMS, RECORD);
    await open();
    const summary = screen.getByRole('complementary', { name: 'Summary' });
    expect(summary.textContent).toContain('ContractSigned SOW LH-SOW-2026-014₦28,600,000');
    expect(summary.textContent).toContain('Invoiced so far2 of 3 stages₦20,020,000');
    expect(summary.textContent).toContain('Paid so farContract signed · paid 19 Dec 2026₦8,580,000');
    expect(summary.textContent).toContain('Left to invoiceFull rollout₦8,580,000');
    expect(summary.textContent).toContain('REFERENCESigned SOWPlan version 1Costing approval');
    const rows = [...panel().querySelectorAll('.money__row')].map((r) => r.textContent);
    expect(rows).toContain('Contract value₦28,600,000Naira · fixed price, billed by milestone');
    expect(panel().querySelector('.money__total')!.textContent).toBe('Total · 3 stages₦28,600,000The signed SOW’s total fee');
  });

  it('shows the signed SOW reference, who recorded it, the invoice contact and who approved at Costing', async () => {
    serve(SENT, ITEMS, RECORD);
    await open();
    expect(text()).toContain('approved at Costing by the PM, PMO Lead, Finance Lead and CEO, so nothing');
    expect(text()).toContain('Contact for invoices: Adaora Nwosu, Operations Director');
    expect(text()).toContain('Signed SOW LH-SOW-2026-014Signed Mon 7 Dec 2026 · recorded by Camala Chelsea');
  });

  it('writes Paid with its day and "sent" with its day under the invoice reference', async () => {
    serve(SENT, ITEMS, RECORD);
    await open();
    const [first, second] = stages();
    expect(first.querySelector('.money__invoice .money__tag')!.textContent).toBe('Paid · 19 Dec');
    expect(first.textContent).toContain('INV-0001 · sent 14 Dec');
    expect(second.querySelector('.money__invoice .money__tag')!.textContent).toBe('Overdue · 3 days');
    expect(second.textContent).toContain('INV-0002 · sent 15 Apr');
  });

  it('a total the API sends as null shows no amount (never 0), and no record keeps today\'s record with no value rows', async () => {
    serve(BILLING, ITEMS, { ...RECORD, contract: null, invoiced: null, paid: null, left_to_invoice: null, contact: null, approvers: [], plan_version: null });
    await open();
    const summary = screen.getByRole('complementary', { name: 'Summary' });
    expect(summary.textContent).toContain('Invoiced so far2 of 3 stages');
    expect(summary.textContent).not.toMatch(/₦28|₦20,020|₦8,580|Signed SOW LH/);
    expect(text()).not.toMatch(/Contract value|Total ·|Contact for invoices|Costing approval|Plan version/);
    expect(text()).toContain('approved at Costing, so nothing');
  });
});

describe('Unknown is not zero, and no money is shown when the API sends none', () => {
  it('a person who cannot read Finance sees every stage with Unknown amounts and no reference, never 0', async () => {
    serve(BILLING.map((s) => ({ ...s, amount: null, invoice_reference: null, state: { ...s.state, paid: null, owed: null } })));
    await open();
    expect(stages()).toHaveLength(3);
    for (const row of stages()) {
      expect(row.querySelector('.money__amount')).toBeNull();
      expect(row.querySelector('.psl-unknown')!.textContent).toBe('Unknown');
    }
    expect(text()).not.toMatch(/₦|NGN|0\.00|INV-/);
    expect(screen.getByRole('complementary', { name: 'Summary' }).textContent).toContain('amount unknown');
  });

  it('a refused money read leaves the project read\'s stages, with no dates it cannot know', async () => {
    serve(BILLING);
    const stagesOnly = respond;
    respond = (url) => (url.pathname.endsWith('/money') ? json(403, { code: 'forbidden', message: 'No.' }) : stagesOnly(url));
    await open();
    expect(stages()).toHaveLength(3);
    expect(panel().querySelector('.money__note strong')!.textContent).toBe('From the signed SOW · created automatically when Lagoon Health signed.');
    expect(text()).not.toContain('No.');
    expect(text()).not.toMatch(/INV-|₦|NGN/);
  });
});

const SERVICE = item(4, {
  key: 'invoice-31', contract_stage: false, stage_position: null, amount: '2150.00', due_date: null,
  invoices: [{ id: 31, reference: 'PSL-INV-2026-0001', version: 1, currency: 'NGN', paid: '0.00', owed: '2150.00',
    status: 'Issued', at: '2026-12-12T13:00:00Z', api_url: `/api/v1/projects/${uuidOf('P-0101')}/billing-invoices/31`,
    state: state('issued', 'Issued', 'No client send confirmed.') }],
});

describe('invoices that do not belong to the signed stages', () => {
  it('opens the registered service bill without a signed schedule or a false send', async () => {
    serve([], [SERVICE]);
    await open();
    const list = within(screen.getByRole('region', { name: 'Project invoices' }));
    expect(list.getByRole('link', { name: 'PSL-INV-2026-0001' }).getAttribute('href')).toBe(`/finance/invoices/${uuidOf('P-0101')}/31`);
    expect(list.getByText('No client send confirmed')).toBeTruthy();
    expect(list.getByText('Issued')).toBeTruthy();
    expect(text()).toContain('Paid₦0');
    expect(text()).toContain('Still owed₦2,150');
    expect(text()).not.toContain('No billing record yet');
    expect(stages()).toHaveLength(0);
  });

  it('keeps the register alongside a signed agreement without duplicating its invoice', async () => {
    serve(BILLING, [...ITEMS, SERVICE]);
    await open();
    expect(stages()).toHaveLength(3);
    const list = screen.getByRole('region', { name: 'Project invoices' });
    expect(list.textContent).toContain('PSL-INV-2026-0001');
    expect(list.textContent).not.toContain('INV-0002');
    expect(within(panel()).getAllByRole('link', { name: 'INV-0002' })).toHaveLength(1);
  });

  it('withholds a stale register when the current project is restricted, including service-only projects', async () => {
    serve([], [SERVICE], undefined, false, false);
    await open();
    expect(text()).toContain('You can’t see this project’s money.');
    expect(text()).not.toMatch(/PSL-INV|2,150|Project invoices/);
  });

  it('distinguishes an incomplete read from an empty register', async () => {
    serve([], [], undefined, true);
    await open();
    expect(text()).toContain('Only part of this project');
    expect(text()).not.toContain('No billing record yet');
  });
});

describe('before there is a record', () => {
  it('a project with no signed SOW says so and shows no stage', async () => {
    serve([], []);
    await open();
    expect(within(panel()).getByRole('heading', { level: 2 }).nextElementSibling!.textContent).toBe("It's created when the client signs the SOW.");
    expect(panel().textContent).toContain("No billing record yet.It's created when the client signs the SOW.");
    expect(stages()).toHaveLength(0);
    expect(screen.queryByRole('complementary', { name: 'Summary' })).toBeNull();
  });
});

describe('errors and access', () => {
  it.each([
    ['a 500', () => json(500, { code: 'server_error', message: 'Boom' })],
    ['a network failure', () => Promise.reject(new TypeError('offline'))],
    ['a body without items', () => json(200, { limited: false, as_of: '2026-11-12T15:40:00Z', finance_url: '/f' })],
    ['a malformed item', () => json(200, { limited: false, as_of: '2026-11-12T15:40:00Z', finance_url: '/f', items: [{ key: 'x', label: 'Broken', amount: 4250000 }] })],
  ] as const)('money read failure (%s) with no stages: the error card and Try again, one new read', async (_, answer) => {
    respond = (url) => (url.pathname.endsWith('/money') ? answer() : fromMock(url, persona));
    await open();
    await until(() => expect(screen.getByRole('alert').textContent).toContain('We couldn’t load this project’s money. Your work is safe; nothing was changed.'));
    expect(document.body.textContent).not.toContain('Boom');
    respond = (url) => fromMock(url, persona);
    const before = paths().length;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    // This successful retry has two real invoice rows in the fixture and no signed stages.
    await until(() => expect(within(panel()).getByRole('region', { name: 'Project invoices' })).toBeTruthy());
    for (const reference of ['INV-0398', 'INV-0399']) {
      expect(within(panel()).getByRole('link', { name: reference })).toBeTruthy();
    }
    expect(text()).not.toContain('No billing record yet.');
    expect(paths().slice(before)).toEqual([MONEY]);
  });

  it.each([
    ['P-0107', 403],
    ['P-0108', 404],
  ])('%s answers %i on money with no stages: only the no-access line, no stage, amount or server message', async (id, status) => {
    await open(id);
    expect(within(panel()).getByText('You can’t see this project’s money.')).toBeTruthy();
    expect(stages()).toHaveLength(0);
    expect(document.body.textContent).not.toMatch(/NGN|₦|We could not find|Your role does not allow/);
    expect(status).toBeGreaterThan(400);
  });

  it('a 401 on the money read signs in back to the money tab', async () => {
    respond = (url) => (url.pathname.endsWith('/money') ? json(401, { code: 'not_signed_in', message: 'Sign in to continue.' }) : fromMock(url, persona));
    await open();
    expect(screen.getByRole('link', { name: 'Sign in' }).getAttribute('href')).toBe('/sign-in?next=%2Fprojects%2FP-0101%2Fmoney');
  });

  it('pm on P-0104 and anyone on P-0099: the project read is refused; no money read', async () => {
    persona = 'pm';
    await open('P-0104');
    expect(screen.getByText('You can’t open this project')).toBeTruthy();
    expect(paths()).toEqual(['/api/v1/projects/P-0104']);
    document.body.innerHTML = '';
    persona = 'finance_lead';
    calls = [];
    await open('P-0099');
    expect(paths()).toEqual(['/api/v1/projects/P-0099']);
  });

  it('only GET requests leave the tab and it has no form or submit', async () => {
    serve(BILLING);
    const methods: string[] = [];
    const base = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
      methods.push(request.method);
      return base(request);
    }));
    await open();
    expect(new Set(methods)).toEqual(new Set(['GET']));
    expect(panel().querySelector('form, button[type="submit"]')).toBeNull();
  });

  it('a late answer for an earlier read is ignored', async () => {
    let release: (r: Response) => void = () => {};
    const first = new Promise<Response>((r) => (release = r));
    let n = 0;
    respond = (url) => (url.pathname.endsWith('/money') && n++ === 0 ? first : fromMock(url, persona));
    nav.set('');
    const view = render(
      <AppShell>
        <ProjectJourneyPage caseId="P-0101" tab="money" />
      </AppShell>,
    );
    await until(() => expect(n).toBe(1));
    view.unmount();
    release(json(200, { items: [], limited: false, as_of: '2026-11-12T15:40:00Z', finance_url: '/f' }));
    await act(async () => {
      await new Promise((r) => realImmediate(r));
    });
    expect(n).toBe(1);
  });
});
