// F-100: the payment reminder (SCR-32) in the live 1.24.0 shapes: GET and POST /projects/{case}/invoices/{issue}/reminder and
// POST .../reminder/actions. The invoice ids 7501 to 7510 only (the case is 00000000-0000-4000-8000-00000000nnnn, served as P-nnnn);
// the board's INV-0391 (P-0102, issue 34) is the same invoice as 7501 so the Payments click-through lands on it. Finance only:
// personas pm and none answer 403. Sample data; no business rules; nothing is ever sent.
// 7501 nothing drafted yet (suggested text, one attachment); 7502 a draft ready, can schedule; 7503 held (no sender configured);
// 7504 scheduled; 7505 sent, not confirmed (mailbox, can confirm, two proofs); 7506 sent, not confirmed (manual, cannot confirm);
// 7507 delivered, with timing; 7508 no recipient and cannot schedule; 7509 a draft ready, another currency and no due date;
// 7510 a set-aside reminder and a new one possible.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; w409, w422,
// w500, w503 answer only the writes and run nothing; w503ran (the write ran, then 503) and wdrop (the write ran, the answer is lost).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';

export const REMINDER_PATH = /^\/api\/v1\/projects\/P-(\d{4})\/invoices\/(\d+)\/reminder(\/actions)?$/;

const here = dirname(fileURLToPath(import.meta.url));
const contract = JSON.parse(readFileSync(join(here, '..', '..', 'contracts', 'psl-factory.openapi.json'), 'utf8'));
const ajv = new Ajv2020({ allErrors: true, strict: true });
addFormats(ajv);
const operation = contract.paths['/api/v1/projects/{case_id}/invoices/{issue_id}/reminder'];
const validateRead = ajv.compile(operation.get.responses['200'].content['application/json'].schema);

const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This invoice is not available.' },
  409: { code: 'stale_revision', message: 'Someone changed this reminder since you opened it.' },
  422: { code: 'invalid', message: 'The request was not accepted.', fields: [{ name: 'subject', message: 'The subject is not accepted.' }] },
  500: { code: 'server_error', message: 'Something broke.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const FAIL = { w409: 409, w422: 422, w500: 500, w503: 503 };
const NOT_FINANCE = { code: 'forbidden', message: 'Payments are for Finance.' };

const SUBJECT = 'Payment reminder: invoice INV-0391';
const MESSAGE = 'Dear Mr Obi,\n\nOur records show invoice INV-0391 is still open. Please let us know when payment will be made.\n\nThank you,\nChidi Okeke, PSL Finance';
const RECIPIENT = { id: 31, name: 'Ngozi Obi', email: 'ngozi.obi@kora.example' };
const attachments = [{ id: 51, label: 'INV-0391.pdf' }];
const dispatchOf = (patch) => ({ id: 901, mode: 'synthetic_mailbox', scheduled_for: null, receipt: null, ...patch });
const item = (patch) => ({ id: 801, number: 1, subject: SUBJECT, message: MESSAGE, set_aside: false, attachment_url: null, mailbox_download_url: null, dispatch: null, ...patch });
const RECEIPT = { id: 951, reference: 'MBX-0001', delivered: true, recorded_at: '2026-11-25T10:15:00Z' };

const base = {
  revision: 12,
  reference: 'INV-0391',
  balance: { due_date: '2026-10-22', currency: 'NGN', amount_basis: 'outstanding', owed: '6800000.00' },
  recipient: RECIPIENT,
  suggested_subject: SUBJECT,
  suggested_message: MESSAGE,
  mode: 'synthetic_mailbox',
  hold: null,
  timing: null,
  can_prepare: true,
  can_schedule: true,
  can_confirm: false,
  history: [],
  attachments,
  receipt_proofs: [],
};
const START = {
  7501: {},
  7502: { history: [item({})] },
  7503: { hold: 'No sender is configured for reminders', can_prepare: false, can_schedule: false, history: [item({})] },
  7504: { history: [item({ dispatch: dispatchOf({ scheduled_for: '2030-11-30T09:00:00Z' }) })] },
  7505: { can_confirm: true, history: [item({ dispatch: dispatchOf({}) })], receipt_proofs: [{ id: 61, label: 'Mailbox log, 25 Nov' }, { id: 62, label: 'Client email reply' }] },
  7506: { mode: 'manual_evidence', can_confirm: false, history: [item({ dispatch: dispatchOf({ mode: 'manual_evidence' }) })] },
  7507: { timing: { minimum_days_between: 7, earliest_date: '2026-12-07', awaiting_receipt: false }, history: [item({ dispatch: dispatchOf({ receipt: RECEIPT }) })] },
  7508: { recipient: null, can_schedule: false, history: [item({})] },
  7509: { balance: { due_date: null, currency: 'USD', amount_basis: 'outstanding', owed: '12000.00' }, timing: { minimum_days_between: 14, earliest_date: null, awaiting_receipt: true }, history: [item({})] },
  7510: { history: [item({ set_aside: true })] },
};
// the board's INV-0391 row is the first fixture
const idOf = (project, issue) => (project === '0102' && issue === 34 ? 7501 : Number(project) === issue && START[issue] ? issue : null);

let live = {};
export const resetReminderLive = () => {
  live = {};
};
const current = (id) => live[id] ?? { ...base, ...START[id] };
const latest = (c) => [...c.history].sort((a, b) => b.number - a.number)[0];
const text = (v, max) => typeof v === 'string' && v.trim() !== '' && v.length <= max;
const invalid = (name, message) => [422, { code: 'invalid', message, fields: [{ name, message }] }];

const KEYS = {
  draft: ['revision', 'subject', 'message', 'attachment_id', 'attachment_checked'],
  send: ['action', 'draft_id', 'revision'],
  set_aside: ['action', 'draft_id', 'revision', 'reason'],
  cancel_schedule: ['action', 'dispatch_id', 'revision'],
  check_mailbox: ['action', 'dispatch_id'],
  confirm: ['action', 'dispatch_id', 'revision', 'evidence_id', 'delivered', 'reference'],
};
const sameKeys = (body, kind) => {
  const want = kind === 'send' && 'scheduled_for' in body ? [...KEYS.send, 'scheduled_for'] : KEYS[kind];
  return Object.keys(body).length === want.length && want.every((k) => k in body);
};

function writeDraft(id, c, body) {
  if (!sameKeys(body, 'draft')) return [400, BODIES[400]];
  if (!c.can_prepare) return [403, BODIES[403]];
  if (body.revision !== c.revision) return [409, BODIES[409]];
  if (!text(body.subject, 180)) return invalid('subject', 'Add a subject of up to 180 characters.');
  if (!text(body.message, 10000)) return invalid('message', 'Add a message.');
  if (body.attachment_id !== null && !c.attachments.some((a) => a.id === body.attachment_id)) return invalid('attachment_id', 'Choose a listed attachment.');
  if (typeof body.attachment_checked !== 'boolean') return [400, BODIES[400]];
  const number = Math.max(0, ...c.history.map((h) => h.number)) + 1;
  const saved = item({ id: 800 + number, number, subject: body.subject, message: body.message, attachment_url: body.attachment_id === null ? null : `/cases/00000000-0000-4000-8000-00000000${id}/finance/reminders/${id}/drafts/${800 + number}/attachment`, dispatch: null });
  live[id] = { ...c, revision: c.revision + 1, history: [...c.history, saved] };
  return [201, saved];
}

function writeAction(id, c, body) {
  const kind = body.action;
  if (!KEYS[kind] || kind === 'draft' || !sameKeys(body, kind)) return [400, BODIES[400]];
  const open = [...c.history].sort((a, b) => b.number - a.number).find((h) => h.dispatch && h.dispatch.receipt === null);
  if (kind !== 'check_mailbox' && body.revision !== c.revision) return [409, BODIES[409]];
  const next = (history, extra = {}) => {
    live[id] = { ...c, ...extra, revision: c.revision + 1, history };
    return live[id];
  };
  const replace = (target, patch) => c.history.map((h) => (h === target ? { ...h, ...patch } : h));
  if (kind === 'send' || kind === 'set_aside') {
    const draft = latest(c);
    if (!draft || draft.set_aside || draft.dispatch || draft.id !== body.draft_id) return invalid('draft_id', 'Use the current draft.');
    if (kind === 'set_aside') {
      if (!text(body.reason, 1000)) return invalid('reason', 'Say why this is being set aside.');
      const after = next(replace(draft, { set_aside: true }));
      return [200, { revision: after.revision, dispatch: null, receipt: null }];
    }
    if (c.hold) return invalid('hold', c.hold);
    if (!c.recipient) return invalid('recipient', 'No recipient is set up for this invoice.');
    if ('scheduled_for' in body && (!c.can_schedule || Number.isNaN(Date.parse(body.scheduled_for)))) return invalid('scheduled_for', 'Scheduling is not available for this reminder.');
    const dispatch = dispatchOf({ id: 900 + draft.number, mode: c.mode ?? 'synthetic_mailbox', scheduled_for: body.scheduled_for ?? null });
    const after = next(replace(draft, { dispatch }), { can_confirm: c.can_confirm });
    return [200, { revision: after.revision, dispatch, receipt: null }];
  }
  if (!open || open.dispatch.id !== body.dispatch_id) return invalid('dispatch_id', 'Use the current delivery.');
  if (kind === 'cancel_schedule') {
    if (!open.dispatch.scheduled_for) return invalid('dispatch_id', 'This delivery is not scheduled.');
    const after = next(replace(open, { dispatch: null }));
    return [200, { revision: after.revision, dispatch: null, receipt: null }];
  }
  if (kind === 'check_mailbox') {
    if (open.dispatch.mode !== 'synthetic_mailbox') return invalid('dispatch_id', 'There is no mailbox to check.');
    // the mailbox shows the message arrived
    const dispatch = { ...open.dispatch, receipt: { ...RECEIPT, id: 952, reference: 'MBX-0002' } };
    const after = next(replace(open, { dispatch }));
    return [200, { revision: after.revision, dispatch, receipt: dispatch.receipt }];
  }
  if (!c.can_confirm) return [403, BODIES[403]];
  if (!c.receipt_proofs.some((p) => p.id === body.evidence_id)) return invalid('evidence_id', 'Choose a listed proof.');
  if (typeof body.delivered !== 'boolean') return invalid('delivered', 'Say whether it was delivered.');
  if (!text(body.reference, 160)) return invalid('reference', 'Add the reference.');
  const dispatch = { ...open.dispatch, receipt: { id: 953, reference: body.reference, delivered: body.delivered, recorded_at: '2026-11-29T09:00:00Z' } };
  const after = next(replace(open, { dispatch }));
  return [200, { revision: after.revision, dispatch, receipt: dispatch.receipt }];
}

/** One reminder read or write. `scenario` is the cookie or header value. */
export function reminderLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const found = REMINDER_PATH.exec(url.pathname);
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'pm' || persona === 'none') return [403, NOT_FINANCE];
  const id = idOf(found[1], Number(found[2]));
  if (id === null) return [404, BODIES[404]];
  const c = current(id);
  const actions = found[3] === '/actions';
  if (method === 'get') {
    if (actions) return [405, { code: 'method_not_allowed', message: 'Write only.' }];
    const body = { ...c, issue_id: Number(found[2]) };
    if (!validateRead(body)) throw new Error(`reminders mock: reply is not valid: ${ajv.errorsText(validateRead.errors)}`);
    return [200, body];
  }
  if (method !== 'post') return [405, { code: 'method_not_allowed', message: 'Not allowed.' }];
  if (!csrfOk) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return [400, BODIES[400]];
  }
  if (scenario === 'wdrop0') return ['drop'];
  if (FAIL[scenario]) return [FAIL[scenario], BODIES[FAIL[scenario]]];
  const reply = actions ? writeAction(id, c, body) : writeDraft(id, c, body);
  if (reply[0] >= 400) return reply;
  if (scenario === 'wdrop') return ['drop'];
  if (scenario === 'w503ran') return [503, BODIES[503]];
  return reply;
}
