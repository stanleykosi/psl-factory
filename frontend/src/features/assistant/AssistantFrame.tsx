'use client';

// /assistant (SCR-05): the conversation list on the left, the home or thread in the middle, the agent and its context
// on the right. It lives in the route layout, so the list is read once and kept while the person moves between
// conversations. On phones the list is the "earlier" sheet. The New conversation sheet is opened from here.
import { usePathname } from 'next/navigation';
import { useCallback, useMemo, useState, type ReactNode } from 'react';

import type { Me } from '@/api/types';
import { BottomSheet, Button, GateSlot, PageGate, useIsPhone } from '@/components';
import { useMe } from '@/shell/AppShell';
import { hasDestination, visibleDestinations } from '@/shell/destinations';
import { NotOpenState } from '@/shell/FrameStates';

import { AssistantContext } from './AssistantContext';
import { ConversationList } from './ConversationList';
import { LIST_NOTE } from './labels';
import { NewConversation } from './NewConversation';
import type { AgentName } from './types';
import { useConversationList } from './useConversationList';
import './assistant.css';

export function AssistantFrame({ children }: { children: ReactNode }) {
  const me = useMe();
  if (!hasDestination(me, 'assistant')) return <NotOpenState first={visibleDestinations(me.destinations)[0]} />;
  // one skeleton for the page: the conversation list and the thread (or home) draw together once both have answered
  return (
    <PageGate>
      <AuthorizedAssistant me={me}>{children}</AuthorizedAssistant>
    </PageGate>
  );
}

function AuthorizedAssistant({ me, children }: { me: Me; children: ReactNode }) {
  const pathname = usePathname() ?? '/assistant';
  const phone = useIsPhone();
  const list = useConversationList();
  const [sheet, setSheet] = useState(false);
  const [creating, setCreating] = useState<{ agent?: AgentName }>();
  const showList = useCallback(() => setSheet(true), []);
  const openNew = useCallback((preset?: { agent?: AgentName }) => setCreating(preset ?? {}), []);
  const agents = me.assistant_agents;
  const value = useMemo(() => ({ me, agents: agents ?? [], list, openNew, showList }), [me, agents, list, openNew, showList]);

  const current = /^\/assistant\/([^/]+)/.exec(pathname)?.[1];
  const currentId = current ? decodeURIComponent(current) : undefined;
  const rows = (
    <ConversationList state={list.state} currentId={currentId} onRetry={list.retry} pathname={pathname} onOpen={() => setSheet(false)} onNew={() => openNew()} />
  );

  return (
    <AssistantContext.Provider value={value}>
      <GateSlot settled={list.state.status !== 'loading'} />
      <div className="as">
        {!phone && (
          <aside className="as__list" aria-label="Conversations">
            <Button kind="secondary" size="lg" className="as__new" disabled={value.agents.length === 0} onClick={() => openNew()}>
              + New conversation
            </Button>
            <div className="as__listscroll">{rows}</div>
            <p className="as__note">{LIST_NOTE}</p>
          </aside>
        )}
        {children}
        {phone && sheet && (
          <BottomSheet title="Earlier conversations" onClose={() => setSheet(false)}>
            {rows}
          </BottomSheet>
        )}
        {creating && <NewConversation agents={value.agents} preset={creating} onClose={() => setCreating(undefined)} onCreated={() => void list.refresh()} />}
      </div>
    </AssistantContext.Provider>
  );
}
