// 7 Dec 2026: Setup's costing rule for all of PSL in the live shape of contract 1.70.0 (SETUP-costing-f boards):
// GET|POST /setup/{case}/costing-rule on the PSL Nigeria home (workspace 7301). The board's state: version 1, a draft with
// the PMO Lead's confirmation and Finance waiting. A save makes a new draft and clears both confirmations; the PMO Lead
// (persona pmo_lead) and Finance (finance_lead) change and confirm it (7 Dec 2026); either confirmer, or the administrator
// (admin), uses it for PSL once both have confirmed. One person never gives both confirmations.
// The sample check stands in for the server's calculator (whole kobo, half up at each step) so the mock reads as the
// server does. Sample data: no business rules, no real rates or people.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route with it; w403, w409
// and w422 answer only the writes.

export const COSTING_RULE_PATH = /^\/api\/v1\/setup\/00000000-0000-4000-8000-000000007301\/costing-rule$/;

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

let state;
export function resetCostingRuleLive() {
  state = {
    revision: 40, card: structuredClone(CARD), rule: { id: 901, version: 1 }, inUse: null,
    pmo: { by: NAMES.pmo_lead, at: '2026-12-06T16:05:00Z' }, finance: null,
    history: [
      { at: '2026-12-06T16:05:00Z', by: NAMES.pmo_lead, text: 'Version 1 confirmed as PMO Lead' },
      { at: '2026-12-06T15:40:00Z', by: NAMES.admin, text: 'Version 1 saved' },
    ],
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

function read(persona) {
  const { rule, inUse, pmo, finance } = state;
  const current = inUse?.id === rule.id;
  const isPmo = persona === 'pmo_lead';
  const isFinance = persona === 'finance_lead';
  const both = pmo && finance;
  const admin = persona === 'admin';
  const editor = admin || isPmo || isFinance;
  const confirmed = [pmo?.by, finance?.by].includes(NAMES[persona]);
  const useReason = current ? 'This version is in use for PSL.' : !both ? 'Turns on when both have confirmed.' : admin || confirmed ? null : 'The PMO Lead or Finance who confirmed it puts the rule in use for PSL.';
  return {
    revision: state.revision, organisation: 'PSL Nigeria', is_home: true, home_case_id: HOME, card: state.card,
    rule: { id: rule.id, version: rule.version, state: current ? 'in_use' : 'draft', saved_by: NAMES.admin, saved_at: '2026-12-06T15:40:00Z' },
    in_use: inUse,
    confirmations: [
      { key: 'pmo_lead', role: 'PMO Lead', status: pmo ? 'confirmed' : 'waiting', by: pmo?.by ?? null, at: pmo?.at ?? null, people: [NAMES.pmo_lead],
        yours: isPmo, can: isPmo && !pmo, reason: pmo || isPmo ? null : 'Only the PMO Lead confirms the rule.' },
      { key: 'finance', role: 'Finance', status: finance ? 'confirmed' : 'waiting', by: finance?.by ?? null, at: finance?.at ?? null, people: [NAMES.finance_lead],
        yours: isFinance, can: isFinance && !!pmo && !finance,
        reason: finance ? null : !pmo ? 'Finance confirms after the PMO Lead.' : isFinance ? null : 'Only Finance confirms the sample check, as someone other than the PMO Lead who confirmed it.' },
    ],
    sample: sample(state.card),
    can: { edit: editor, use: useReason === null }, edit_reason: editor ? null : 'Only the PMO Lead or Finance changes the costing rule.', use_reason: useReason,
    default_contingency: { rate: '0.1', base: 'resource_cost' }, history: state.history,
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
    state.pmo = null;
    state.finance = null;
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} saved` });
  } else if (body.action === 'confirm') {
    if (body.rule_id !== state.rule.id) return [422, { code: 'invalid_input', message: 'The costing rule changed since you opened it; refresh and look at the newest version.' }];
    if (body.as === 'pmo_lead') {
      if (persona !== 'pmo_lead') return [403, BODIES[403]];
      if (state.pmo) return [422, { code: 'invalid_input', message: 'The PMO Lead has already confirmed this version.' }];
      state.pmo = { by, at: NOW() };
    } else {
      if (persona !== 'finance_lead') return [403, BODIES[403]];
      if (!state.pmo) return [422, { code: 'invalid_input', message: 'Finance confirms after the PMO Lead has confirmed the rule.' }];
      if (state.finance) return [422, { code: 'invalid_input', message: 'Finance has already confirmed this version.' }];
      state.finance = { by, at: NOW() };
    }
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} confirmed as ${body.as === 'pmo_lead' ? 'PMO Lead' : 'Finance'}` });
  } else if (body.action === 'use') {
    if (persona !== 'admin' && ![state.pmo?.by, state.finance?.by].includes(by)) return [403, BODIES[403]];
    if (!state.pmo || !state.finance) return [422, { code: 'invalid_input', message: 'Use for PSL turns on when the PMO Lead and Finance have both confirmed.' }];
    state.inUse = { ...state.rule };
    state.history.unshift({ at: NOW(), by, text: `Version ${state.rule.version} put in use for PSL` });
  } else {
    return [400, { code: 'bad_request', message: 'We could not read that request.' }];
  }
  state.revision += 1;
  return [201, { id: state.rule.id, revision: state.revision }];
}

export function costingRuleLive({ method, scenario, csrfOk, persona, raw }) {
  const status = Number(scenario);
  if (BODIES[status]) return [status, BODIES[status]];
  if (persona === 'none') return [404, BODIES[404]];
  if (method === 'get') return [200, read(persona)];
  if (method !== 'post') return [404, BODIES[404]];
  if (scenario === 'csrf_failed' || !csrfOk) return [403, CSRF_FAILED];
  if (WRITES[scenario]) return WRITES[scenario];
  return write(json(raw), persona);
}
