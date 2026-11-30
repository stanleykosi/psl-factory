import { readFileSync } from 'node:fs';
import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { join } from 'node:path';

import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

// @ts-expect-error plain ESM module without type declarations
import { startMockServer } from '../mock/server.mjs';

type Responses = Record<string, { content?: { 'application/json': { schema: object } } }>;
const contract = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as {
  paths: Record<string, Record<string, { responses: Responses }>>;
  components: { schemas: { Error: object } };
};
const ajv = new Ajv2020({ allErrors: true, strict: true });
addFormats(ajv);
const REQUEST = '/api/v1/accounts/recovery/request';
const LINK = '/api/v1/accounts/recovery/link';
const PASSWORD = '/api/v1/accounts/recovery/password';
const schemaOf = (path: string, method: string, status: string) => ajv.compile(contract.paths[path][method].responses[status].content!['application/json'].schema);
const validError = ajv.compile(contract.components.schemas.Error);

let server: Server;
let base: string;
beforeAll(async () => {
  server = await startMockServer({ port: 0 });
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(() => new Promise<void>((resolve) => server.close(() => resolve())));

// The mock starts signed in; a recovering person is signed out, so every call carries the signed-out cookie and the cookie jar below.
const jar = new Map<string, string>([['psl_mock_session', 'out']]);
const cookieHeader = () => [...jar].map(([k, v]) => `${k}=${v}`).join('; ');
const csrf = async () => ((await (await fetch(`${base}/api/v1/session`, { headers: { cookie: cookieHeader() } })).json()) as { csrf_token: string }).csrf_token;
async function call(method: string, path: string, body?: unknown, token?: string, scenario?: string) {
  const response = await fetch(base + path, {
    method,
    headers: { cookie: cookieHeader(), 'Content-Type': 'application/json', ...(token ? { 'X-CSRFToken': token } : {}), ...(scenario ? { 'X-Mock-Scenario': scenario } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const set = response.headers.get('set-cookie');
  if (set) jar.set(set.split('=')[0], set.split('=')[1].split(';')[0]);
  return { status: response.status, body: (await response.json()) as Record<string, unknown> };
}

describe('F-59: the mock speaks the live recovery shapes', () => {
  it('the request answers 202 {requested:true} for any address, and 422 for a malformed one', async () => {
    const token = await csrf();
    const known = await call('POST', REQUEST, { email: 'ada.okafor@psl.example' }, token);
    const unknown = await call('POST', REQUEST, { email: 'unknown@psl.example' }, token);
    expect(known).toEqual(unknown);
    expect(known.status).toBe(202);
    expect(schemaOf(REQUEST, 'post', '202')(known.body)).toBe(true);
    const bad = await call('POST', REQUEST, { email: 'nope' }, token);
    expect(bad.status).toBe(422);
    expect(validError(bad.body)).toBe(true);
    expect(bad.body.code).toBe('invalid_input');
  });

  it('the link, the status read and the password change follow the binding', async () => {
    const token = await csrf();
    const validReady = schemaOf(LINK, 'post', '200');
    expect((await call('GET', PASSWORD)).body).toEqual({ ready: false });
    const unusable = await call('POST', LINK, { token: 'mock-recovery-expired' }, token);
    expect(unusable.body).toEqual({ ready: false });
    expect(validReady(unusable.body)).toBe(true);
    const none = await call('POST', PASSWORD, { new_password1: 'a-long-enough-password', new_password2: 'a-long-enough-password' }, token);
    expect(none.status).toBe(422);
    expect(none.body.code).toBe('recovery_unavailable');
    expect(validError(none.body)).toBe(true);
    expect((await call('POST', LINK, { token: 'mock-recovery-good' }, token)).body).toEqual({ ready: true });
    expect((await call('GET', PASSWORD)).body).toEqual({ ready: true });
    const mismatch = await call('POST', PASSWORD, { new_password1: 'a-long-enough-password', new_password2: 'another-long-password' }, token);
    expect(mismatch.status).toBe(422);
    expect(validError(mismatch.body)).toBe(true);
    expect(mismatch.body.fields).toEqual([{ name: 'new_password2', message: 'The two password fields didn’t match.' }]);
    expect(((await call('POST', PASSWORD, { new_password1: 'short', new_password2: 'short' }, token)).body.fields as { name: string }[])[0].name).toBe('new_password1');
    expect((await call('GET', PASSWORD)).body).toEqual({ ready: true });
    const done = await call('POST', PASSWORD, { new_password1: 'a-long-enough-password', new_password2: 'a-long-enough-password' }, token);
    expect(done).toEqual({ status: 200, body: { complete: true } });
    expect(schemaOf(PASSWORD, 'post', '200')(done.body)).toBe(true);
    expect((await call('GET', PASSWORD)).body).toEqual({ ready: false });
    expect((await call('POST', PASSWORD, { new_password1: 'a-long-enough-password', new_password2: 'a-long-enough-password' }, token)).body.code).toBe('recovery_unavailable');
  });

  it('a missing or stale token on a write is 403 csrf_failed', async () => {
    for (const [path, body] of [[REQUEST, { email: 'a@b.example' }], [LINK, { token: 'x' }], [PASSWORD, { new_password1: 'a', new_password2: 'a' }]] as const) {
      for (const token of [undefined, 'stale']) {
        const reply = await call('POST', path, body, token);
        expect(reply.status).toBe(403);
        expect(reply.body.code).toBe('csrf_failed');
        expect(validError(reply.body)).toBe(true);
      }
    }
  });

  it('the scenario cookies 429, 503 and 500 apply to all four routes', async () => {
    const token = await csrf();
    for (const scenario of ['429', '503', '500']) {
      for (const [method, path] of [['POST', REQUEST], ['POST', LINK], ['POST', PASSWORD], ['GET', PASSWORD]]) {
        const reply = await call(method, path, method === 'POST' ? {} : undefined, token, scenario);
        expect(reply.status).toBe(Number(scenario));
      }
    }
  });
});
