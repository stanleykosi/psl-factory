// 7 Dec 2026: Setup's costing rule for all of PSL in the live shape of contract 1.70.0 (SETUP-costing-f boards):
// GET|POST /setup/{case}/costing-rule on the PSL Nigeria home (workspace 7301). The board's state: version 1, a draft with
// Finance waiting to approve. A save makes a new draft and clears the approval; the PMO Lead (persona pmo_lead) and Finance
// (finance_lead) change it, and only Finance approves it (design engineer decision 7 Dec 2026, PSL to confirm): its one press
// approves the draft and puts it in use; the administrator (admin) may only use a draft Finance has already approved.
// The sample check stands in for the server's calculator (whole kobo, half up at each step) so the mock reads as the
// server does. Sample data: no business rules, no real rates or people.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route with it; w403, w409
// and w422 answer only the writes.

export const COSTING_RULE_PATH = /^\/api\/v1\/setup\/00000000-0000-4000-8000-000000007301\/(?:costing-rule|costing-workbook|costing-workbook\/check)$/;

const HOME = '00000000-0000-4000-8000-000000007301';
const BODIES = {
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  409: { code: 'conflict', message: 'The workspace changed. Reload and try again.' },
  422: { code: 'invalid_input', message: 'Developer: the daily rate must be more than zero. An unknown rate is never counted as zero.' },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const WRITES = { w403: [403, BODIES[403]], w409: [409, BODIES[409]], w422: [422, BODIES[422]] };
const NAMES = { pmo_lead: 'Kosisochukwu Alimba', finance_lead: 'Temisan Agbeyegbe', admin: 'Ada Admin' };
const ROLES = [
  ['pm_ba', 'PM/BA', '60000'], ['senior_developer', 'Senior Developer', '135000'], ['developer', 'Developer', '100000'],
  ['website_developer', 'Website Developer', '60000'], ['senior_uiux', 'Senior UI/UX', '75000'], ['uiux', 'UI/UX', '50000'],
  ['senior_qa', 'Senior QA Tester', '55000'], ['qa', 'QA Tester', '50000'], ['security', 'Security Engineer', '80000'],
  ['infrastructure', 'Infrastructure Engineer', '75000'], ['sharepoint', 'SharePoint Engineer', '218750'],
];
const CARD = {
  roles: ROLES.map(([key, name, daily_rate]) => ({ key, name, daily_rate })),
  margins: { standard: '0.2', baseline: '0.15', floor: '0.1' }, currency: 'NGN', contingency: { rate: '0.1', base: 'resource_cost' },
};

// 7 Dec 2026: the sample workbook a chosen file stands for (the mock cannot read Excel): four daily rates differ from the board's.
const WORKBOOK_RATES = { senior_developer: '140000', developer: '105000', security: '85000', sharepoint: '225000' };
const WORKBOOK_PERIOD = 'December 2026';
const WORKBOOK_DAYS = 22;
const MIB5 = 5 * 1024 * 1024;

let state;
export function resetCostingRuleLive() {
  state = {
    revision: 40, card: structuredClone(CARD), rule: { id: 901, version: 1 }, inUse: null, workbook: null, savedBy: NAMES.admin, finance: null,
    history: [{ at: '2026-12-06T15:40:00Z', by: NAMES.admin, text: 'Version 1 saved' }],
  };
}
resetCostingRuleLive();

// -- the stand-in calculator: whole kobo as BigInt, half up at each step ------------------------------------------------------
const kobo = (text) => {
  const [whole, frac = ''] = String(text).split('.');
  return BigInt(whole) * 100n + BigInt((frac + '00').slice(0, 2));
};
const times = (k, fraction) => {
  const [whole, frac = ''] = String(fraction).split('.');
  const scale = 10n ** BigInt(frac.length);
  const n = k * (BigInt(whole) * scale + BigInt(frac || '0'));
  return (n * 2n + scale) / (2n * scale);
};
const text = (k) => `${k / 100n}.${String(k % 100n).padStart(2, '0')}`;
const plus = (fraction) => {
  const [whole, frac = ''] = fraction.split('.');
  return `${BigInt(whole) + 1n}.${frac || '0'}`;
};

function sample(card) {
  const named = Object.fromEntries(card.roles.map((r) => [r.name.trim().toLowerCase(), r]));
  const picks = [named.developer, named['qa tester']];
  const spare = card.roles.filter((r) => !picks.includes(r));
  const chosen = picks.map((r) => r ?? spare.shift()).filter(Boolean).map((r, i) => ({ ...r, days: i === 0 ? 10 : 5 }));
  const lines = chosen.map((r) => ({ key: r.key, name: r.name, days: String(r.days), daily_rate: r.daily_rate, cost: text(kobo(r.daily_rate) * BigInt(r.days)) }));
  const team = lines.reduce((sum, l) => sum + kobo(l.cost), 0n);
  const contingency = times(team, card.contingency.rate);
  const total = team + contingency;
  return {
    lines, team_cost: text(team), contingency_rate: card.contingency.rate, contingency: text(contingency), total_cost: text(total),
    prices: ['standard', 'baseline', 'floor'].map((key) => ({ key, margin: card.margins[key], value: text(times(total, plus(card.margins[key]))) })),
  };
}

const canUpload = (persona) => ['admin', 'pmo_lead', 'finance_lead'].includes(persona);

function workbookRead() {
  const { workbook } = state;
  if (!workbook) return null;
  return {
    filename: workbook.filename, download_url: `/api/v1/setup/${HOME}/costing-workbook`, period: WORKBOOK_PERIOD, working_days: WORKBOOK_DAYS,
    monthly_rates: state.card.roles.map((r) => ({ key: r.key, monthly_rate: String(Number(r.daily_rate) * WORKBOOK_DAYS) })),
    uploaded_at: workbook.at, uploaded_by: workbook.by, changes: workbook.changes,
  };
}

function read(persona) {
  const { rule, inUse, finance } = state;
  const current = inUse?.id === rule.id;
  const onWorkbook = current && !!state.workbook;
  const isFinance = persona === 'finance_lead';
  const admin = persona === 'admin';
  const editor = admin || persona === 'pmo_lead' || isFinance;
  // Finance's one press approves the draft and puts it in use; an administrator may only use a draft Finance approved
  const useReason = current ? 'This version is in use for PSL.' : finance ? (admin || finance.by === NAMES[persona] ? null : 'The Finance approver or Administration puts the rule in use for PSL.') : isFinance ? null : 'Waiting for Finance to approve.';
  return {
    revision: state.revision, organisation: 'PSL Nigeria', is_home: true, home_case_id: HOME, card: state.card,
    rule: { id: rule.id, version: rule.version, state: current ? 'in_use' : 'draft', saved_by: state.savedBy, saved_at: '2026-12-06T15:40:00Z', saved_by_you: state.savedBy === NAMES[persona] },
    in_use: inUse,
    confirmations: onWorkbook ? [] : [
      { key: 'finance', role: 'Finance', status: finance ? 'confirmed' : 'waiting', by: finance?.by ?? null, at: finance?.at ?? null, people: [NAMES.finance_lead],
        yours: isFinance, can: isFinance && !finance, reason: finance || isFinance ? null : 'Only Finance approves the costing rule.' },
    ],
    sample: sample(state.card),
    can: { edit: editor, use: useReason === null }, edit_reason: editor ? null : 'Only the PMO Lead or Finance changes the costing rule.', use_reason: useReason,
    default_contingency: { rate: '0.1', base: 'resource_cost' }, history: state.history,
    can_upload_workbook: canUpload(persona), workbook: workbookRead(),
  };
}

const NOW = () => new Date().toISOString();
const json = (raw) => {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
};

function write(body, persona) {
  if (!body || typeof body.action !== 'string' || !Number.isInteger(body.revision)) return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  if (body.revision !== state.revision) return [409, BODIES[409]];
  const by = NAMES[persona] ?? 'Someone';
  if (body.action === 'save') {
    if (!['admin', 'pmo_lead', 'finance_lead'].includes(persona)) return [403, BODIES[403]];
    for (const r of body.card?.roles ?? []) {
      const rate = String(r.daily_rate ?? '').trim();
      if (rate === '') return [422, { code: 'invalid_input', message: `${r.name}: enter the daily rate. An unknown rate is never counted as zero.` }];
      if (!/^\d+(\.\d{1,2})?$/.test(rate)) return [422, { code: 'invalid_input', message: `${r.name} daily rate: enter a number.` }];
      if (Number(rate) === 0) return [422, { code: 'invalid_input', message: `${r.name}: the daily rate must be more than zero. An unknown rate is never counted as zero.` }];
    }
    state.card = { ...body.card, roles: body.card.roles.map((r) => ({ ...r, daily_rate: String(Number(r.daily_rate)) })) };
    state.rule = { id: state.rule.id + 1, version: state.rule.version + 1 };
    state.finance = null;
    state.savedBy = by;
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} saved` });
  } else if (body.action === 'confirm') {
    if (body.rule_id !== state.rule.id) return [422, { code: 'invalid_input', message: 'The costing rule changed since you opened it; refresh and look at the newest version.' }];
    if (persona !== 'finance_lead') return [403, BODIES[403]];
    if (state.finance) return [422, { code: 'invalid_input', message: 'Finance has already approved this version.' }];
    state.finance = { by, at: NOW() };
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} approved by Finance` });
  } else if (body.action === 'use') {
    if (body.rule_id !== state.rule.id) return [422, { code: 'invalid_input', message: 'The costing rule changed since you opened it; refresh and look at the newest version.' }];
    if (!state.finance) {
      if (persona !== 'finance_lead') return [403, BODIES[403]];
      state.finance = { by, at: NOW() };
      state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} approved by Finance` });
    } else if (persona !== 'admin' && state.finance.by !== by) return [403, BODIES[403]];
    state.inUse = { ...state.rule };
    state.workbook = null;
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} put in use for PSL` });
  } else {
    return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  }
  state.revision += 1;
  return [201, { id: state.rule.id, revision: state.revision }];
}

// -- the workbook: a check that stores nothing, then an upload that puts the same rates in use --------------------------------

/** The file name and the revision of a multipart body, which is all the mock reads. */
function multipart(raw) {
  const name = /filename="([^"]*)"/.exec(raw)?.[1] ?? '';
  const revision = /name="revision"\r?\n\r?\n(\d+)/.exec(raw)?.[1];
  return { name, revision: revision === undefined ? null : Number(revision), size: raw.length };
}

const UNREADABLE = [422, { code: 'invalid_input', message: 'Choose PSL’s Excel costing workbook (.xlsx, up to 5 MiB).' }];

function workbookCard() {
  return { ...state.card, roles: state.card.roles.map((r) => ({ ...r, daily_rate: WORKBOOK_RATES[r.key] ?? r.daily_rate })) };
}

function check(raw, persona) {
  if (!canUpload(persona)) return [403, BODIES[403]];
  const { name, size } = multipart(raw);
  if (!/\.xlsx$/i.test(name) || size > MIB5) return UNREADABLE;
  const next = workbookCard();
  const roles = next.roles.map((r) => {
    const now = state.card.roles.find((x) => x.key === r.key)?.daily_rate ?? null;
    return { key: r.key, name: r.name, monthly_rate: String(Number(r.daily_rate) * WORKBOOK_DAYS), now_rate: now, daily_rate: r.daily_rate, changed: now !== r.daily_rate };
  });
  const margins = ['standard', 'baseline', 'floor'].map((key) => ({ key, now: state.card.margins[key], workbook: next.margins[key] }));
  margins.push({ key: 'contingency', now: state.card.contingency.rate, workbook: next.contingency.rate });
  return [200, {
    filename: name, period: WORKBOOK_PERIOD, working_days: WORKBOOK_DAYS, now_working_days: WORKBOOK_DAYS,
    roles, rates_changed: roles.filter((r) => r.changed).length, margins, assumptions_same: true,
  }];
}

function upload(raw, persona) {
  if (!canUpload(persona)) return [403, BODIES[403]];
  const { name, revision, size } = multipart(raw);
  if (!/\.xlsx$/i.test(name) || size > MIB5 || revision === null) return UNREADABLE;
  if (revision !== state.revision) return [409, BODIES[409]];
  const before = state.card;
  state.card = workbookCard();
  const rates = state.card.roles.filter((r) => r.daily_rate !== before.roles.find((x) => x.key === r.key)?.daily_rate)
    .map((r) => ({ key: r.key, previous_rate: before.roles.find((x) => x.key === r.key)?.daily_rate ?? null }));
  state.rule = { id: state.rule.id + 1, version: state.rule.version + 1 };
  state.inUse = { ...state.rule };
  state.finance = null;
  const by = NAMES[persona] ?? 'Someone';
  state.savedBy = by;
  state.workbook = { filename: name, at: NOW(), by, changes: { rates, assumptions_same: true } };
  state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} saved` }, { at: NOW(), by, text: `Version ${state.rule.version} put in use for PSL` });
  state.revision += 1;
  return [201, { id: state.rule.id, revision: state.revision, projects_waiting: 0 }];
}

export function costingRuleLive({ method, scenario, csrfOk, persona, raw, path = '' }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  const workbook = path.endsWith('/costing-workbook');
  const checking = path.endsWith('/costing-workbook/check');
  if (method === 'get' && !workbook && !checking) return [200, read(persona)];
  if (method !== 'post') return [404, BODIES[404]];
  if (scenario === 'csrf_failed' || !csrfOk) return [403, CSRF_FAILED];
  if (WRITES[scenario]) return WRITES[scenario];
  if (checking) return check(raw, persona);
  if (workbook) return upload(raw, persona);
  return write(json(raw), persona);
}
