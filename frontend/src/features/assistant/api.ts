// The assistant operations on the live API. Reads throw ApiError (client.ts `call`); writes return an outcome instead, so a
// definitive answer (the server read the request) and an uncertain one (network, 5xx) are never confused: an uncertain
// write is never resent by this code. Every message and conversation write carries the key made when the person pressed.
import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, errorFromResponse } from '@/api/errors';

import type { AgentName, Conversation, ConversationRow, DraftRead, DraftSubmission, HistoryChange, Message, MessageBody, MessageResult, NewConversationBody } from './types';

export const fetchConversations = (archived = false, before?: string, signal?: AbortSignal) =>
  call(liveApi.GET('/api/v1/assistant/conversations', {
    cache: 'no-store', signal, params: { query: { archived: archived ? '1' : undefined, before } },
  }));

export const fetchConversation = (id: string, compact = true, signal?: AbortSignal): Promise<Conversation> =>
  call(liveApi.GET('/api/v1/assistant/conversations/{conversation_id}', { signal, params: { path: { conversation_id: id }, query: compact ? { compact: '1' } : undefined } }));

export const fetchEarlier = (id: string, before: string, signal?: AbortSignal): Promise<Conversation> =>
  call(liveApi.GET('/api/v1/assistant/conversations/{conversation_id}', {
    cache: 'no-store', signal, params: { path: { conversation_id: id }, query: { compact: '1', before } },
  }));

export const fetchTurn = (turnId: string, signal?: AbortSignal): Promise<Message> =>
  call(liveApi.GET('/api/v1/assistant/turns/{turn_id}', { signal, params: { path: { turn_id: turnId } } }));

export type EvidenceTarget =
  | { case_id: string; report_id: number }
  | { case_id: string; bid_id: number; sharing_id: number };

export function fetchEvidence(path: EvidenceTarget, signal: AbortSignal) {
  const options = { cache: 'no-store', redirect: 'error', signal } as const;
  if ('report_id' in path) {
    return call(liveApi.GET('/api/v1/projects/{case_id}/assistant/business-unit-reports/{report_id}', { ...options, params: { path } }));
  }
  return call(liveApi.GET('/api/v1/projects/{case_id}/assistant/shared-bids/{bid_id}/releases/{sharing_id}', { ...options, params: { path } }));
}

export const fetchDraft = (turnId: string) => call(liveApi.GET('/api/v1/assistant/turns/{turn_id}/draft', { params: { path: { turn_id: turnId } } }));

export const fetchDraftOptions = (turnId: string, field?: string, before?: number) =>
  call(liveApi.GET('/api/v1/assistant/turns/{turn_id}/draft-options', { params: { path: { turn_id: turnId }, query: { field, before } } }));

export const fetchIntakeSources = (caseId: string, line: 'pmo-finance/v1', field: string, before?: number) =>
  call(liveApi.GET('/api/v1/projects/{case_id}/intake-sources', { params: { path: { case_id: caseId }, query: { line, field, before } } }));

export type WriteOutcome<T> =
  | { kind: 'ok'; data: T }
  /** The server answered no (401, 403, 404, 409, 422, 429): nothing was written. */
  | { kind: 'refused'; error: ApiError }
  /** Network failure or 5xx: it may or may not have been written. */
  | { kind: 'unsure' };

async function write<T>(send: () => Promise<{ response: Response; data?: unknown; error?: unknown }>): Promise<WriteOutcome<T>> {
  try {
    const { response, data, error } = await send();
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
  write<ConversationRow>(() => liveApi.POST('/api/v1/assistant/conversations', { params: { header: csrfHeader.header }, body }));

export const organizeConversation = (id: string, body: HistoryChange) =>
  write<ConversationRow>(() => liveApi.POST('/api/v1/assistant/conversations/{conversation_id}/organize', {
    params: { path: { conversation_id: id }, header: csrfHeader.header }, body,
  }));

export const postMessage = (id: string, body: MessageBody) =>
  write<MessageResult>(() =>
    liveApi.POST('/api/v1/assistant/conversations/{conversation_id}/messages', { params: { path: { conversation_id: id }, header: csrfHeader.header }, body }),
  );

export const transferTurn = (turnId: string, agent: AgentName) =>
  write<ConversationRow>(() => liveApi.POST('/api/v1/assistant/turns/{turn_id}/transfer', { params: { path: { turn_id: turnId }, header: csrfHeader.header }, body: { agent } }));

export const saveDraft = (turnId: string, body: DraftSubmission) =>
  write<DraftRead>(() => liveApi.POST('/api/v1/assistant/turns/{turn_id}/draft', { params: { path: { turn_id: turnId }, header: csrfHeader.header }, body }));

export const startDraft = (turnId: string, body: DraftSubmission) =>
  write<{ work_id: number }>(() => liveApi.POST('/api/v1/assistant/turns/{turn_id}/start', { params: { path: { turn_id: turnId }, header: csrfHeader.header }, body }));

/** One private attachment to a designated case, multipart. Like every write it is never resent. */
export const uploadAttachment = (caseId: string, file: File) =>
  write<{ upload_id: number }>(() => {
    const form = new FormData();
    form.append('file', file);
    // The body is multipart; the browser sets its Content-Type with the boundary.
    return liveApi.POST('/api/v1/cases/{case_id}/files', { params: { path: { case_id: caseId }, header: csrfHeader.header }, body: { file: '' }, bodySerializer: () => form });
  });
