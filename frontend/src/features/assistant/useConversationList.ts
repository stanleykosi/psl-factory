'use client';

// Only keep authorised list projections in memory. The server orders pinned rows
// and owns the cursor, which can change after a pin, archive or new question.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';

import { fetchConversation, fetchConversations, organizeConversation } from './api';
import type { ConversationRow, HistoryChange } from './types';

type Ready = {
  status: 'ready'; items: ConversationRow[]; asOf: string;
  nextBefore?: string | null; loadingMore?: boolean; problem?: 'more' | 'refresh';
};
export type ListState =
  | { status: 'loading' }
  | Ready
  | { status: 'signed_out' }
  | { status: 'error'; error: ApiError };

export type HistoryControls = {
  archived: boolean;
  select: (archived: boolean) => void;
  more: () => void;
  pending?: string;
  organize: (row: ConversationRow, change: HistoryChange) => Promise<string | undefined>;
};

const UNSURE = 'I couldn’t confirm the change. Check your history before trying again.';

function reflects(row: ConversationRow, change: HistoryChange) {
  switch (change.action) {
    case 'rename': return (row.custom_title ?? '') === change.name;
    case 'pin': return row.pinned === true;
    case 'unpin': return row.pinned === false;
    case 'archive': return row.archived === true && !row.pinned;
    case 'restore': return row.archived === false;
  }
}

export function useConversationList(viewRevision = 0) {
  const [loaded, setLoaded] = useState<{ revision: number; data: ListState }>({
    revision: viewRevision, data: { status: 'loading' },
  });
  const state: ListState = loaded.revision === viewRevision ? loaded.data : { status: 'loading' };
  const revision = useRef(viewRevision);
  const [archived, setArchived] = useState(false);
  const [pending, setPending] = useState<string>();
  const current = useRef<ListState>({ status: 'loading' });
  const view = useRef({ archived: false, pages: 1 });
  const reading = useRef<AbortController | null>(null);
  const saving = useRef(false);
  const mounted = useRef(true);
  const publish = useCallback((next: ListState) => {
    if (revision.current !== viewRevision) return;
    current.current = next;
    setLoaded({ revision: viewRevision, data: next });
  }, [viewRevision]);

  const load = useCallback(async (more: boolean) => {
    const previous = current.current;
    if (more && (previous.status !== 'ready' || !previous.nextBefore || previous.loadingMore)) return;
    reading.current?.abort();
    const request = new AbortController();
    reading.current = request;
    const target = view.current;
    const append = more && previous.status === 'ready' ? previous : undefined;
    if (append) publish({ ...append, loadingMore: true, problem: undefined });
    try {
      // Recheck every page the person explicitly loaded so a refresh neither
      // drops their search results nor keeps records after access was withdrawn.
      const rows = new Map<string, ConversationRow>(append?.items.map((row) => [row.conversation_id, row] as const));
      let before = append?.nextBefore;
      let asOf = '';
      let pages = 0;
      do {
        const page = await fetchConversations(target.archived, before ?? undefined, request.signal);
        if (request.signal.aborted) return;
        if (!Array.isArray(page?.items) || (page.next_before && page.next_before === before)) throw networkError();
        for (const row of page.items) {
          if (!row?.conversation_id || !!row.archived !== target.archived) throw networkError();
          rows.set(row.conversation_id, row);
        }
        asOf = page.as_of;
        before = page.next_before;
        pages += 1;
      } while (!more && before && pages < target.pages);
      target.pages = more ? target.pages + 1 : pages;
      publish({ status: 'ready', items: [...rows.values()], asOf, nextBefore: before });
    } catch (thrown) {
      if (request.signal.aborted) return;
      const error = thrown instanceof ApiError ? thrown : networkError();
      if (error.kind === 'unauthenticated') publish({ status: 'signed_out' });
      else if (previous.status !== 'ready' || error.kind === 'forbidden') publish({ status: 'error', error });
      else publish({ ...previous, loadingMore: false, problem: more ? 'more' : 'refresh' });
    }
  }, [publish]);

  const refresh = useCallback(() => load(false), [load]);
  useEffect(() => {
    mounted.current = true;
    revision.current = viewRevision;
    current.current = { status: 'loading' };
    void refresh();
    return () => {
      mounted.current = false;
      reading.current?.abort();
    };
  }, [refresh, viewRevision]);

  function select(next: boolean) {
    if (view.current.archived === next) return;
    view.current = { archived: next, pages: 1 };
    setArchived(next);
    publish({ status: 'loading' });
    void refresh();
  }

  async function organize(row: ConversationRow, change: HistoryChange) {
    if (saving.current) return 'Another change is still being saved.';
    const id = row.conversation_id;
    saving.current = true;
    setPending(id);
    try {
      const result = await organizeConversation(id, change);
      if (!mounted.current || revision.current !== viewRevision) return UNSURE;
      if (result.kind === 'refused') throw result.error;
      let updated = result.kind === 'ok' ? result.data : undefined;
      if (updated?.conversation_id !== id || !reflects(updated, change)) {
        // A lost reply is checked once, with no second write. Keep message
        // bodies and attachments out of the history list.
        const detail = await fetchConversation(id);
        if (!mounted.current || revision.current !== viewRevision || detail.conversation_id !== id || !reflects(detail, change)) return UNSURE;
        updated = { ...row, pinned: detail.pinned, archived: detail.archived, can_rename: detail.can_rename,
          custom_title: detail.custom_title, topic: detail.topic, updated_at: detail.updated_at };
      }
      const snapshot = current.current;
      if (snapshot.status === 'ready') {
        const items = snapshot.items.map((item) => item.conversation_id === id ? updated : item)
          .filter((item) => !!item.archived === view.current.archived);
        publish({ ...snapshot, items, loadingMore: false });
      }
      void refresh();
      return undefined;
    } catch (error) {
      if (!mounted.current || revision.current !== viewRevision) return UNSURE;
      if (error instanceof ApiError) {
        if (error.kind === 'unauthenticated') {
          reading.current?.abort();
          publish({ status: 'signed_out' });
        } else if (error.kind === 'forbidden' || error.kind === 'not_found') {
          void refresh();
          return 'This conversation is no longer available to change.';
        }
        if (error.status > 0 && error.status < 500) return error.fields[0]?.message ?? error.message;
      }
      return UNSURE;
    } finally {
      saving.current = false;
      if (mounted.current) setPending(undefined);
    }
  }

  const history: HistoryControls = { archived, select, more: () => void load(true), pending, organize };
  return { state, refresh, retry: refresh, history };
}
