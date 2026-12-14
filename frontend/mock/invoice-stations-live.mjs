// 14 Dec 2026 (F01 · Invoicing boards): the invoice line's work page in the live shapes of contract 1.116.x: GET /work/{id}, GET /work/{id}/tracking
// and GET /work/{id}/invoice-stations, one state per id; the writes (approve, email, sent, payments, correction) answer as the server does and
// change nothing. Sample data; no business rules.
// 9301 Prepare, ready to approve; 9302 Chidi drafting; 9303 held; 9304 Send (email set up); 9305 Send (email not set up); 9306 sent, not paid;
// 9307 overdue; 9308 part-paid with the balance overdue; 9309 paid in full; 9310 the replacement after a correction, ready to approve.
import { workLive } from './work-live.mjs';

export const INVOICE_STATIONS_PATH = /^\/api\/v1\/work\/(93(?:0[1-9]|10))(\/history|\/tracking|\/invoice-stations(?:\/(?:approve|email|sent|pdf|payments|correction))?)?$/;
const CASE = '5b0c2f8e-3c1d-4e55-9a51-1c2d3e4f5a60';
const NOT_ISSUED = 'The invoice is sent once it is approved and has its number.';
const HOW = [
  { value: 'email', label: 'Email' },
  { value: 'portal', label: 'Client portal' },
  { value: 'by_hand', label: 'By hand' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'courier', label: 'Courier' },
  { value: 'other', label: 'Other' },
];
const STATE = (code, label, extra = {}) => ({ code, label, detail: '', due_date: '2027-04-16', days_overdue: null, paid: '0.00', owed: '11440000.00', ...extra });
const stage = (position, name, percent, amount, ref, code, label, paidOn = null) => ({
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

function ready() {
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
        client: 'The client named on the signed SOW HFF-SOW-2026-014, signed Thu 10 Dec 2026.',
        contact: 'Adaora Nwosu received the signed SOW, so the invoice goes to them.',
        stage: 'The billing split agreed at Costing and signed by the client bills 40% when Pilot live is complete.',
        milestone: 'Pilot live was marked complete by Camala Chelsea, which is what this stage bills on.',
        line: 'What the invoice PDF prints: the project, the stage and its share of the signed fee.',
        amount: '40% of the signed SOW’s ₦28,600,000.00, exactly as signed. No tax is added.',
        due: 'Pilot live was planned to end Fri 16 Apr 2027; sent after that, it is due the day it is sent.',
        number: 'Given when the invoice is approved and issued: PSL-INV, the year and the next running number.',
        payment_instructions: 'PSL’s bank details for client payments are not set yet. They print as PSL to confirm.',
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

function issued(setUp = true) {
  const r = ready();
  return {
    ...r,
    station: 'send',
    invoice: { ...r.invoice, issue_id: 77, number: 'PSL-INV-2027-0001', pdf_url: '/api/v1/work/9304/invoice-stations/pdf' },
    prepare: { ...r.prepare, state: 'issued', can_approve: false, approve_reason: 'This invoice is already approved.', approved: { by: 'Ada Okafor', at: '2027-04-14T14:10:00Z' } },
    send: {
      ...r.send,
      delivery_revision: 'c'.repeat(64),
      email: {
        set_up: setUp,
        to: { name: 'Adaora Nwosu', email: 'adaora@harbourline.example' },
        subject: 'Invoice PSL-INV-2027-0001',
        note: 'Dear Adaora Nwosu,\n\nPlease find attached invoice PSL-INV-2027-0001 from PSL.\n\nThank you.\n',
        attachment: 'PSL-INV-2027-0001.pdf',
      },
      can_email: setUp,
      email_reason: setUp ? null : 'Email sending isn’t set up yet. Download the PDF, send it yourself and record how it went.',
      can_record: true,
      record_reason: null,
    },
    contract: { ...r.contract, record: { ...r.contract.record, invoiced: '20020000.00' }, stages: [r.contract.stages[0], { ...r.contract.stages[1], invoice_reference: 'PSL-INV-2027-0001', state: STATE('ready', 'Approved, not sent') }, r.contract.stages[2]] },
    paid: { ...r.paid, state: STATE('ready', 'Approved, not sent'), correction: { ...r.paid.correction, can_request: true, request_reason: null } },
  };
}

const SEND = { id: 5, kind: 'email', how: 'email', how_label: 'Email', sent_to: 'Adaora Nwosu', address: 'adaora@harbourline.example', sent_on: '2027-04-15', at: '2027-04-15T08:32:00Z', status: 'sent', status_label: 'Sent', copy: false, by: 'Ada Okafor', note: null };

function sent(code) {
  const r = issued();
  const payment = { id: 9, amount: code === 'paid' ? '11440000.00' : '5000000.00', currency: 'NGN', received_on: '2027-04-20', how: 'Bank transfer', reference: 'TRF-0420-558213', recorded_by: 'Ada Okafor', recorded_at: '2027-04-20T09:42:00Z', proof: null };
  const state = {
    sent: STATE('sent', 'Sent'),
    overdue: STATE('overdue', 'Overdue', { days_overdue: 3 }),
    part_overdue: STATE('overdue', 'Overdue', { days_overdue: 4, paid: '5000000.00', owed: '6440000.00' }),
    paid: STATE('paid', 'Paid', { paid: '11440000.00', owed: '0.00' }),
  }[code];
  const paidSum = code === 'paid' ? '20020000.00' : code === 'part_overdue' ? '13580000.00' : '8580000.00';
  const events = [
    { key: 'milestone', label: 'Pilot live completed', detail: 'By Camala Chelsea', at: '2027-04-14T10:20:00Z', on: null, tone: 'done' },
    { key: 'alerted', label: 'Finance alerted', detail: 'Pilot live is complete. The invoice is ready to prepare.', at: '2027-04-14T10:20:00Z', on: null, tone: 'done' },
    { key: 'approved', label: 'Approved', detail: 'Chidi filled it in; Ada Okafor approved it', at: '2027-04-14T14:10:00Z', on: null, tone: 'done' },
    { key: 'issued', label: 'Issued as PSL-INV-2027-0001', detail: 'Tax: not applied', at: '2027-04-14T14:10:00Z', on: null, tone: 'done' },
    { key: 'send-5', label: 'Sent by email to Adaora Nwosu', detail: 'From PSL Factory, with the PDF', at: '2027-04-15T08:32:00Z', on: null, tone: 'done' },
    ...(code === 'sent' ? [] : [{ key: 'overdue', label: 'Overdue', detail: 'Not marked paid by Fri 16 Apr 2027. Finance alerted the next morning', at: null, on: '2027-04-17', tone: 'alert' }]),
    ...(code === 'paid' || code === 'part_overdue' ? [{ key: 'payment-9', label: code === 'paid' ? 'Paid in full' : 'Payment recorded', detail: `${code === 'paid' ? '₦11,440,000.00' : '₦5,000,000.00'} received by bank transfer · recorded by Ada Okafor`, at: '2027-04-20T09:42:00Z', on: null, tone: 'done' }] : []),
  ];
  return {
    ...r,
    station: code === 'paid' ? null : 'paid',
    texts: { prepare: null, send: code === 'sent' || code === 'overdue' ? 'Sent 15 Apr' : null, paid: { sent: 'Due 16 Apr', overdue: 'Overdue · 3 days', part_overdue: 'Part-paid', paid: 'Paid in full · 20 Apr' }[code] },
    tag: code === 'overdue' ? { text: 'OVERDUE · 3 DAYS', tone: 'overdue' } : code === 'part_overdue' ? { text: 'PART-PAID · BALANCE OVERDUE', tone: 'overdue' } : null,
    send: { ...r.send, sends: [SEND], last_send_id: 5 },
    contract: { ...r.contract, record: { ...r.contract.record, paid: paidSum } },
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
    events,
  };
}

function read(id) {
  const r = ready();
  switch (id) {
    case 9302:
      return { ...r, invoice: null, prepare: { ...r.prepare, state: 'drafting', doing: 'Chidi is checking the milestone evidence.', can_approve: false, approve_reason: 'Chidi is still filling the invoice in.' } };
    case 9303: {
      const held = { reason: 'Finance returned the invoice: the milestone proof is the wrong file.', todo: 'Ask the PM for the client’s sign-off, then start the invoice again.', mine: true };
      return { ...r, prepare: { ...r.prepare, state: 'held', held, can_approve: false, approve_reason: held.reason } };
    }
    case 9304:
      return issued(true);
    case 9305:
      return issued(false);
    case 9306:
      return sent('sent');
    case 9307:
      return sent('overdue');
    case 9308:
      return sent('part_overdue');
    case 9309:
      return sent('paid');
    case 9310:
      return { ...r, invoice: { ...r.invoice, id: 32, replaces: 'PSL-INV-2027-0001', milestone: null }, prepare: { ...r.prepare, replacement: true } };
    default:
      return r;
  }
}

const LABELS = { prepare: 'Prepare', send: 'Send', paid: 'Paid' };
const WAITS = { prepare: 'the Finance Lead', send: 'Finance', paid: 'Finance' };
const NEXT = { prepare: 'Check Chidi’s invoice, then approve it.', send: 'Send the invoice from PSL Factory, or record how you sent it.', paid: 'Record the client’s payment when it arrives.' };

function tracking(id) {
  const r = read(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4102/tracking'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  const at = r.station === null ? 3 : ['prepare', 'send', 'paid'].indexOf(r.station);
  const stations = ['prepare', 'send', 'paid'].map((key, i) => ({ key, label: LABELS[key], role: WAITS[key], agent: false, status: i < at ? 'done' : i === at ? 'current' : 'todo' }));
  const mine = r.station !== null && !(r.station === 'prepare' && !r.prepare.can_approve);
  const next = r.station === null ? { text: 'Done. Nothing more is needed on this line.', for_you: false, target: null, button: null } : { text: NEXT[r.station], for_you: mine, target: mine ? 'invoice-stations' : null, button: mine ? 'Go to the invoice' : null };
  return { ...template, work_id: id, line: { stations, current_station: r.station, closed: false, next_step: next } };
}

function item(id) {
  const r = read(id);
  const [, template] = workLive({ method: 'get', url: new URL('http://mock/api/v1/work/4101'), scenario: undefined, csrfOk: true, persona: 'finance_lead' });
  return {
    ...template,
    id,
    case_id: CASE,
    title: 'Invoice preparation and delivery',
    line: 'pmo-finance/v1',
    state: r.station === null ? 'verified' : 'waiting',
    status_label: r.station === null ? 'Verified' : 'Waiting',
    reference: 'INV-PILOT',
    output_url: null,
    tracking_url: `/api/v1/work/${id}/tracking`,
    agent: null,
    blocker: r.prepare.state === 'held' ? 'INVOICE_DRAFT_HOLD: can_stop=False' : null,
    revision: r.revision,
    case_revision: r.case_revision,
    actions: [],
    available_control: [],
    current_activity: null,
    tasks: [],
    panels: [{ key: 'invoice-stations', url: `/api/v1/work/${id}/invoice-stations`, contract_path: '/api/v1/work/{work_id}/invoice-stations' }],
  };
}

/** One invoice page read or write. */
export function invoiceStationsLive({ method, url }) {
  const found = INVOICE_STATIONS_PATH.exec(url.pathname);
  const id = Number(found[1]);
  const part = found[2] ?? '';
  if (method === 'post') {
    if (part.endsWith('/approve') || part.endsWith('/correction')) return [200, part.endsWith('/approve') ? { approved_by: 'Ada Okafor', issued: false } : { state: 'replaced', replacement_id: 32 }];
    if (part.startsWith('/invoice-stations/')) return [201, {}];
    return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  }
  if (part === '') return [200, item(id)];
  if (part === '/history') return [200, { items: [], as_of: '2027-04-20T10:00:00Z', next_before: null }];
  if (part === '/tracking') return [200, tracking(id)];
  if (part === '/invoice-stations') return [200, read(id)];
  return [404, { code: 'not_found', message: 'This record is unavailable.' }];
}
