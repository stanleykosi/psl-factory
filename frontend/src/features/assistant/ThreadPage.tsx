'use client';

// /assistant/[conversationId]: one conversation. Reads GET …/conversations/{id}, polls while a message is queued or
// running, and holds the composer for the agent of the conversation. A conversation that is not the person's, or unknown,
// shows nothing of it. Opening or reloading only reads.
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef } from 'react';

import { AGENTS, Button, EmptyState, ErrorState, Loading, Skeleton, useIsPhone } from '@/components';
import { usePhoneBack } from '@/shell/AppShell';
import { SignedOutState } from '@/shell/FrameStates';

import { useAssistant } from './AssistantContext';
import { TalkTo } from './Chrome';
import { ComposerBar } from './ComposerBar';
import { NOT_FOUND, REFRESH_FAILED, RESTRICTED, STILL_WORKING } from './labels';
import { conversationAgentState } from './model';
import { SidePanel, sideSentence } from './SidePanel';
import { Thread } from './Thread';
import type { Conversation } from './types';
import { useConversation } from './useConversation';
import { useSend } from './useSend';

function PhoneHeader({ title }: { title: string }) {
  usePhoneBack({ label: 'Assistant', href: '/assistant', note: title });
  return null;
}

function Open({ conversation, refreshFailed, gaveUp, reload }: { conversation: Conversation; refreshFailed: boolean; gaveUp: boolean; reload: ReturnType<typeof useConversation>['reload'] }) {
  const { agents, list } = useAssistant();
  const router = useRouter();
  const phone = useIsPhone();
  const pathname = usePathname() ?? '/assistant';
  const agent = conversation.agent;
  const working = conversation.messages.some((m) => ['queued', 'running'].includes(m.status?.trim().toLowerCase()));
  const send = useSend({ conversationId: conversation.conversation_id, caseId: conversation.case_id, working, reload, listChanged: list.refresh });
  // Only the thread scrolls on desktop: a conversation that opens, or a reply that arrives, shows the latest message.
  const scroller = useRef<HTMLDivElement>(null);
  const count = conversation.messages.length + (send.pending ? 1 : 0);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
    el?.querySelector('.as__thread')?.lastElementChild?.scrollIntoView?.({ block: 'nearest' });
  }, [count]);
  const name = AGENTS[agent].name;
  const askDifferent = () => document.querySelector<HTMLTextAreaElement>('.as__composer textarea')?.focus();
  return (
    <>
      <div className="as__center">
        <PhoneHeader title={conversation.title} />
        {!phone && <TalkTo agents={agents} onPick={(next) => router.push(`/assistant?agent=${next}`)} />}
        <h1 className="as__title">{conversation.title}</h1>
        <div className="as__scroll" ref={scroller}>
          <Thread conversation={conversation} agents={agents} pending={send.pending} onAskDifferent={askDifferent} onAskAgain={(question) => void send.askAgain(question)} onReload={reload} />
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
        <ComposerBar agent={agent} conversation={conversation} send={send} pathname={pathname} />
      </div>
      {!phone && <SidePanel agent={agent} state={conversationAgentState(conversation)} status={sideSentence(name, conversation)} scope={conversation.scope} />}
    </>
  );
}

export function ThreadPage({ id }: { id: string }) {
  const { agents, list } = useAssistant();
  const router = useRouter();
  const pathname = usePathname() ?? '/assistant';
  const { state, reload, retry, gaveUp } = useConversation(id, list.refresh);

  if (state.status === 'ready') return <Open conversation={state.data} refreshFailed={state.refreshFailed} gaveUp={gaveUp} reload={reload} />;
  let body;
  if (state.status === 'loading') {
    body = (
      <>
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
  return (
    <div className="as__center">
      <TalkTo agents={agents} onPick={(next) => router.push(`/assistant?agent=${next}`)} />
      <h1 className="cmp-sr">Conversation</h1>
      <div className="as__state">{body}</div>
    </div>
  );
}
