'use client';

// The compact read opens the conversation. Each subsequent read normally checks just
// one message. No polling request can create, repeat or approve business work.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { fetchConversation, fetchTurn } from './api';
import { isWorking } from './model';
import type { Conversation, Message } from './types';

export const FAST_MS = 400;
export const SLOW_MS = 3000;
export const GIVE_UP_MS = 5 * 60 * 1000;

export type ConversationState =
  | { status: 'loading' }
  | { status: 'ready'; data: Conversation; refreshFailed: boolean }
  | { status: 'missing' }
  | { status: 'restricted' }
  | { status: 'signed_out' }
  | { status: 'error'; error: ApiError };

function withMessage(current: Conversation, message: Message): Conversation {
  const exists = current.messages.some((m) => m.id === message.id);
  const messages = exists ? current.messages.map((m) => m.id === message.id ? message : m) : [...current.messages, message].slice(-30);
  // A single-turn receipt can displace the oldest live message. Previous pages
  // are exclusive of their cursor, so start from the first message still here.
  const shifted = !exists && current.messages.length >= 30 && 'earlier_before' in current;
  return { ...current, messages, last_status: messages.at(-1)?.status ?? null,
    ...(shifted ? { earlier_before: messages[0].id } : {}) };
}

function activeMessage(messages: Message[]) {
  const pending = messages.find((m) => isWorking([m]));
  if (pending) return pending;
  const latest = messages.at(-1);
  return latest?.status === 'answered' && latest.result?.refresh ? latest : undefined;
}

export function useConversation(id: string, onSettled?: () => void, first?: Conversation, viewRevision = 0) {
  // Only the navigation that created this conversation may use the server's POST
  // response. Later opens and reloads always recheck the conversation on the server.
  const initial = first?.conversation_id === id ? first : null;
  const firstOpen = useRef(initial?.conversation_id);
  const [state, setState] = useState<ConversationState>(() => initial ? { status: 'ready', data: initial, refreshFailed: false } : { status: 'loading' });
  const [paused, setPaused] = useState<string>();
  const data = useRef<Conversation | null>(initial);
  const reading = useRef<{ controller: AbortController; full: boolean } | null>(null);
  const lastReadFailed = useRef(false);
  const cancelRead = useCallback(() => {
    reading.current?.controller.abort();
    reading.current = null;
  }, []);
  const settled = useRef(onSettled);
  useEffect(() => {
    settled.current = onSettled;
  });

  const publish = useCallback((next: Conversation) => {
    const wasWorking = data.current && isWorking(data.current.messages);
    data.current = next;
    lastReadFailed.current = false;
    setState({ status: 'ready', data: next, refreshFailed: false });
    if (wasWorking && !isWorking(next.messages)) settled.current?.();
  }, []);

  const read = useCallback(async (turnId?: string, includeSources = false): Promise<Conversation | undefined> => {
    // A lightweight poll must never invalidate a full read of the source picker.
    if (turnId && reading.current?.full) return;
    cancelRead();
    const controller = new AbortController();
    reading.current = { controller, full: !turnId };
    try {
      const current = data.current;
      let next: Conversation;
      if (turnId && current) {
        const message = await fetchTurn(turnId, controller.signal);
        if (message.id !== turnId) throw networkError();
        next = withMessage(current, message);
      } else {
        next = await fetchConversation(id, !includeSources, controller.signal);
        if (next.conversation_id !== id || !Array.isArray(next.messages)) throw networkError();
      }
      if (controller.signal.aborted) return;
      publish(next);
      return next;
    } catch (thrown) {
      if (controller.signal.aborted) return;
      lastReadFailed.current = true;
      const error = thrown instanceof ApiError ? thrown : networkError();
      if (error.kind === 'unauthenticated' || error.kind === 'not_found' || error.kind === 'forbidden') {
        data.current = null;
        setState({ status: error.kind === 'unauthenticated' ? 'signed_out' : error.kind === 'not_found' ? 'missing' : 'restricted' });
      } else if (data.current) setState({ status: 'ready', data: data.current, refreshFailed: true });
      else setState({ status: 'error', error });
      return undefined;
    } finally {
      if (reading.current?.controller === controller) reading.current = null;
    }
  }, [id, publish, cancelRead]);

  // Invalidate older reads before inserting the server's actual response, so a
  // poll already in flight cannot replace a new answer with yesterday's thread.
  const append = useCallback((message: Message) => {
    if (!data.current || data.current.conversation_id !== id) return;
    cancelRead();
    setPaused(undefined);
    publish(withMessage({ ...data.current, available_sources: [] }, message));
  }, [id, publish, cancelRead]);

  useEffect(() => {
    if (firstOpen.current !== id) void read();
    firstOpen.current = undefined;
    return cancelRead;
  }, [id, read, cancelRead, viewRevision]);

  const current = state.status === 'ready' ? activeMessage(state.data.messages) : undefined;
  const idToPoll = current?.id;
  const monitoring = current?.status === 'answered';
  const gaveUp = !!idToPoll && paused === idToPoll;

  useEffect(() => {
    if (!idToPoll || gaveUp) return;
    let stopped = false;
    let checking = false;
    let timer: ReturnType<typeof setTimeout>;
    const since = Date.now();
    function schedule(readMs = 0) {
      if (stopped || document.visibilityState === 'hidden') return;
      const elapsed = Date.now() - since;
      if (elapsed >= GIVE_UP_MS) {
        setPaused(idToPoll);
        return;
      }
      // Count network time toward the cadence. Never overlap requests or
      // accelerate background work and error recovery on a slow connection.
      const backoff = lastReadFailed.current || monitoring || elapsed >= 15000;
      const interval = elapsed < 3000 ? FAST_MS : elapsed < 8000 ? 650 : 1000;
      timer = setTimeout(check, backoff ? SLOW_MS : Math.max(100, interval - readMs));
    }
    async function check() {
      if (stopped || checking || document.visibilityState === 'hidden') return;
      checking = true;
      const started = Date.now();
      const latest = await read(idToPoll);
      checking = false;
      // Access errors clear the ref synchronously. Stop before the next render,
      // even when React has not yet cleaned up this effect.
      if (!data.current || (latest && activeMessage(latest.messages)?.id !== idToPoll)) return;
      schedule(Date.now() - started);
    }
    function visible() {
      clearTimeout(timer);
      if (document.visibilityState === 'visible') void check();
    }
    schedule();
    document.addEventListener('visibilitychange', visible);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', visible);
    };
  }, [idToPoll, monitoring, gaveUp, read]);

  const reload = useCallback(() => {
    setPaused(undefined);
    return read();
  }, [read]);
  const loadSources = useCallback(() => read(undefined, true), [read]);
  const retry = useCallback(() => {
    setState({ status: 'loading' });
    void reload();
  }, [reload]);

  return { state, reload, loadSources, append, retry, gaveUp };
}
