// The assistant operations on the live API. Reads throw ApiError (client.ts `call`); writes return an outcome instead, so a
// definitive answer (the server read the request) and an uncertain one (network, 5xx) are never confused: an uncertain
// write is never resent by this code. Every message and conversation write carries the key made when the person pressed.
import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, errorFromResponse, networkError } from '@/api/errors';

import type { AgentName, Conversation, ConversationRow, DraftRead, DraftSubmission, HistoryChange, Message, MessageBody, MessageResult, NewConversationBody } from './types';

// Limits for one HTTP exchange. They never end an agent task or retry a write.
export const READ_TIMEOUT_MS = 15_000;
export const SEND_TIMEOUT_MS = 20_000;

async function bounded<T>(run: (signal: AbortSignal) => Promise<T>, parent?: AbortSignal, timeout = READ_TIMEOUT_MS): Promise<T> {
  if (parent?.aborted) throw networkError();
  const controller = new AbortController();
  const stop = () => controller.abort();
  // Release the caller even if response parsing or the transport ignores abort.
  const stopped = new Promise<never>((_, reject) => {
    controller.signal.addEventListener('abort', () => reject(networkError()), { once: true });
  });
  parent?.addEventListener('abort', stop, { once: true });
  const timer = setTimeout(stop, timeout);
  try {
    return await Promise.race([run(controller.signal), stopped]);
  } finally {
    clearTimeout(timer);
    parent?.removeEventListener('abort', stop);
  }
}

export const fetchConversations = (archived = false, before?: string, parent?: AbortSignal) =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/conversations', {
    cache: 'no-store', signal, params: { query: { archived: archived ? '1' : undefined, before } },
  })), parent);

export const fetchConversation = (id: string, compact = true, parent?: AbortSignal): Promise<Conversation> =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/conversations/{conversation_id}', {
    cache: 'no-store', signal, params: { path: { conversation_id: id }, query: compact ? { compact: '1' } : undefined },
  })), parent);

export const fetchEarlier = (id: string, before: string, parent?: AbortSignal): Promise<Conversation> =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/conversations/{conversation_id}', {
    cache: 'no-store', signal, params: { path: { conversation_id: id }, query: { compact: '1', before } },
  })), parent);

export const fetchTurn = (turnId: string, parent?: AbortSignal): Promise<Message> =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/turns/{turn_id}', {
    cache: 'no-store', signal, params: { path: { turn_id: turnId } },
  })), parent);

export type EvidenceTarget =
  | { case_id: string; report_id: number }
  | { case_id: string; bid_id: number; sharing_id: number };

export function fetchEvidence(path: EvidenceTarget, parent: AbortSignal) {
  return bounded((signal) => {
    const options = { cache: 'no-store', redirect: 'error', signal } as const;
    if ('report_id' in path) {
      return call(liveApi.GET('/api/v1/projects/{case_id}/assistant/business-unit-reports/{report_id}', { ...options, params: { path } }));
    }
    return call(liveApi.GET('/api/v1/projects/{case_id}/assistant/shared-bids/{bid_id}/releases/{sharing_id}', { ...options, params: { path } }));
  }, parent);
}

export const fetchDraft = (turnId: string) =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/turns/{turn_id}/draft', { signal, params: { path: { turn_id: turnId } } })));

export const fetchDraftOptions = (turnId: string, field?: string, before?: number) =>
  bounded((signal) => call(liveApi.GET('/api/v1/assistant/turns/{turn_id}/draft-options', { signal, params: { path: { turn_id: turnId }, query: { field, before } } })));

export const fetchIntakeSources = (caseId: string, line: 'pmo-finance/v1', field: string, before?: number) =>
  bounded((signal) => call(liveApi.GET('/api/v1/projects/{case_id}/intake-sources', { signal, params: { path: { case_id: caseId }, query: { line, field, before } } })));

export type WriteOutcome<T> =
  | { kind: 'ok'; data: T }
  /** The server answered no (401, 403, 404, 409, 422, 429): nothing was written. */
  | { kind: 'refused'; error: ApiError }
  /** Network failure or 5xx: it may or may not have been written. */
  | { kind: 'unsure' };

async function write<T>(send: (signal: AbortSignal) => Promise<{ response: Response; data?: unknown; error?: unknown }>, timeout = SEND_TIMEOUT_MS): Promise<WriteOutcome<T>> {
  try {
    const { response, data, error } = await bounded(send, undefined, timeout);
    if (response.ok) return { kind: 'ok', data: data as T };
    if (response.status >= 500) return { kind: 'unsure' };
    return { kind: 'refused', error: errorFromResponse(response.status, error) };
  } catch (thrown) {
    // Thrown before sending (no CSRF token) is a definitive "nothing sent"; anything else may have reached the server.
    if (thrown instanceof ApiError && thrown.kind === 'unauthenticated') return { kind: 'refused', error: thrown };
    return { kind: 'unsure' };
  }
}

export const createConversation = (body: NewConversationBody) =>
  write<ConversationRow>((signal) => liveApi.POST('/api/v1/assistant/conversations', { signal, params: { header: csrfHeader.header }, body }));

export const organizeConversation = (id: string, body: HistoryChange) =>
  write<ConversationRow>((signal) => liveApi.POST('/api/v1/assistant/conversations/{conversation_id}/organize', {
    signal, params: { path: { conversation_id: id }, header: csrfHeader.header }, body,
  }));

export const postMessage = (id: string, body: MessageBody) =>
  write<MessageResult>((signal) =>
    liveApi.POST('/api/v1/assistant/conversations/{conversation_id}/messages', { signal, params: { path: { conversation_id: id }, header: csrfHeader.header }, body }),
  );

export const transferTurn = (turnId: string, agent: AgentName) =>
  write<ConversationRow>((signal) => liveApi.POST('/api/v1/assistant/turns/{turn_id}/transfer', { signal, params: { path: { turn_id: turnId }, header: csrfHeader.header }, body: { agent } }));

export const saveDraft = (turnId: string, body: DraftSubmission) =>
  write<DraftRead>((signal) => liveApi.POST('/api/v1/assistant/turns/{turn_id}/draft', { signal, params: { path: { turn_id: turnId }, header: csrfHeader.header }, body }));

export const startDraft = (turnId: string, body: DraftSubmission) =>
  write<{ work_id: number }>((signal) => liveApi.POST('/api/v1/assistant/turns/{turn_id}/start', { signal, params: { path: { turn_id: turnId }, header: csrfHeader.header }, body }));

/** One private attachment to a designated case, multipart. Like every write it is never resent. */
export const uploadAttachment = (caseId: string, file: File) =>
  write<{ upload_id: number }>((signal) => {
    const form = new FormData();
    form.append('file', file);
    // The body is multipart; the browser sets its Content-Type with the boundary.
    return liveApi.POST('/api/v1/cases/{case_id}/files', { signal, params: { path: { case_id: caseId }, header: csrfHeader.header }, body: { file: '' }, bodySerializer: () => form });
  }, 60_000);
