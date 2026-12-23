// @vitest-environment jsdom
// The invoice line on the F01 · Invoicing boards (14 Dec 2026): Prepare, Send and Paid, and Correct this invoice. The fetch stand-in serves the
// work item and its tracking (from the work mock's templates) and GET /work/{id}/invoice-stations in its live shape, one state per test, and
// records the writes. The page draws what the read says and sends what the person pressed; the server checks every press again.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { headerOf, naira, paidState, today, type Readback } from '@/features/finance/invoice-stations/model';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { workLive } from '../mock/work-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
const push = vi.fn();
vi.mock('next/navigation', () => ({ usePathname: () => '/work/9301', useRouter: () => ({ replace: vi.fn(), push, prefetch: vi.fn() }) }));

const ID = 9301;
const CASE = '5b0c2f8e-3c1d-4e55-9a51-1c2d3e4f5a60';
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Ada Okafor', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const NOT_ISSUED = 'The invoice can be sent once it is approved and has its number.';
const HOW = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'other', label: 'Other' },
];
const STATE = (code: string, label: string, extra: Partial<NonNullable<Readback['paid']['state']>> = {}) => ({ code, label, detail: '', due_date: '2027-04-16', days_overdue: null, paid: '0.00', owed: '11440000.00', ...extra }) as NonNullable<Readback['paid']['state']>;
const stage = (position: number, name: string, percent: string, amount: string, ref: string | null, code: string, label: string, paidOn: string | null = null) => ({
  position,
  name,
  percent,
  on_signing: position === 1,
  milestone: position === 1 ? null : name,
  amount,
  currency: 'NGN',
  invoice_reference: ref,
  state: STATE(code, label, { owed: amount }),
  sent_on: null,
  paid_on: paidOn,
});

function ready(): Readback {
  return {
    revision: 5,
    case_revision: 40,
    station: 'prepare',
    texts: { prepare: null, send: null, paid: null },
    tag: null,
    finance_lead: 'Ada Okafor',
    invoice: {
      id: 31,
      issue_id: null,
      number: null,
      draft_reference: 'INV-PILOT',
      replaces: null,
      project: 'Harbourline Fleet Tracker',
      client: 'Harbourline Fresh Foods Ltd',
      contract: 'HFF-SOW-2026-014',
      contract_total: '28600000.00',
      contact: { name: 'Adaora Nwosu', email: 'adaora@harbourline.example', role: 'Operations Director' },
      stage: { name: 'Pilot live', percent: '40', on_signing: false, position: 2, count: 3 },
      milestone: { name: 'Pilot live', completed_at: '2027-04-14T10:20:00Z', completed_by: 'Camala Chelsea', proof: 'Adaora Nwosu’s pilot sign-off email' },
      line: 'Harbourline Fleet Tracker: Pilot live, 40% of the fee under the signed SOW HFF-SOW-2026-014',
      amount: '11440000.00',
      currency: 'NGN',
      due_date: '2027-04-16',
      due_basis: 'planned_end',
      planned_milestone: 'Pilot live',
      plan_date: '2027-04-16',
      tax: 'Tax: not applied',
      payment_instructions: 'PSL to confirm',
      drafted_by: 'Chidi',
      drafted_at: '2027-04-14T10:21:00Z',
      pdf_url: null,
      why: {
        client: 'The client named on the signed SOW HFF-SOW-2026-014.',
        contact: 'Adaora Nwosu received the signed SOW, so the invoice goes to them.',
        stage: 'The billing split agreed at Costing bills 40% when Pilot live is complete.',
        milestone: 'Pilot live was marked complete by Camala Chelsea.',
        line: 'What the invoice PDF prints.',
        amount: '40% of the signed SOW’s ₦28,600,000.00, exactly as signed. No tax is added.',
        due: 'Pilot live was planned to end Fri 16 Apr 2027. If the invoice is issued later, it is due on the issue date.',
        number: 'Given when the invoice is approved and issued.',
        payment_instructions: 'PSL’s bank details for client payments are not set yet.',
      },
    },
    prepare: { state: 'ready', doing: null, held: null, can_approve: true, approve_reason: null, can_refresh: false, replacement: false, approved: null, alerted_at: '2027-04-14T10:20:00Z' },
    send: { email: { set_up: true, to: { name: 'Adaora Nwosu', email: 'adaora@harbourline.example' }, subject: null, note: null, attachment: null }, can_email: false, email_reason: NOT_ISSUED, can_record: false, record_reason: NOT_ISSUED, how: HOW, sends: [], delivery_revision: null, last_send_id: null },
    paid: {
      state: null,
      payments: [],
      can_record: false,
      record_reason: 'Payments are recorded once the invoice is sent.',
      alerted: [],
      alerted_on: null,
      correction: { can_request: false, request_reason: 'The invoice can be corrected once it is approved and has its number.', can_approve: true, voided: false, replaced_by: null, pending: null, chain: [] },
    },
    contract: {
      record: { reference: 'HFF-SOW-2026-014', version: 1, signed_on: '2026-12-10', recorded_by: 'Camala Chelsea', contact: { name: 'Adaora Nwosu', role: 'Operations Director' }, approvers: [], plan_version: 1, currency: 'NGN', basis: 'fixed price, billed by milestone', contract: '28600000.00', invoiced: '8580000.00', paid: '8580000.00', left_to_invoice: '8580000.00' },
      stages: [stage(1, 'Contract signed', '30', '8580000.00', 'PSL-INV-2026-0001', 'paid', 'Paid', '2026-12-19'), stage(2, 'Pilot live', '40', '11440000.00', null, 'ready', 'Ready to prepare'), stage(3, 'Full rollout', '30', '8580000.00', null, 'waiting', 'Not due yet')],
    },
    events: [],
  };
}

/** Issued and approved; the Send station is current. */
function issued(setUp = true): Readback {
  const r = ready();
  return {
    ...r,
    station: 'send',
    invoice: { ...r.invoice!, issue_id: 77, number: 'PSL-INV-2027-0001', pdf_url: `/api/v1/work/${ID}/invoice-stations/pdf` },
    prepare: { ...r.prepare, state: 'issued', can_approve: false, approve_reason: 'This invoice is already approved.', approved: { by: 'Ada Okafor', at: '2027-04-14T14:10:00Z' } },
    send: {
      ...r.send,
      delivery_revision: 'c'.repeat(64),
      email: { set_up: setUp, to: { name: 'Adaora Nwosu', email: 'adaora@harbourline.example' }, subject: 'Invoice PSL-INV-2027-0001', note: 'Dear Adaora Nwosu,\n\nPlease find attached invoice PSL-INV-2027-0001 from PSL.\n\nThank you.\n', attachment: 'PSL-INV-2027-0001.pdf' },
      can_email: setUp,
      email_reason: setUp ? null : 'Email sending isn’t set up yet. Download the PDF, send it yourself and record how it went.',
      can_record: true,
      record_reason: null,
    },
    paid: { ...r.paid, state: STATE('ready', 'Approved, not sent'), record_reason: 'Payments are recorded once the invoice is sent.', correction: { ...r.paid.correction, can_request: true, request_reason: null } },
  };
}

const SEND = { id: 5, kind: 'email' as const, how: 'email', how_label: 'Email', sent_to: 'Adaora Nwosu', address: 'adaora@harbourline.example', sent_on: '2027-04-15', at: '2027-04-15T08:32:00Z', status: 'sent' as const, status_label: 'Sent', copy: false, by: 'Ada Okafor', note: null };

/** Sent; the Paid station is current. `code`: sent, overdue, part-paid (and overdue), paid. */
function sent(code: 'sent' | 'overdue' | 'part_overdue' | 'paid'): Readback {
  const r = issued();
  const payment = { id: 9, amount: code === 'paid' ? '11440000.00' : '5000000.00', currency: 'NGN', received_on: '2027-04-20', how: 'Bank transfer', reference: 'TRF-0420-558213', recorded_by: 'Ada Okafor', recorded_at: '2027-04-20T09:42:00Z', proof: null };
  const state = {
    sent: STATE('sent', 'Sent'),
    overdue: STATE('overdue', 'Overdue', { days_overdue: 3 }),
    part_overdue: STATE('overdue', 'Overdue', { days_overdue: 4, paid: '5000000.00', owed: '6440000.00' }),
    paid: STATE('paid', 'Paid', { paid: '11440000.00', owed: '0.00' }),
  }[code];
  return {
    ...r,
    station: code === 'paid' ? null : 'paid',
    texts: { prepare: null, send: code === 'sent' || code === 'overdue' ? 'Sent 15 Apr' : null, paid: { sent: 'Due 16 Apr', overdue: 'Overdue · 3 days', part_overdue: 'Part-paid', paid: 'Paid in full · 20 Apr' }[code] },
    tag: code === 'overdue' ? { text: 'OVERDUE · 3 DAYS', tone: 'overdue' } : code === 'part_overdue' ? { text: 'PART-PAID · BALANCE OVERDUE', tone: 'overdue' } : null,
    send: { ...r.send, sends: [SEND], last_send_id: 5 },
    paid: {
      ...r.paid,
      state,
      payments: code === 'part_overdue' || code === 'paid' ? [payment] : [],
      can_record: code !== 'paid',
      record_reason: code === 'paid' ? 'Nothing is owed on this invoice.' : null,
      alerted: code === 'overdue' ? [{ name: 'Ada Okafor', role: 'Finance Lead' }, { name: 'Bisi Ade', role: 'Finance' }] : [],
      alerted_on: code === 'overdue' ? '2027-04-17' : null,
      correction: { ...r.paid.correction, can_request: code === 'sent' || code === 'overdue', request_reason: code === 'sent' || code === 'overdue' ? null : 'Payments are recorded against this invoice. PSL to confirm how a payment is reversed before it can be voided.' },
    },
    events:
      code === 'paid' || code === 'part_overdue'
        ? [
            { key: 'milestone', label: 'Pilot live completed', detail: 'By Camala Chelsea', at: '2027-04-14T10:20:00Z', on: null, tone: 'done' },
            { key: 'payment-9', label: code === 'paid' ? 'Paid in full' : 'Payment recorded', detail: '₦5,000,000 received by bank transfer · recorded by Ada Okafor', at: '2027-04-20T09:42:00Z', on: null, tone: 'done' },
          ]
        : [],
  };
}

const LABELS: Record<string, string> = { prepare: 'Prepare', send: 'Send', paid: 'Paid' };
const WAITS: Record<string, string> = { prepare: 'the Finance Lead', send: 'Finance', paid: 'Finance' };
let read: Readback = ready();
let forYou = true;
let answer: [number, unknown] | null = null;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && new URL(r.url).pathname.startsWith(`/api/v1/work/${ID}/invoice-stations`));

function tracking() {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  const at = read.station === null ? 3 : ['prepare', 'send', 'paid'].indexOf(read.station);
  const stations = ['prepare', 'send', 'paid'].map((key, i) => ({ key, label: LABELS[key], role: WAITS[key], agent: false, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
  const now = read.station;
  const next = now === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : { text: 'Check Chidi’s invoice, then approve it.', for_you: forYou, target: forYou ? 'invoice-stations' : null, button: forYou ? 'Go to the invoice' : null };
  return { ...template, work_id: ID, line: { stations, current_station: now, closed: false, next_step: next } };
}

function item() {
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Record<string, unknown>];
  return {
    ...template,
    id: ID,
    case_id: CASE,
    title: 'Invoice preparation and delivery',
    line: 'pmo-finance/v1',
    state: read.station === null ? 'verified' : 'waiting',
    status_label: 'Waiting',
    reference: 'INV-PILOT',
    output_url: null,
    tracking_url: `/api/v1/work/${ID}/tracking`,
    agent: null,
    blocker: read.prepare.state === 'held' ? 'INVOICE_DRAFT_HOLD: can_stop=False' : null,
    revision: read.revision,
    case_revision: read.case_revision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [{ key: 'invoice-stations', url: `/api/v1/work/${ID}/invoice-stations`, contract_path: '/api/v1/work/{work_id}/invoice-stations' }],
  };
}

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  read = ready();
  forYou = true;
  answer = null;
  push.mockReset();
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (url.pathname === `/api/v1/work/${ID}`) return json(200, item());
    if (url.pathname === `/api/v1/work/${ID}/tracking`) return json(200, tracking());
    if (url.pathname === `/api/v1/work/${ID}/invoice-stations` && request.method === 'GET') return json(200, read);
    if (request.method === 'POST' && answer) return json(answer[0], answer[1]);
    if (request.method === 'POST') return json(url.pathname.endsWith('/approve') || url.pathname.endsWith('/correction') ? 200 : 201, {});
    return json(404, { code: 'not_found', message: 'This record is unavailable.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (r: Readback, wait: RegExp | string) => {
  read = r;
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(ID)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Invoice stations in order/ });
const receipt = () => screen.getByLabelText('Receipt');
const body = async (i = 0) => JSON.parse(await writes()[i][0].clone().text()) as Record<string, unknown>;

describe('the words the invoice page uses', () => {
  it('money is written as the boards write it and unknown is never 0', () => {
    expect(naira('11440000.00')).toBe('₦11,440,000');
    expect(naira('5000000.50')).toBe('₦5,000,000.50');
    expect(naira(null)).toBe('Unknown');
  });
  it('the header names the invoice by its number, Draft before it has one, and the correction page says so', () => {
    expect(headerOf(ready(), false)).toEqual({ title: 'Invoice', subtitle: 'Harbourline Fleet Tracker · Harbourline Fresh Foods Ltd · Pilot live, 40% · Draft · Finance Lead Ada Okafor', crumb: 'Draft · HARBOURLINE FLEET TRACKER · PILOT LIVE' });
    expect(headerOf(issued(), true).title).toBe('Correct an invoice');
    expect(headerOf(issued(), true).crumb).toBe('PSL-INV-2027-0001 · HARBOURLINE FLEET TRACKER · CORRECT');
  });
  it('an overdue invoice with money in is part-paid with its balance overdue', () => {
    expect(paidState(sent('part_overdue'))).toEqual({ kind: 'part_paid', overdue: true });
    expect(paidState(sent('overdue'))).toEqual({ kind: 'overdue', overdue: true });
    expect(paidState(sent('paid'))).toEqual({ kind: 'paid', overdue: false });
  });
});

describe('Prepare', () => {
  it('three stations replace the engine steps, and the header is the invoice', async () => {
    await open(ready(), 'Bill to');
    expect(within(bar()).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['01PrepareYour turn', '02SendNot yet', '03PaidNot yet']);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Invoice');
    expect(screen.getByText(/Pilot live, 40% · Draft · Finance Lead Ada Okafor/)).toBeTruthy();
    expect(screen.getAllByText('YOUR TURN').length).toBeGreaterThan(0);
    for (const engine of ['Check the milestone evidence', 'Route to a reviewer', 'Verify receipts', 'Can Stop', 'We couldn’t load this part of the page']) expect(screen.queryByText(new RegExp(engine))).toBeNull();
  });

  it('drafting: Chidi’s progress in words, and nothing to approve yet', async () => {
    const r = ready();
    await open({ ...r, invoice: null, prepare: { ...r.prepare, state: 'drafting', doing: 'Chidi is checking the milestone evidence.', can_approve: false, approve_reason: 'Chidi is still filling the invoice in.' } }, 'Chidi is checking the milestone evidence.');
    expect(screen.getByText('Chidi is preparing the invoice')).toBeTruthy();
    const approve = within(receipt()).getByRole('button', { name: 'Approve invoice' }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(within(receipt()).getByText('Chidi is still filling the invoice in.')).toBeTruthy();
  });

  it('held: the real reason and what to do in words, never the hold’s fields', async () => {
    const r = ready();
    const held = { reason: 'Finance returned the invoice: the milestone proof is the wrong file.', todo: 'Ask the PM for the client’s sign-off, then start the invoice again.', mine: true };
    await open({ ...r, prepare: { ...r.prepare, state: 'held', held, can_approve: false, approve_reason: held.reason } }, /On hold\./);
    expect(screen.getByText(/the milestone proof is the wrong file/, { selector: '.inv-callout *, .inv-callout' })).toBeTruthy();
    expect(screen.getByText(/Ask the PM for the client’s sign-off/)).toBeTruthy();
    expect(screen.queryByText(/INVOICE_DRAFT_HOLD|can_stop|Why it is stuck/)).toBeNull();
    expect((within(receipt()).getByRole('button', { name: 'Approve invoice' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('held because the approval request is out of date: Put it together again posts the revision, never an approval', async () => {
    const r = ready();
    const held = { reason: 'A rule, an assignment or the invoice changed after it was put together for approval.', todo: 'Choose Put it together again so Chidi rebuilds it for your approval under the current rules.', mine: true };
    await open({ ...r, prepare: { ...r.prepare, state: 'held', held, can_approve: false, can_refresh: true, approve_reason: held.reason } }, /On hold\./);
    expect(screen.queryByText(/More menu/)).toBeNull();
    expect(within(receipt()).queryByRole('button', { name: 'Approve invoice' })).toBeNull();
    expect(within(receipt()).getByText(/Nothing is approved or sent by this\./)).toBeTruthy();
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Put it together again' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/refresh`);
    expect(await body()).toEqual({ expected_revision: 5 });
  });

  it('ready: Chidi’s invoice, each value with its reason, no tax line, and Approve sends the two revisions', async () => {
    await open(ready(), 'Bill to');
    expect(screen.getByRole('group', { name: 'Client' }).textContent).toBe('Harbourline Fresh Foods Ltd');
    expect(screen.getByRole('group', { name: 'Contact' }).textContent).toBe('Adaora Nwosu · Operations Director Billing contact');
    expect(screen.getByRole('group', { name: 'Tax' }).textContent).toContain('Tax: not applied');
    expect(screen.queryByText(/₦0\b|Tax: ₦/)).toBeNull();
    expect(screen.getByRole('group', { name: 'Invoice number' }).textContent).toContain('Draft · number assigned on issue');
    expect(screen.getByRole('group', { name: 'Payment instructions' }).textContent).toContain('PSL to confirm');
    fireEvent.click(screen.getByRole('button', { name: 'Why? Amount' }));
    expect(screen.getByText(/exactly as signed\. No tax is added\./)).toBeTruthy();
    expect(within(receipt()).getAllByText('₦11,440,000').length).toBeGreaterThan(0);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Approve invoice' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/approve`);
    expect(await body()).toEqual({ expected_revision: 5, case_revision: 40 });
  });

  it('a Finance member sees why only the Finance Lead approves, and the button stays off', async () => {
    forYou = false;
    const r = ready();
    await open({ ...r, prepare: { ...r.prepare, can_approve: false, approve_reason: 'Only the Finance Lead named for this project approves invoices.' } }, 'Bill to');
    expect(screen.getAllByText('WAITING').length).toBeGreaterThan(0);
    const approve = within(receipt()).getByRole('button', { name: 'Approve invoice' }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(approve.getAttribute('aria-describedby')).toBeTruthy();
    expect(within(receipt()).getByText('Only the Finance Lead named for this project approves invoices.')).toBeTruthy();
  });

  it('a replacement after a correction comes back to Prepare naming the invoice it replaces', async () => {
    const r = ready();
    await open({ ...r, invoice: { ...r.invoice!, replaces: 'PSL-INV-2027-0001', milestone: null }, prepare: { ...r.prepare, replacement: true } }, /This replaces PSL-INV-2027-0001/);
    expect(screen.getByRole('group', { name: 'Invoice number' }).textContent).toContain('Replaces PSL-INV-2027-0001.');
    expect(within(receipt()).getByRole('button', { name: 'Approve replacement' })).toBeTruthy();
  });
});

describe('Send', () => {
  it('defaults delivery and payment to the Lagos business day, including at the year boundary', () => {
    expect(today(new Date('2026-12-14T22:59:59Z'))).toBe('2026-12-14');
    expect(today(new Date('2026-12-14T23:00:00Z'))).toBe('2026-12-15');
    expect(today(new Date('2026-12-31T23:00:00Z'))).toBe('2027-01-01');
  });

  it('shows the reviewed usage tax on the PDF card when sending a service bill', async () => {
    const r = issued();
    const why = { ...r.invoice!.why, due: 'The due date on the billing record.' };
    await open({ ...r, invoice: { ...r.invoice!, stage: null, due_basis: null, why, tax: 'Tax included · ₦150' } }, 'The email');
    expect(within(receipt()).getByText(why.due)).toBeTruthy();
    expect(screen.getByText('Invoice PDF · Tax included · ₦150')).toBeTruthy();
    expect(screen.queryByText('Invoice PDF · Tax: not applied')).toBeNull();
  });

  it('email set up: Send it from PSL Factory is chosen, shows Chidi’s email and the PDF, and Send invoice sends once', async () => {
    await open(issued(), 'The email');
    expect((screen.getByRole('radio', { name: /Send it from PSL Factory/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByRole('group', { name: 'Subject' }).textContent).toBe('Invoice PSL-INV-2027-0001');
    expect(screen.getAllByRole('link', { name: 'Download PDF' })[0].getAttribute('href')).toBe(`/api/v1/work/${ID}/invoice-stations/pdf`);
    expect(within(bar()).getAllByRole('listitem')[0].textContent).toBe('01PrepareDone');
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Send invoice' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/email`);
    expect(await body()).toEqual({ delivery_revision:'c'.repeat(64), last_send_id: null });
  });

  it('email not set up: it says so, I sent it myself is chosen, and Record as sent sends how, to whom and when', async () => {
    await open(issued(false), 'Record how you sent it');
    const email = screen.getByRole('radio', { name: /Send it from PSL Factory/ }) as HTMLInputElement;
    expect(email.disabled).toBe(true);
    expect(email.closest('label')!.textContent).toContain('Email sending isn’t set up yet.');
    expect((screen.getByRole('radio', { name: /I sent it myself/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText('Email not available')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'By hand' }));
    fireEvent.change(screen.getByLabelText('Sent to'), { target: { value: 'Client finance office' } });
    fireEvent.change(screen.getByLabelText('Sent on'), { target: { value: '2027-04-15' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Record as sent' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/sent`);
    expect(await body()).toEqual({ how: 'by_hand', sent_to: 'Client finance office', sent_on: '2027-04-15', delivery_revision:'c'.repeat(64), last_send_id: null });
  });

  it('a refused send shows the server’s sentence', async () => {
    answer = [422, { code: 'email_not_set_up', message: 'Email sending isn’t set up yet. Download the PDF, send it yourself and record how it went.' }];
    await open(issued(), 'The email');
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Send invoice' }));
    expect((await screen.findAllByRole('alert')).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Email sending isn’t set up yet/).length).toBeGreaterThan(0);
  });
});

describe('Paid', () => {
  it('shows an unavailable paid amount without assuming zero', async () => {
    const read = sent('sent');
    read.paid.state!.paid = null;
    await open(read, /Sent, not paid/);
    expect(within(receipt()).getByText('Unavailable')).toBeTruthy();
    expect(within(receipt()).queryByText(/^₦0(?:\.00)?$/)).toBeNull();
  });

  it('sent, not paid: Mark as paid opens the payment and Record payment sends it with the optional proof', async () => {
    await open(sent('sent'), /Sent, not paid/);
    expect(within(bar()).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['01PrepareDone', '02SendSent 15 Apr', '03PaidDue 16 Apr']);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Mark as paid' }));
    const record = within(receipt()).getByRole('button', { name: 'Record payment' }) as HTMLButtonElement;
    expect(record.disabled).toBe(true);
    expect(within(receipt()).getByText('Enter the amount received')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Amount received'), { target: { value: '5000000' } });
    fireEvent.change(screen.getByLabelText('Bank reference'), { target: { value: 'TRF-0420-558213' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Record payment' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const form = await writes()[0][0].clone().formData();
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/payments`);
    expect([form.get('amount'), form.get('how'), form.get('bank_reference'), form.get('proof')]).toEqual(['5000000', 'Bank transfer', 'TRF-0420-558213', null]);
  });

  it('an overpayment is refused with the server’s PSL to confirm sentence', async () => {
    answer = [422, { code: 'overpaid', message: 'This is more than the invoice still owes. PSL to confirm what happens to an overpayment; record up to the balance.' }];
    await open(sent('sent'), /Sent, not paid/);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Mark as paid' }));
    fireEvent.change(screen.getByLabelText('Amount received'), { target: { value: '99000000' } });
    fireEvent.change(screen.getByLabelText('Bank reference'), { target: { value: 'X-1' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Record payment' }));
    expect((await screen.findAllByRole('alert')).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/PSL to confirm what happens to an overpayment/).length).toBeGreaterThan(0);
  });

  it('overdue: red with the days, who can follow up, and a reminder to draft', async () => {
    forYou = true;
    await open(sent('overdue'), /Sent, not paid/);
    expect(screen.getAllByText('OVERDUE · 3 DAYS').length).toBeGreaterThan(0);
    expect(within(bar()).getAllByRole('listitem')[2].textContent).toBe('03PaidOverdue · 3 days');
    expect(screen.getByText('Who can follow up')).toBeTruthy();
    expect(screen.queryByText(/Finance was alerted|Who has been told/)).toBeNull();
    expect(screen.getByText('Bisi Ade · Finance')).toBeTruthy();
    expect(screen.getAllByText(/PSL-INV-2027-0001 was due Fri 16 Apr\. ₦11,440,000 is still owed/).length).toBe(2);
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Draft a reminder' }));
    expect(push).toHaveBeenCalledWith(`/finance/payments/${CASE}/invoices/77/reminder`);
  });

  it('part-paid with the balance overdue: the payments so far, what is still owed, and Record another payment', async () => {
    await open(sent('part_overdue'), /Part-paid · Harbourline Fresh Foods Ltd has paid part of Pilot live/);
    expect(screen.getAllByText('PART-PAID · BALANCE OVERDUE').length).toBeGreaterThan(0);
    expect(within(bar()).getAllByRole('listitem')[2].textContent).toBe('03PaidPart-paid');
    const table = screen.getByRole('table');
    expect(within(table).getByText('TRF-0420-558213')).toBeTruthy();
    expect(screen.getByText('Part-paid. ₦6,440,000 is still owed and past due.')).toBeTruthy();
    expect(within(receipt()).getByRole('button', { name: 'Record another payment' })).toBeTruthy();
    expect(within(receipt()).getByRole('button', { name: 'Draft a reminder for the balance' })).toBeTruthy();
  });

  it('paid in full: all three done, nothing owed, and back to the invoices', async () => {
    forYou = false;
    await open(sent('paid'), /Paid in full · Harbourline Fresh Foods Ltd paid Pilot live/);
    expect(within(bar()).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['01PrepareDone', '02SendDone', '03PaidPaid in full · 20 Apr']);
    expect(screen.getAllByText('DONE').length).toBeGreaterThan(0);
    expect(screen.getByText('Paid in full · 20 Apr. Nothing is owed on this invoice.')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Bank reference' }).textContent).toContain('TRF-0420-558213');
    expect(screen.getByRole('link', { name: /^invoices$/i }).getAttribute('href')).toBe('/finance/payments');
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Back to invoices' }));
    expect(push).toHaveBeenCalledWith('/finance/payments');
  });
});

describe('Correct this invoice', () => {
  it('preserves an unknown debt when the invoice itself has a known amount', async () => {
    const value = sent('overdue');
    value.paid.state!.owed = null;
    await open(value, /Sent, not paid/);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Correct this invoice/ }));
    await screen.findByText('What happens');
    expect(within(receipt()).getByText('Unknown')).toBeTruthy();
  });
  it('opens from More on a sent invoice: no station row, the reason first, then one press voids and prepares the replacement', async () => {
    await open(sent('overdue'), /Sent, not paid/);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Correct this invoice/ }));
    await screen.findByText('What happens');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Correct an invoice');
    expect(screen.queryByRole('list', { name: /Invoice stations in order/ })).toBeNull();
    const press = within(receipt()).getByRole('button', { name: 'Approve void and prepare replacement' }) as HTMLButtonElement;
    expect(press.disabled).toBe(true);
    expect(within(receipt()).getByText('Write the reason first')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: '  The client asked for their PO number on it.  ' } });
    fireEvent.click(within(receipt()).getByRole('button', { name: 'Approve void and prepare replacement' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(new URL(writes()[0][0].url).pathname).toBe(`/api/v1/work/${ID}/invoice-stations/correction`);
    expect(await body()).toEqual({ action: 'request', reason: 'The client asked for their PO number on it.', case_revision: 40 });
  });

  it('a part-paid invoice can’t be corrected here: the menu item is off with the PSL to confirm reason', async () => {
    await open(sent('part_overdue'), /Part-paid/);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    const item = screen.getByRole('menuitem', { name: /Correct this invoice/ });
    expect(item.getAttribute('aria-disabled')).toBe('true');
    expect(item.textContent).toContain('PSL to confirm');
  });
});
