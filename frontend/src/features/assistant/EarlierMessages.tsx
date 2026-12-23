'use client';

import { memo, useLayoutEffect, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, ChatMessage, SourceTag } from '@/components';
import { UUID } from '@/shell/staffHref';

import { AnswerBody } from './AnswerBody';
import { ResultSummary } from './AnswerTools';
import { fetchEarlier } from './api';
import styles from './EarlierMessages.module.css';
import { watWords } from './labels';
import { messageState, questionsOnly } from './model';
import type { Conversation, Message } from './types';

// Historical replies use the same safe text, source labels and figures. Never
// mount drafts, suggestions, handoffs, downloads, action links or live monitors.
const PastTurn = memo(function PastTurn({ message, agent }: { message: Message; agent: Conversation['agent'] }) {
  const state = messageState(message);
  const answered = state.kind === 'answered' || state.kind === 'drafted';
  const result = message.result;
  return (
    <div className={styles.turn} data-earlier-turn="">
      <ChatMessage from="person" note={watWords(message.at)}>{message.question}</ChatMessage>
      <ChatMessage
        from="agent" agent={agent}
        cannot={state.kind === 'cant' || state.kind === 'reconciliation_required' ? state.text : undefined}
        sources={answered && message.sources.length ? message.sources.map((source, i) =>
          <SourceTag key={i} label={source.label} />) : undefined}
      >
        {state.kind === 'working' && <p>This reply was still in progress.</p>}
        {answered && (
          <>
            {result && <ResultSummary monitoring={false} message={{ ...message, result: { ...result, links: [], suggestions: [] } }} />}
            <AnswerBody text={state.answer} title={result?.title} />
          </>
        )}
      </ChatMessage>
    </div>
  );
});

type History = {
  head: Message;
  rows: Message[];
  before: string | null;
  status: 'loading' | 'ready' | 'retry' | 'changed';
};

function sameThread(chat: Conversation, page: Conversation, rows: Message[]) {
  if (chat.conversation_id !== page.conversation_id || chat.case_id !== page.case_id || chat.agent !== page.agent ||
      chat.scope !== page.scope || questionsOnly(chat) !== questionsOnly(page) ||
      !Array.isArray(page.messages) || page.messages.length > 30) return false;
  if (page.earlier_before != null && page.earlier_before !== page.messages[0]?.id) return false;
  const seen = new Set([...rows, ...chat.messages].map(({ id }) => id));
  for (const message of page.messages) {
    if (!UUID.test(message.id) || seen.has(message.id)) return false;
    seen.add(message.id);
  }
  return true;
}

export function EarlierMessages({ conversation, before, onReload }: {
  conversation: Conversation;
  before: string;
  onReload: () => Promise<unknown>;
}) {
  // A full server read replaces the first object, even if its ID is unchanged.
  // Drop older pages then, but keep them through single-turn polling updates.
  const head = conversation.messages[0];
  const [saved, setSaved] = useState<History>();
  const current = saved?.head === head ? saved : undefined;
  const cursor = current ? current.before : before;
  const rows = current?.rows ?? [];
  const reading = useRef<AbortController | null>(null);
  const history = useRef<HTMLElement>(null);
  const anchor = useRef<{ node: Element; top: number } | null>(null);

  useLayoutEffect(() => () => {
    reading.current?.abort();
    reading.current = null;
    anchor.current = null;
  }, [head]);

  // Keep the first previously visible turn in place when new rows are prepended.
  // On phones the document scrolls. On desktop the conversation has its own pane.
  useLayoutEffect(() => {
    const previous = anchor.current;
    anchor.current = null;
    if (!previous?.node.isConnected) return;
    const delta = previous.node.getBoundingClientRect().top - previous.top;
    const pane = previous.node.closest<HTMLElement>('.as__scroll');
    const scroller = pane && getComputedStyle(pane).display !== 'contents' ? pane : document.scrollingElement ?? document.documentElement;
    if (delta) scroller.scrollTop += delta;
  }, [current]);

  async function load() {
    if (!cursor || reading.current) return;
    const controller = new AbortController();
    reading.current = controller;
    setSaved({ head, before: cursor, rows, status: 'loading' });
    function changed() {
      setSaved({ head, before: null, rows: [], status: 'changed' });
      void onReload();
    }
    try {
      const page = await fetchEarlier(conversation.conversation_id, cursor, controller.signal);
      if (controller.signal.aborted) return;
      if (!sameThread(conversation, page, rows)) return changed();
      const node = history.current?.querySelector('[data-earlier-turn]') ?? history.current?.nextElementSibling;
      if (node) anchor.current = { node, top: node.getBoundingClientRect().top };
      setSaved({ head, before: page.earlier_before ?? null, rows: [...page.messages, ...rows], status: 'ready' });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && [400, 401, 403, 404, 409, 422].includes(error.status)) return changed();
      setSaved({ head, before: cursor, rows, status: 'retry' });
    } finally {
      if (reading.current === controller) reading.current = null;
    }
  }

  if (!UUID.test(before)) return null;
  return (
    <section className={styles.history} ref={history} aria-label="Earlier messages" aria-live="off">
      <div className={styles.top}>
        {current?.status === 'changed' ? (
          <span role="status">Earlier messages are no longer available.</span>
        ) : cursor ? (
          <Button kind="secondary" size="sm" busy={current?.status === 'loading'} busyLabel="Loading earlier messages…" onClick={() => void load()}>
            Show earlier messages
          </Button>
        ) : <span>Beginning of conversation</span>}
        {current?.status === 'retry' && <span role="alert">Earlier messages couldn’t load. Try again.</span>}
        {!!rows.length && <span role="status">{rows.length} earlier {rows.length === 1 ? 'message' : 'messages'} · Read only</span>}
      </div>
      {rows.map((row) => <PastTurn key={row.id} agent={conversation.agent} message={row} />)}
      {!!rows.length && <div className={styles.recent}>Recent messages</div>}
    </section>
  );
}
