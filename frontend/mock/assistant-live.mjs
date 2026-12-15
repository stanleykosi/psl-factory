// F-66: the assistant in the live contract: GET/POST /assistant/conversations, GET /assistant/conversations/{id},
// POST …/messages (202), POST /assistant/turns/{turn}/transfer, GET/POST …/draft, GET …/draft-options, POST …/start, the intake-sources
// read for the invoice draft, and POST /cases/{case}/files for a case the mock knows (an image for a question). Ids 9600 to 9699 only
// (upload ids 9650 up, started work ids 9601 up); seeded IDs end in 96nn. First sends keep both client UUIDs. Sample data, no business rules; a
// question is never answered by a model here: a queued message becomes running on the next read and answered on the one after.
// Conversations: 9601 answered (sources, an image), 9602 running, 9603 none yet, 9604 held, 9605 drafted (planning), 9606 transferable,
// 9607 source changed, 9608 already started (work 9601), 9609 queued, 9610 drafted (invoice, intake sources), 9611 empty with question options.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers every route here with it; r403, r404 answer only
// the conversation read; unset answers a question with the "needs a configured model" refusal; w403, w409, w422, w429, w500 answer only the
// writes; wdrop (the write ran, the answer is lost) and wdrop0 (nothing ran); u415 and u422 answer the image upload; d403 refuses department scope.
const UUID = (n) => `96000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const CASE = (n) => `00000000-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const NOW = '2026-11-26T09:00:00Z';
const SHA = 'a'.repeat(64);

export const ASSISTANT_LIVE_PATH = /^\/api\/v1\/assistant\/(conversations(?:\/([^/]+)(\/(?:messages|organize))?)?|turns\/([^/]+)(?:\/(transfer|draft|draft-options|start))?)$/;
export const ASSISTANT_FILES_PATH = /^\/api\/v1\/cases\/([0-9a-f-]{36})\/files$/;
export const ASSISTANT_INTAKE_PATH = /^\/api\/v1\/projects\/([0-9a-f-]{36})\/intake-sources$/;

const BODIES = {
  400: { code: 'bad_request', message: 'We could not read that request.' },
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'We could not find that record.' },
  409: { code: 'stale_version', message: 'Someone changed this since you opened it.' },
  413: { code: 'too_large', message: 'That is too large.' },
  415: { code: 'unsupported', message: 'That is not accepted.' },
  422: { code: 'invalid_input', message: 'The request was not accepted.', fields: [{ name: 'reference', message: 'Enter a work reference.' }] },
  429: { code: 'rate_limited', message: 'Too many requests.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const NO_MODEL = { code: 'invalid_input', message: 'The department assistant needs a configured model.' };
const WRITE = { w403: 403, w409: 409, w422: 422, w429: 429, w500: 500 };

const TURN = (n) => `a${String(n).padStart(7, '0')}-0000-4000-8000-0000000096${String(n).padStart(2, '0')}`;
const turn = (n, patch) => ({ id: TURN(n), question: 'What is the status of the Ojo Foods weekly report?', status: 'answered', answer: 'The report is drafted and waiting for the PMO review.', sources: [{ label: 'Weekly report', django_url: '/work/9601/' }, { label: 'Ojo Foods', django_url: `/projects/${CASE(1)}/` }], at: NOW, started_at: '2026-11-26T09:00:02Z', finished_at: '2026-11-26T09:00:09Z', image_upload_ids: [], started_work_id: null, draft_url: null, transfer_url: null, ...patch });
const conversation = (n, agent, title, messages, patch = {}) => ({ conversation_id: UUID(n), case_id: CASE(n), scope: 'project', agent, updated_at: `2026-11-26T09:${String(60 - n).padStart(2, '0')}:00Z`, django_url: `/assistant/${UUID(n)}/`, title, messages, available_sources: [{ key: 'k'.repeat(63) + 'a', label: 'Workspace' }, { key: 'k'.repeat(63) + 'b', label: 'Weekly report' }, { key: 'k'.repeat(63) + 'c', label: 'Milestone handoff' }, { key: 'k'.repeat(63) + 'd', label: 'Current planning packet' }, { key: 'k'.repeat(63) + 'e', label: 'Commercial requirements' }, { key: 'k'.repeat(63) + 'f', label: 'Meeting notes' }], question_options: [], ...patch });
const draftUrl = (n) => `/work/new/?definition=planning%2Fv1&case=${CASE(n)}&assistant_turn=${TURN(n)}`;

const seed = () => [
  conversation(1, 'tola', 'Ojo Foods weekly report', [turn(1, { image_upload_ids: [9651, 9652] })]),
  conversation(2, 'chidi', 'Invoice for milestone 2', [turn(2, { question: 'Which invoice is next?', status: 'running', answer: null, sources: [], finished_at: null })]),
  conversation(3, 'tola', 'Lagos rollout plan', []),
  conversation(4, 'tola', 'Bid cost question', [turn(4, { question: 'What did we bill Ojo Foods?', status: 'held', answer: 'internal text that is never shown', sources: [], finished_at: null })]),
  conversation(5, 'tola', 'Plan the next sprint', [turn(5, { question: 'Draft the planning work for this sprint.', answer: 'I drafted the planning work from the current packet. Check it and start it when you are ready.', draft_url: draftUrl(5) })]),
  conversation(6, 'tola', 'Invoice question for Chidi', [turn(6, { question: 'Who prepares the invoice?', answer: 'Invoices are prepared by Chidi.', transfer_agent: 'chidi', transfer_url: `/api/v1/assistant/turns/${TURN(6)}/transfer` })]),
  conversation(7, 'tola', 'Changed sources', [turn(7, { question: 'Summarise the plan.', status: 'source_changed', answer: null, sources: [], finished_at: null })]),
  conversation(8, 'tola', 'Started planning', [turn(8, { question: 'Start the planning work.', answer: 'The planning work is started.', started_work_id: 9601 })]),
  conversation(9, 'tola', 'Waiting question', [turn(9, { question: 'Anything new?', status: 'queued', answer: null, sources: [], started_at: null, finished_at: null })]),
  conversation(10, 'chidi', 'Invoice draft', [turn(10, { question: 'Prepare the invoice for milestone 2.', answer: 'I prepared an invoice draft from the handoff.', draft_url: draftUrl(10).replace('planning%2Fv1', 'pmo-finance%2Fv1') })]),
  conversation(11, 'tola', 'Suggestions', [], { question_options: ['What is the status of this project?', 'Which milestones are late?'] }),
];

let state;
export function resetAssistantLive() {
  state = { conversations: seed(), keys: new Map(), requests: new Map(), pinOrder: 0, reads: new Map(), drafts: new Map(), uploads: 0, log: [] };
}
resetAssistantLive();

export const assistantLiveLog = () => state.log;

const lastStatus = (c) => (c.messages.length === 0 ? null : c.messages[c.messages.length - 1].status);
const row = (c) => ({
  conversation_id: c.conversation_id, case_id: c.case_id, scope: c.scope, agent: c.agent, updated_at: c.updated_at,
  django_url: c.django_url, title: c.title, last_status: lastStatus(c),
  pinned: !!c.pinOrder, archived: !!c.archived, can_rename: c.can_rename !== false,
  custom_title: c.custom_title ?? null, topic: c.custom_title || c.topic || '',
});

function historyPage(url) {
  const archived = url.searchParams.get('archived') === '1';
  const before = url.searchParams.get('before');
  const order = state.conversations.filter((c) => !!c.archived === archived)
    .sort((a, b) => (b.pinOrder ?? 0) - (a.pinOrder ?? 0)
      || b.updated_at.localeCompare(a.updated_at) || b.conversation_id.localeCompare(a.conversation_id));
  const start = before ? order.findIndex((c) => c.conversation_id === before) + 1 : 0;
  if (before && !start) return [404, BODIES[404]];
  const items = order.slice(start, start + 25).map(row);
  const next_before = order.length > start + items.length ? items.at(-1).conversation_id : null;
  return [200, { items, as_of: NOW, next_before }];
}

function organizeHistory(c, body, scenario) {
  if (!c) return [404, BODIES[404]];
  if (WRITE[scenario]) return [WRITE[scenario], BODIES[WRITE[scenario]]];
  if (scenario === 'wdrop0') return ['drop'];
  const { action, name } = body ?? {};
  if ((action === 'rename') !== (name !== undefined)) return [422, BODIES[422]];
  if (action === 'rename') {
    if (c.can_rename === false) return [403, BODIES[403]];
    if (typeof name !== 'string' || [...name].length > 88 || name.includes('\0')) return [422, BODIES[422]];
    c.custom_title = name.trim().replace(/\s+/g, ' ') || null;
  } else if (action === 'pin' && !c.archived) {
    if (!c.pinOrder) c.pinOrder = ++state.pinOrder;
  } else if (action === 'unpin') c.pinOrder = 0;
  else if (action === 'archive') {
    c.archived = true;
    c.pinOrder = 0;
  } else if (action === 'restore') c.archived = false;
  else return [422, BODIES[422]];
  state.log.push({ op: 'organize', conversation: c.conversation_id, action });
  return scenario === 'wdrop' ? ['drop'] : [200, row(c)];
}
const byId = (id) => state.conversations.find((c) => c.conversation_id === id);
const turnOwner = (turnId) => state.conversations.find((c) => c.messages.some((m) => m.id === turnId));
export const assistantKnowsCase = (caseId) => state?.conversations.some((c) => c.case_id === caseId) ?? false;

const bodyOf = (rawBytes) => {
  try {
    return JSON.parse(Buffer.from(rawBytes ?? []).toString('utf8') || '{}');
  } catch {
    return null;
  }
};

// Simulate one atomic opening. Validate before adding any conversation, and
// replay the original message even while it is still queued or running.
function sendMessage(id, body, scenario) {
  const opening = body?.open_with !== undefined;
  let c = byId(id);
  if (!c && !opening) return [404, BODIES[404]];
  if (!body || typeof body.text !== 'string' || !body.idempotency_key) return [422, BODIES[422]];
  const key = body.idempotency_key;
  if (opening) {
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    if (!uuid.test(id) || !uuid.test(key) || id === key || !['tola', 'chidi', 'zainab'].includes(body.open_with)
      || 'scope' in body || 'case_id' in body) return [422, BODIES[422]];
    if (scenario === 'd403') return [403, BODIES[403]];
    if (c && (c.scope !== 'department' || c.agent !== body.open_with || (c.messages.length && c.messages[0].id !== key))) return [409, BODIES[409]];
  }
  if (scenario === 'unset') return [422, NO_MODEL];
  if (WRITE[scenario]) return [WRITE[scenario], BODIES[WRITE[scenario]]];
  const question = body.text.trim();
  if (!question) return [422, { code: 'invalid_input', message: 'Enter a message.' }];
  const sources = body.source_keys ?? [];
  const images = body.image_upload_ids ?? [];
  const files = body.file_upload_ids ?? [];
  const signature = JSON.stringify([id, question, sources, images, files]);
  const existing = turnOwner(key);
  if (existing && state.requests.get(key) !== signature) return [409, BODIES[409]];
  if (!existing && c?.messages.some((m) => m.status === 'queued' || m.status === 'running')) {
    return [422, { code: 'invalid_input', message: 'Wait for the current answer before sending another question.' }];
  }
  if (scenario === 'wdrop0') return ['drop'];
  if (!c) {
    c = conversation(0, body.open_with, 'All your projects', [], {
      conversation_id: id, scope: 'department', django_url: '/assistant/' + id, updated_at: NOW,
    });
    state.conversations.push(c);
    state.keys.set(id, c);
    state.log.push({ op: 'create', scope: c.scope, case: c.case_id });
  }
  if (!existing) {
    if (c.messages.length === 0) c.topic = question.replace(/\s+/g, ' ').slice(0, 88);
    c.messages.push({ id: key, question, status: 'queued', answer: null, sources: [], at: NOW,
      started_at: null, finished_at: null, image_upload_ids: images, file_upload_ids: files,
      started_work_id: null, draft_url: null, transfer_url: null, live: true });
    state.requests.set(key, signature);
    state.log.push({ op: 'ask', conversation: id, key, sources, images });
  }
  if (scenario === 'wdrop') return ['drop'];
  const message = publicMessage(c.messages.find((item) => item.id === key));
  return [202, { message_id: key, status: message.status, message,
    ...(opening ? { conversation: { ...row(c), topic: question.replace(/\s+/g, ' ').slice(0, 88) } } : {}) }];
}

/** A queued message runs on the next read of its conversation and answers on the one after. */
function advance(c) {
  const reads = (state.reads.get(c.conversation_id) ?? 0) + 1;
  state.reads.set(c.conversation_id, reads);
  c.messages.forEach((m) => {
    if (m.live && m.status === 'queued') Object.assign(m, { status: 'running', started_at: NOW });
    else if (m.live && m.status === 'running') Object.assign(m, { status: 'answered', answer: 'Here is what the records show for this project.', sources: [{ label: 'Workspace', django_url: `/projects/${c.case_id}/` }], finished_at: NOW });
  });
}

// eslint-disable-next-line @typescript-eslint/no-unused-vars -- `live` marks a message the mock moves along; the contract has no such field
const publicMessage = ({ live, ...m }) => m;
const detail = (c) => ({ ...row(c), messages: c.messages.map(publicMessage), available_sources: c.available_sources.map((s) => ({ ...s, django_url: `/projects/${c.case_id}/` })), question_options: c.question_options });

const FINANCE_ITEMS = (field) => [{ id: 9660, label: `${field} 3` }, { id: 9661, label: `${field} 2` }];
const PLANNING_PAGES = { first: { items: [{ id: 9650, label: 'Planning packet v3' }, { id: 9649, label: 'Planning packet v2' }], next_before: 9649 }, rest: { items: [{ id: 9648, label: 'Planning packet v1' }], next_before: null } };

function draftOf(c, m) {
  const key = m.id;
  if (!state.drafts.has(key)) state.drafts.set(key, { version: null, draft: null, started: m.started_work_id });
  const d = state.drafts.get(key);
  const finance = c.case_id === CASE(10);
  return { d, finance, view: { line: finance ? 'pmo-finance/v1' : 'planning/v1', case_id: c.case_id, case_revision: 7, draft_version: d.version, draft: d.draft, started_work_id: d.started, django_url: m.draft_url ?? `/work/new/?assistant_turn=${m.id}` } };
}

function drafts(method, turnId, part, url, scenario, csrfOk, rawBytes) {
  const c = turnOwner(turnId);
  const m = c?.messages.find((x) => x.id === turnId);
  if (!c || !m || !m.draft_url && m.started_work_id === null) return [404, BODIES[404]];
  const { d, finance, view } = draftOf(c, m);
  if (part === 'draft-options') {
    const field = url.searchParams.get('field');
    const base = { line: view.line, case_revision: 7, fields: [], items: [], next_before: null, source_options_url: null, current_intake_id: null, predecessor_id: null };
    if (finance) return [200, { ...base, source_options_url: `/api/v1/projects/${c.case_id}/intake-sources?line=pmo-finance%2Fv1` }];
    base.fields = [{ key: 'packet', label: 'Planning packet' }];
    if (field === null) return [200, base];
    if (field !== 'packet') return [422, { code: 'invalid_filter', message: 'Choose a listed source for this draft.' }];
    return [200, { ...base, ...(url.searchParams.get('before') ? PLANNING_PAGES.rest : PLANNING_PAGES.first) }];
  }
  if (method === 'get') return [200, view];
  if (!csrfOk) return [403, CSRF_FAILED];
  const body = bodyOf(rawBytes);
  if (!body || body.line !== view.line) return [422, BODIES[422]];
  if (WRITE[scenario]) return [WRITE[scenario], BODIES[WRITE[scenario]]];
  if (scenario === 'wdrop0') return ['drop'];
  if (body.case_revision !== 7 || body.draft_version !== d.version) return [409, BODIES[409]];
  if (typeof body.draft?.reference !== 'string' || body.draft.reference.trim() === '' || (!finance && !Number.isInteger(body.draft.packet))) return [422, BODIES[422]];
  if (part === 'draft') {
    d.version = (d.version ?? 0) + 1;
    d.draft = body.draft;
    state.log.push({ op: 'save', turn: turnId, version: d.version });
    if (scenario === 'wdrop') return ['drop'];
    return [200, draftOf(c, m).view];
  }
  if (d.version === null || d.started !== null) return [409, BODIES[409]];
  d.started = 9601 + state.log.filter((e) => e.op === 'start').length;
  state.log.push({ op: 'start', turn: turnId, version: body.draft_version, work: d.started });
  if (scenario === 'wdrop') return ['drop'];
  return [200, { work_id: d.started, state: 'ready', revision: 1 }];
}

function upload(caseId, scenario, csrfOk, rawBytes) {
  if (!csrfOk) return [403, CSRF_FAILED];
  if (scenario === 'u415') return [415, BODIES[415]];
  if (scenario === 'u422') return [422, { code: 'invalid_input', message: 'That image could not be read.' }];
  if (scenario === 'wdrop0') return ['drop'];
  const name = /filename="([^"]+)"/.exec(Buffer.from(rawBytes ?? []).toString('latin1'))?.[1] ?? 'image.png';
  state.uploads += 1;
  if (scenario === 'wdrop') return ['drop'];
  return [200, { upload_id: 9650 + state.uploads, name, size: rawBytes?.length ?? 0, sha256: SHA, download_url: `/api/v1/cases/${caseId}/files/${9650 + state.uploads}/download` }];
}

/** One assistant request, or undefined when the path is not the mock's (an upload for a case it does not know). */
export function assistantLive({ method, url, scenario, csrfOk, persona, rawBytes }) {
  const status = Number(scenario);
  const files = ASSISTANT_FILES_PATH.exec(url.pathname);
  if (files) return method === 'post' && assistantKnowsCase(files[1]) ? (BODIES[status] ? [status, BODIES[status]] : upload(files[1], scenario, csrfOk, rawBytes)) : undefined;
  if (BODIES[status]) return [status, BODIES[status]];
  const intake = ASSISTANT_INTAKE_PATH.exec(url.pathname);
  if (intake) {
    const field = url.searchParams.get('field');
    return [200, { case_revision: 7, fields: ['handoff', 'coverage', 'preparation', 'invoice'], field, items: field ? FINANCE_ITEMS(field) : [], next_before: null }];
  }
  const found = ASSISTANT_LIVE_PATH.exec(url.pathname);
  if (persona === 'none') return [404, BODIES[404]];
  const [, , id, messages, turnId, part] = found;
  if (turnId && !part) {
    const owner = turnOwner(turnId);
    if (!owner || scenario === 'r404') return [404, BODIES[404]];
    if (scenario === 'r403') return [403, BODIES[403]];
    if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    advance(owner);
    return [200, publicMessage(owner.messages.find((message) => message.id === turnId))];
  }
  if (turnId && part === 'transfer') return method === 'post' ? transferLive({ turnId, scenario, csrfOk, rawBytes }) : [405, { code: 'method_not_allowed', message: 'Read only.' }];
  if (turnId) return drafts(method, turnId, part, url, scenario, csrfOk, rawBytes);
  if (id === undefined) {
    if (method === 'get') return historyPage(url);
    if (!csrfOk) return [403, CSRF_FAILED];
    const body = bodyOf(rawBytes);
    // 4 Dec 2026 (API 1.48.0): case_id is optional; without it the conversation covers all the person's projects.
    if (!body?.agent || !body.idempotency_key || (!body.case_id && body.scope === 'project')) return [422, BODIES[422]];
    if (WRITE[scenario]) return [WRITE[scenario], BODIES[WRITE[scenario]]];
    if (scenario === 'd403' && body.scope === 'department') return [403, BODIES[403]];
    if (scenario === 'wdrop0') return ['drop'];
    let made = state.keys.get(body.idempotency_key);
    if (!made) {
      const n = 20 + state.conversations.length;
      made = { ...conversation(0, body.agent, body.case_id ? 'New conversation' : 'All your projects', [], { scope: body.scope ?? (body.case_id ? 'project' : 'department'), case_id: body.case_id ?? CASE(0) }), conversation_id: `96000000-0000-4000-8000-0000000096${n}`, updated_at: NOW };
      state.conversations.push(made);
      state.keys.set(body.idempotency_key, made);
      state.log.push({ op: 'create', scope: made.scope, case: made.case_id });
    }
    if (scenario === 'wdrop') return ['drop'];
    return [200, row(made)];
  }
  if (messages) {
    if (method !== 'post') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
    if (!csrfOk) return [403, CSRF_FAILED];
    if (messages === '/organize') return organizeHistory(byId(id), bodyOf(rawBytes), scenario);
    return sendMessage(id, bodyOf(rawBytes), scenario);
  }
  const c = byId(id);
  if (scenario === 'r404' || !c) return [404, BODIES[404]];
  if (scenario === 'r403' && method === 'get') return [403, BODIES[403]];
  if (method !== 'get') return [405, { code: 'method_not_allowed', message: 'Read only.' }];
  const before = url.searchParams.get('before');
  const end = before ? c.messages.findIndex((m) => m.id === before) : c.messages.length;
  if (end < 0) return [404, BODIES[404]];
  if (!before) advance(c);
  const start = Math.max(0, end - 30);
  const page = detail(c);
  page.messages = page.messages.slice(start, end);
  page.earlier_before = start ? page.messages[0].id : null;
  if (url.searchParams.get('compact') === '1') page.available_sources = [];
  return [200, page];
}

/** POST /assistant/turns/{turn}/transfer: its target is a fresh conversation row. */
function transferLive({ turnId, scenario, csrfOk, rawBytes }) {
  const c = turnOwner(turnId);
  const body = bodyOf(rawBytes);
  if (!csrfOk) return [403, CSRF_FAILED];
  if (!c || !body?.agent) return [404, BODIES[404]];
  if (WRITE[scenario]) return [WRITE[scenario], BODIES[WRITE[scenario]]];
  const made = { ...conversation(0, body.agent, 'Passed on', []), conversation_id: UUID(30), case_id: c.case_id, updated_at: NOW };
  if (!byId(made.conversation_id)) state.conversations.push(made);
  return [200, row(made)];
}
