// F-76: staff accounts, read-only, in the live shapes of contract 1.24.0: GET /api/v1/staff and GET /api/v1/staff/{person_id}. Sample data
// in fixtures/staff/ (31 people, 26 invitations, person 12 with 21 workspaces so every list has a second page). No write routes.
// pm and none are refused with 403 (the mock decides, the app does not). Pages are 25 people, 25 invitations and 20 workspaces; `page`
// and `invitations_page` move independently. people_total follows q and status; invitations_total follows q.
// Scenarios (cookie psl_mock_scenario or header x-mock-scenario): a status number answers both reads with it; empty (no people, no
// invitations); unavailable (available false, rows kept); unavailable-empty (available false, no rows); later403 (the first read is
// served, any read with a search, a status or a page is refused with 403).
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const STAFF_PATH = /^\/api\/v1\/staff(?:\/\d+)?$/;

const here = dirname(fileURLToPath(import.meta.url));
const read = (name) => JSON.parse(readFileSync(join(here, 'fixtures', 'staff', name), 'utf8'));
const PEOPLE = read('people.json');
const INVITATIONS = read('invitations.json');
const PERSONS = read('persons.json');
const NOW = '2026-11-23T12:00:00Z';
const DENIED = new Set(['pm', 'none']);
const BODIES = {
  401: { code: 'not_signed_in', message: 'Sign in to continue.' },
  403: { code: 'forbidden', message: 'Your role does not allow this.' },
  404: { code: 'not_found', message: 'This record is unavailable.' },
  422: { code: 'invalid_input', message: 'Check the request.' },
  503: { code: 'unavailable', message: 'A dependency is unavailable.' },
};

const send = (status, body) => [status, body];
const pageOf = (items, raw, size) => {
  const page = raw === null ? 1 : Number(raw);
  if (!Number.isInteger(page) || page < 1 || page > 10000) return null;
  const start = (page - 1) * size;
  return { rows: items.slice(start, start + size), next: start + size < items.length ? page + 1 : null };
};

export function staffLive({ method, url, scenario, persona }) {
  if (method !== 'get') return send(404, BODIES[404]);
  const status = Number(scenario);
  if (BODIES[status]) return send(status, BODIES[status]);
  if (DENIED.has(persona)) return send(403, BODIES[403]);
  const params = url.searchParams;
  const asked = ['q', 'status', 'page', 'invitations_page'].some((name) => params.has(name));
  if (scenario === 'later403' && asked) return send(403, BODIES[403]);

  const personId = /^\/api\/v1\/staff\/(\d+)$/.exec(url.pathname)?.[1];
  if (personId) {
    const found = PERSONS[personId];
    if (!found) return send(404, BODIES[404]);
    const page = pageOf(found.workspaces, params.get('page'), 20);
    if (!page) return send(422, BODIES[422]);
    return send(200, { person: found.person, workspaces: page.rows, next_page: page.next });
  }

  const wanted = params.get('status') ?? 'all';
  if (!['all', 'active', 'inactive'].includes(wanted) || (params.get('q') ?? '').length > 120) return send(422, BODIES[422]);
  const needle = (params.get('q') ?? '').trim().toLowerCase();
  const hit = (row) => !needle || [row.name, row.email, row.username].some((text) => text.toLowerCase().includes(needle));
  const emptyScenario = scenario === 'empty' || scenario === 'unavailable-empty';
  const people = emptyScenario ? [] : PEOPLE.filter((row) => hit(row) && (wanted === 'all' || (wanted === 'active') === row.active));
  const invitations = emptyScenario ? [] : INVITATIONS.filter(hit);
  const first = pageOf(people, params.get('page'), 25);
  const second = pageOf(invitations, params.get('invitations_page'), 25);
  if (!first || !second) return send(422, BODIES[422]);
  return send(200, {
    people: first.rows,
    invitations: second.rows,
    people_total: people.length,
    invitations_total: invitations.length,
    next_page: first.next,
    next_invitations_page: second.next,
    observed_at: NOW,
    available: !(scenario === 'unavailable' || scenario === 'unavailable-empty'),
  });
}
