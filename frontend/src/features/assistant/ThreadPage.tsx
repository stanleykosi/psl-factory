'use client';

// /assistant/[conversationId]: one conversation. Reads GET …/conversations/{id}, polls while a message is queued or
// running, and holds the composer for the agent of the conversation. A conversation that is not the person's, or unknown,
// shows nothing of it. Opening or reloading only reads.
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

import { AGENTS, Button, EmptyState, ErrorState, GateSlot, Link, Loading, Skeleton, useIsPhone } from '@/components';
import { usePhoneBack } from '@/shell/AppShell';
import { SignedOutState } from '@/shell/FrameStates';

import { useAssistant } from './AssistantContext';
import { postMessage } from './api';
import { TalkTo } from './Chrome';
import { ComposerBar } from './ComposerBar';
import { NOT_FOUND, REFRESH_FAILED, RESTRICTED, STILL_WORKING } from './labels';
import { activity, isWorking } from './model';
import { SidePanel } from './SidePanel';
import { Thread } from './Thread';
import type { Conversation } from './types';
import { useConversation } from './useConversation';
import { useSend } from './useSend';

function PhoneHeader({ title }: { title: string }) {
  usePhoneBack({ label: 'Assistant', href: '/assistant', note: title });
  return null;
}

function Open({ conversation, refreshFailed, gaveUp, reload, loadSources, append }: {
  conversation: Conversation;
  refreshFailed: boolean;
} & Pick<ReturnType<typeof useConversation>, 'reload' | 'loadSources' | 'append' | 'gaveUp'>) {
  const { agents, list, viewRevision } = useAssistant();
  const router = useRouter();
  const phone = useIsPhone();
  const pathname = usePathname() ?? '/assistant';
  const agent = conversation.agent;
  const requested = useSearchParams().get('assistant_turn');
  const linked = requested && conversation.messages.some((message) => message.id === requested) ? requested : undefined;
  const opened = useRef<string | undefined>(undefined);
  const listed = list.state.status === 'ready' ? list.state.items.find((row) => row.conversation_id === conversation.conversation_id) : undefined;
  // Switching between Recent and Archived can remove the open row. Keep the
  // last name from this thread's authorised history until it is re-read.
  const heading = listed ?? conversation;
  const display = heading.custom_title || heading.topic || heading.title;
  const [previousTitle, setPreviousTitle] = useState(display);
  const title = !listed && conversation.can_rename && (list.state.status === 'ready' || list.state.status === 'loading')
    ? previousTitle : display;
  if (title !== previousTitle) setPreviousTitle(title);
  const last = conversation.messages.at(-1);
  const uploadCaseId = last?.status === 'answered' ? last.result?.upload_case_id || undefined : undefined;
  const send = useSend({
    conversationId: conversation.conversation_id, caseId: conversation.case_id,
    working: isWorking(conversation.messages), reload, append, listChanged: list.refresh, uploadCaseId,
  });
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const lastId = send.pending?.id ?? last?.id;
  const previous = useRef<string | undefined>(undefined);
  const phase = send.pending ? 'sending' : last?.status;
  function trackScroll() {
    const node = scroller.current;
    if (node) follow.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
  }
  useLayoutEffect(() => {
    const el = scroller.current;
    if (opened.current !== linked) {
      opened.current = linked;
      const target = linked && document.getElementById('as-turn-' + linked);
      if (target && el?.contains(target)) {
        follow.current = linked === lastId;
        previous.current = lastId;
        target.focus({ preventScroll: true });
        target.scrollIntoView?.({ block: 'start' });
        return;
      }
    }
    const latest = el?.querySelector<HTMLElement>('.as-turn:last-child');
    if (!el || !latest || (!follow.current && previous.current === lastId)) return;
    previous.current = lastId;
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (phone) {
      latest.scrollIntoView?.({ block: latest.offsetHeight <= (el.clientHeight || window.innerHeight) ? 'end' : 'start' });
    } else if (latest.offsetHeight + 24 <= el.clientHeight) {
      // Turn fits in the viewport: scroll to the bottom so action buttons and suggestion chips are immediately visible.
      el.scrollTop = maxScroll;
    } else {
      // Keep the start of a very long answer readable, and don't jump away from an earlier answer.
      const top = latest.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
      el.scrollTop = Math.min(maxScroll, Math.max(0, top - 12));
    }
  }, [lastId, linked, phase, phone, last?.result?.status]);
  const name = AGENTS[agent].name;
  const input = useRef<HTMLTextAreaElement>(null);
  // Hold stable event handlers so editing a draft does not redraw every previous
  // answer, spreadsheet preview and decision form on every keystroke.
  const controls = useRef(send);
  useLayoutEffect(() => { controls.current = send; }, [send]);
  const askDifferent = useCallback(() => input.current?.focus(), []);
  const askAgain = useCallback((question: string) => {
    const field = input.current;
    const draft = controls.current;
    if (!field || field.readOnly || draft.busy) return;
    // Even a short reply like "yes" could authorize a different proposal now.
    // Copy only into an empty composer and always leave Send to the person.
    if (!draft.text && !draft.images.length && !draft.sources.length) draft.setText(question);
    field.focus();
  }, []);
  const suggest = useCallback((question: string) => {
    if (!input.current || input.current.readOnly || controls.current.busy) return;
    controls.current.setText(question);
    input.current.focus();
  }, []);
  const [stopping, setStopping] = useState(false);
  const stopGeneration = useCallback(async () => {
    if (stopping) return;
    setStopping(true);
    try {
      const outcome = await postMessage(conversation.conversation_id, { text: '/stop', idempotency_key: crypto.randomUUID() });
      if (outcome.kind === 'ok' && outcome.data.message) {
        append(outcome.data.message);
        list.refresh();
      } else {
        await reload();
      }
      input.current?.focus();
    } finally {
      setStopping(false);
    }
  }, [stopping, conversation.conversation_id, append, list, reload]);
  return (
    <>
      <div className="as__center">
        <PhoneHeader title={title} />
        {!phone && <TalkTo agents={agents} selected={agent} onPick={(next) => router.push(`/assistant?agent=${next}`)} />}
        <div className="as__titlebar">
          <h1 className="as__title" title={title}>{phone && <span>{name} · </span>}{title}</h1>
          <Link className="as-fresh" href={'/assistant?agent=' + agent} prefetch={false} title={'Start a new topic with ' + name}>
            <span aria-hidden="true">+</span> New topic
          </Link>
        </div>
        <div className="as__scroll" ref={scroller} onScroll={trackScroll}>
          <Thread key={viewRevision} conversation={conversation} agents={agents} pending={send.pending} hasDraft={!!(send.text || send.images.length || send.sources.length)}
            onAskDifferent={askDifferent} onAskAgain={askAgain} onReload={reload} onSuggest={suggest} />
          {gaveUp && (
            <div className="as-working" role="status">
              <strong>{STILL_WORKING}</strong>
              <Button kind="secondary" size="sm" onClick={() => void reload()}>
                Reload
              </Button>
            </div>
          )}
          {refreshFailed && (
            <p className="psl-hint as__refresh" role="status">
              {REFRESH_FAILED}
            </p>
          )}
        </div>
        <ComposerBar agent={agent} inputRef={input} conversation={conversation} send={send} pathname={pathname} loadSources={loadSources} documents={!!uploadCaseId} onStop={() => void stopGeneration()} stopping={stopping} />
      </div>
      {!phone && (
        <SidePanel
          agent={agent}
          pose={send.pending ? 'idle' : activity(last)}
          conversation={conversation}
        />
      )}
    </>
  );
}

export function ThreadPage({ id }: { id: string }) {
  // A different thread must not inherit a pending message, transcript or attachment.
  return <ConversationPage key={id} id={id} />;
}

function ConversationPage({ id }: { id: string }) {
  const { agents, list, first, handoff, viewRevision } = useAssistant();
  const router = useRouter();
  const pathname = usePathname() ?? '/assistant';
  const { state, reload, retry, gaveUp, append, loadSources } = useConversation(id, list.refresh, first, viewRevision);
  useEffect(() => {
    if (first) handoff?.();
  }, [first, handoff]);

  if (state.status === 'ready') return <Open conversation={state.data} refreshFailed={state.refreshFailed} gaveUp={gaveUp} reload={reload} loadSources={loadSources} append={append} />;
  let body;
  if (state.status === 'loading') {
    body = (
      <>
        <GateSlot />
        <Skeleton widths={[60, 80, 50]} />
        <Loading>Loading…</Loading>
      </>
    );
  } else if (state.status === 'signed_out') body = <SignedOutState pathname={pathname} />;
  else if (state.status === 'missing') body = <EmptyState title={NOT_FOUND} level={2}>It may belong to someone else, or it may be gone.</EmptyState>;
  else if (state.status === 'restricted')
    body = (
      <EmptyState
        title={RESTRICTED}
        level={2}
        action={
          <Button kind="secondary" onClick={retry}>
            Reload
          </Button>
        }
      >
        Your access to this project may have changed.
      </EmptyState>
    );
  else
    body = (
      <ErrorState title="Couldn’t load this conversation" onRetry={retry} retryLabel="Try again">
        Nothing was changed.
      </ErrorState>
    );
  const [stopping, setStopping] = useState(false);
  const stopGeneration = useCallback(async () => {
    if (stopping) return;
    setStopping(true);
    try {
      const outcome = await postMessage(conversation.conversation_id, { text: '/stop', idempotency_key: crypto.randomUUID() });
      if (outcome.kind === 'ok' && outcome.data.message) {
        append(outcome.data.message);
        list.refresh();
      } else {
        await reload();
      }
      input.current?.focus();
    } finally {
      setStopping(false);
    }
  }, [stopping, conversation.conversation_id, append, list, reload]);
  return (
    <div className="as__center">
      <TalkTo agents={agents} onPick={(next) => router.push(`/assistant?agent=${next}`)} />
      <h1 className="cmp-sr">Conversation</h1>
      <div className="as__state">{body}</div>
    </div>
  );
}
