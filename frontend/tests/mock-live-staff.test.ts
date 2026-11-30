import { readFileSync } from 'node:fs';
import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { join } from 'node:path';

import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

// @ts-expect-error plain ESM module without type declarations
import { startMockServer } from '../mock/server.mjs';

type Responses = Record<string, { content: { 'application/json': { schema: object } } }>;
const contract = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as {
  paths: Record<string, Record<string, { responses: Responses }>>;
  components: { schemas: { Error: object } };
};
const ajv = new Ajv2020({ allErrors: true, strict: true });
addFormats(ajv);
const schemaOf = (path: string) => ajv.compile(contract.paths[path].get.responses['200'].content['application/json'].schema);
const validRoster = schemaOf('/api/v1/staff');
const validPerson = schemaOf('/api/v1/staff/{person_id}');
const validError = ajv.compile(contract.components.schemas.Error);

const fixtures = join(__dirname, '../mock/fixtures/staff');
const read = <T>(name: string) => JSON.parse(readFileSync(join(fixtures, name), 'utf8')) as T;
type Row = Record<string, unknown>;
const people = read<Row[]>('people.json');
const invitations = read<Row[]>('invitations.json');
const persons = read<Record<string, Row>>('persons.json');

let server: Server;
let base: string;
beforeAll(async () => {
  server = await startMockServer({ port: 0 });
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(() => new Promise<void>((resolve) => server.close(() => resolve())));

const get = async (path: string, persona = 'admin', scenario?: string) => {
  const response = await fetch(base + path, { headers: { Cookie: `psl_mock_persona=${persona}`, ...(scenario ? { 'X-Mock-Scenario': scenario } : {}) } });
  return { status: response.status, body: (await response.json()) as Row & { people: Row[]; invitations: Row[]; workspaces: Row[] } };
};

const page = (rows: Row[], extra: Row = {}) => ({
  people: rows, invitations: [], people_total: rows.length, invitations_total: 0, next_page: null, next_invitations_page: null, observed_at: '2026-11-23T12:00:00Z', available: true, ...extra,
});

describe('the staff fixtures and served bodies are in the live 1.24.0 shape', () => {
  it('serves the first page with totals larger than the page, and every kind of row', async () => {
    const { status, body } = await get('/api/v1/staff');
    expect(status).toBe(200);
    expect(validRoster(body), JSON.stringify(validRoster.errors)).toBe(true);
    expect(body.people).toHaveLength(25);
    expect(body.people_total).toBe(31);
    expect(body.next_page).toBe(2);
    expect(body.invitations_total).toBe(26);
    expect(body.next_invitations_page).toBe(2);
    expect(new Set(invitations.map((i) => i.status))).toEqual(new Set(['pending', 'expired', 'accepted', 'superseded']));
    expect(people.some((p) => p.active === false && p.deactivated_at === null)).toBe(true);
    expect(people.some((p) => p.active === false && p.deactivated_at !== null)).toBe(true);
    expect(people.some((p) => p.last_signed_in_at === null)).toBe(true);
  });

  it('pages people and invitations independently, and validates each page', async () => {
    const people2 = await get('/api/v1/staff?page=2');
    expect(validRoster(people2.body), JSON.stringify(validRoster.errors)).toBe(true);
    expect(people2.body.people).toHaveLength(6);
    expect(people2.body.next_page).toBeNull();
    const invites2 = await get('/api/v1/staff?invitations_page=2');
    expect(validRoster(invites2.body)).toBe(true);
    expect(invites2.body.invitations).toHaveLength(1);
    expect(invites2.body.next_invitations_page).toBeNull();
  });

  it('follows q and status, and refuses what the contract refuses', async () => {
    const inactive = await get('/api/v1/staff?status=inactive');
    expect(inactive.body.people.every((p) => p.active === false)).toBe(true);
    expect(inactive.body.people_total).toBe(3);
    const found = await get('/api/v1/staff?q=ADA');
    expect(found.body.people.map((p) => p.name)).toContain('Ada Okafor');
    expect((await get('/api/v1/staff?status=bogus')).status).toBe(422);
    expect((await get('/api/v1/staff?page=0')).status).toBe(422);
  });

  it('serves one person, a second page of workspaces, and 404 for an unknown id', async () => {
    const one = await get('/api/v1/staff/11');
    expect(one.status).toBe(200);
    expect(validPerson(one.body), JSON.stringify(validPerson.errors)).toBe(true);
    const many = await get('/api/v1/staff/12');
    expect(many.body.workspaces).toHaveLength(20);
    expect(many.body.next_page).toBe(2);
    const rest = await get('/api/v1/staff/12?page=2');
    expect(validPerson(rest.body)).toBe(true);
    expect(rest.body.workspaces).toHaveLength(1);
    expect((await get('/api/v1/staff/99999')).status).toBe(404);
    for (const id of Object.keys(persons)) {
      const served = await get(`/api/v1/staff/${id}`);
      expect(validPerson(served.body), `${id} ${JSON.stringify(validPerson.errors)}`).toBe(true);
    }
  });

  it('answers the scenarios and refuses the personas with no access, all in the contract error shape', async () => {
    for (const persona of ['pm', 'none']) {
      for (const path of ['/api/v1/staff', '/api/v1/staff/11']) {
        const r = await get(path, persona);
        expect(r.status).toBe(403);
        expect(validError(r.body)).toBe(true);
      }
    }
    for (const code of ['401', '403', '404', '422', '503']) {
      const r = await get('/api/v1/staff', 'admin', code);
      expect(r.status).toBe(Number(code));
      expect(validError(r.body)).toBe(true);
    }
    const empty = await get('/api/v1/staff', 'admin', 'empty');
    expect(validRoster(empty.body)).toBe(true);
    expect(empty.body.people).toEqual([]);
    const unavailable = await get('/api/v1/staff', 'admin', 'unavailable');
    expect(validRoster(unavailable.body)).toBe(true);
    expect(unavailable.body.available).toBe(false);
    expect(unavailable.body.people.length).toBeGreaterThan(0);
    const none = await get('/api/v1/staff', 'admin', 'unavailable-empty');
    expect(validRoster(none.body)).toBe(true);
    expect([none.body.available, none.body.people]).toEqual([false, []]);
    expect((await get('/api/v1/staff')).status).toBe(200);
    expect((await get('/api/v1/staff?status=active', 'admin', 'later403')).status).toBe(403);
  });

  it('answers no write', async () => {
    const response = await fetch(`${base}/api/v1/staff`, { method: 'POST', headers: { Cookie: 'psl_mock_persona=admin' } });
    expect(response.status).toBe(404);
  });

  it('a body missing a required field, or carrying an extra key, fails the contract', () => {
    const row = people[0];
    expect(validRoster(page([row]))).toBe(true);
    for (const key of ['last_signed_in_at', 'deactivated_at']) {
      const rest = { ...row };
      delete rest[key];
      expect(validRoster(page([rest])), key).toBe(false);
    }
    for (const key of ['people_total', 'invitations_total']) {
      const body = page([row]) as Row;
      delete body[key];
      expect(validRoster(body), key).toBe(false);
    }
    const noCreated = { ...invitations[0] };
    delete noCreated.created_at;
    expect(validRoster(page([row], { invitations: [noCreated] }))).toBe(false);
    expect(validRoster(page([{ ...row, extra: 1 }]))).toBe(false);
    expect(validRoster(page([row], { surprise: true }))).toBe(false);
    expect(validPerson({ ...persons['11'], next_page: null, surprise: true })).toBe(false);
  });
});
