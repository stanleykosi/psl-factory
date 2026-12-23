// Typed clients for the PSL Factory data API: `api` for the v7 contract (architecture/packages/v7/openapi.json),
// `liveApi` for the live contract (contracts/psl-factory.openapi.json). Both share one CSRF token.
// Same origin, session cookie included, X-CSRFToken on every write. Feature code calls
// `call(api.GET(...))` and gets data or an ApiError; it never reads a raw Response.
import createClient, { type Middleware } from 'openapi-fetch';

import { ApiError, errorFromResponse, networkError } from './errors';
import { expectResponse, nonempty, record } from './validate';
import type { Me } from './types';
import type { paths as livePaths } from './live-schema';
import type { paths } from './schema';

const WRITE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

let csrfToken: string | null = null;

type Viewer = { key: string; verified: boolean; denied: (error: ApiError) => void };
let viewer: Viewer | null = null;
let epoch = 0;

export function viewerKey(me: Me) {
  expectResponse(record(me) && nonempty(me.csrf_token) && typeof me.name === 'string' &&
    Array.isArray(me.destinations) && me.destinations.every(d => record(d) && nonempty(d.key)) &&
    Array.isArray(me.startable_lines) && Array.isArray(me.assistant_agents) &&
    (me.positions === undefined || (Array.isArray(me.positions) && me.positions.every(p => record(p) && typeof p.name === 'string'))) &&
    (me.viewer_scope === undefined || nonempty(me.viewer_scope)) &&
    (me.authorization_revision === undefined || nonempty(me.authorization_revision)));
  return JSON.stringify([me.viewer_scope, me.authorization_revision,
    me.positions?.map(p => [p.role, p.mode, p.team, p.workspace]), me.destinations.map(d => d.key), me.startable_lines, me.assistant_agents]);
}

export function bindViewer(me: Me, denied: Viewer['denied']) {
  const key = viewerKey(me);
  if (viewer?.key !== key) epoch++;
  viewer = { key, verified: !!me.viewer_scope && !!me.authorization_revision, denied };
  csrfToken = me.csrf_token;
}

export function unbindViewer() {
  epoch++;
  viewer = null;
  csrfToken = null;
}

/** Keeps the token from GET /api/v1/me in memory only. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

const csrfMiddleware: Middleware = {
  onRequest({ request }) {
    if (!WRITE_METHODS.has(request.method)) return undefined;
    if (!csrfToken || refreshing?.ticket === epoch) {
      throw new ApiError(0, 'unauthenticated', 'csrf_unavailable', 'Your session is not ready yet. Reload and try again.');
    }
    request.headers.set('X-CSRFToken', csrfToken);
    return request;
  },
};

const clientOptions = {
  baseUrl: '',
  credentials: 'include',
  // The server marks every answer no-store. Without this a browser still replays a permanent redirect it saved while the
  // API was misconfigured, and the account never loads again on that browser.
  cache: 'no-store',
  // Looked up per call so the current global fetch is used.
  fetch: (request: Request) => globalThis.fetch(request),
} as const;

export const api = createClient<paths>(clientOptions);
api.use(csrfMiddleware);

export const liveApi = createClient<livePaths>(clientOptions);
liveApi.use(csrfMiddleware);

/** The live contract names X-CSRFToken as a parameter of its writes; the middleware above sets the real value, so this only satisfies the types. */
export const csrfHeader = { header: { 'X-CSRFToken': '' } } as const;

/** GET /api/v1/session: stores the token it returns and gives back the body. Used before sign-in and after a stale token. */
let refreshing: { ticket: number; promise: ReturnType<typeof readSession> } | undefined;

export function refreshSession() {
  if (refreshing?.ticket === epoch) return refreshing.promise;
  const ticket = epoch;
  const promise = readSession().finally(() => {
    if (refreshing?.ticket === ticket) refreshing = undefined;
  });
  refreshing = { ticket, promise };
  return promise;
}

async function readSession() {
  const owner = viewer;
  const ticket = epoch;
  csrfToken = null;
  try {
    const session = await call(liveApi.GET('/api/v1/session', { cache: 'no-store' }), false);
    expectResponse(nonempty(session.csrf_token) && typeof session.signed_in === 'boolean');
    if (ticket !== epoch) throw changedSession();
    if (owner) {
      if (!session.signed_in || !owner.verified) throw changedSession();
      const me = await call(liveApi.GET('/api/v1/me', { cache: 'no-store' }), false);
      if (ticket !== epoch || viewerKey(me) !== owner.key) throw changedSession();
      csrfToken = me.csrf_token;
    } else {
      csrfToken = session.csrf_token;
    }
    return session;
  } catch (error) {
    if (owner && ticket === epoch) {
      const lost = changedSession();
      unbindViewer();
      owner.denied(lost);
      throw lost;
    }
    throw error;
  }
}

function changedSession() {
  return new ApiError(401, 'unauthenticated', 'session_changed', 'We could not verify the original session. Reopen the page before continuing.');
}

// Capture at dispatch. A refusal from an obsolete frame cannot refresh the new viewer.
export const sessionEpoch = () => epoch;
export async function recoverCsrf(ticket: number) {
  if (ticket !== epoch) throw changedSession();
  try { await refreshSession(); }
  catch (error) {
    if (error instanceof ApiError && error.code === 'session_changed') throw error;
    // Public session bootstrap retains the original refusal.
  }
}

type ApiResult<T> = { data: T; error?: never; response: Response } | { data?: never; error: unknown; response: Response };

export async function call<T>(operation: Promise<ApiResult<T>>, refreshOnCsrf = true): Promise<Exclude<T, undefined>> {
  const ticket = epoch;
  let result: ApiResult<T>;
  try {
    result = await operation;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw networkError();
  }
  if (result.response.ok) {
    const data = result.data;
    expectResponse(data !== undefined && data !== null);
    return data as Exclude<T, undefined>;
  }
  const error = errorFromResponse(result.response.status, result.error);
  // A stale token: fetch a fresh one for the next press. The request itself is never repeated, and the session read does not refresh itself.
  if (error.kind === 'csrf' && refreshOnCsrf) await recoverCsrf(ticket);
  throw error;
}
