'use client';

// /assistant (SCR-05): the conversation list on the left, the home or thread in the middle, the agent and its context
// on the right. It lives in the route layout, so the list is read once and kept while the person moves between
// conversations. On phones the list is the "earlier" sheet. The New conversation sheet is opened from here.
import { usePathname } from 'next/navigation';
import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react';

import type { Me } from '@/api/types';
import { BottomSheet, Button, PageGate, useIsPhone } from '@/components';
import { useMe } from '@/shell/AppShell';
import { hasDestination, visibleDestinations } from '@/shell/destinations';
import { NotOpenState } from '@/shell/FrameStates';

import { AssistantContext } from './AssistantContext';
import { ConversationList } from './ConversationList';
import { LIST_NOTE } from './labels';
import { NewConversation } from './NewConversation';
import type { AgentName, Conversation } from './types';
import { useConversationList } from './useConversationList';
import './assistant.css';

export function AssistantFrame({ children }: { children: ReactNode }) {
  const me = useMe();
  if (!hasDestination(me, 'assistant')) return <NotOpenState first={visibleDestinations(me.destinations)[0]} />;
  // The history rail can load independently of the first question.
  return (
    <PageGate>
      <AuthorizedAssistant me={me}>{children}</AuthorizedAssistant>
    </PageGate>
  );
}

function AuthorizedAssistant({ me, children }: { me: Me; children: ReactNode }) {
  const pathname = usePathname() ?? '/assistant';
  const phone = useIsPhone();
  const [view, setView] = useState({ me, revision: 0 });
  const list = useConversationList(view.revision);
  const [sheet, setSheet] = useState(false);
  const historyPicker = useRef<HTMLButtonElement>(null);
  const [creating, setCreating] = useState<{ agent?: AgentName }>();
  const showList = useCallback(() => setSheet(true), []);
  const openNew = useCallback((preset?: { agent?: AgentName }) => setCreating(preset ?? {}), []);
  const [first, setFirst] = useState<{ owner: Me; data: Conversation }>();
  const handoff = useCallback((data?: Conversation) => setFirst(data && { owner: me, data }), [me]);
  if (view.me !== me) {
    // A different sign-in remounts the shell. On the same sign-in, keep the
    // composer but re-read the list and thread, including their permissions.
    setView({ me, revision: view.revision + 1 });
    setCreating(undefined);
    setSheet(false);
    setFirst(undefined);
  }
  const agents = me.assistant_agents;
  const value = useMemo(() => ({
    me, viewRevision: view.revision, agents: agents ?? [], list, openNew, showList, handoff,
    first: first?.owner === me ? first.data : undefined,
  }), [me, view.revision, agents, list, openNew, showList, handoff, first]);

  const current = /^\/assistant\/([^/]+)/.exec(pathname)?.[1];
  const currentId = current ? decodeURIComponent(current) : undefined;
  const rows = (
    <ConversationList state={list.state} history={list.history} currentId={currentId} onRetry={list.retry}
      initialFocus={phone ? historyPicker : undefined} pathname={pathname} onOpen={() => setSheet(false)} />
  );

  return (
    <AssistantContext.Provider value={value}>
      <div className="as">
        {!phone && (
          <aside className="as__list" aria-label="Conversations">
            <Button kind="secondary" size="lg" className="as__new" disabled={value.agents.length === 0} onClick={() => openNew()}>
              <span aria-hidden="true">+</span> New conversation
            </Button>
            <div className="as__listscroll">{rows}</div>
            <p className="as__note">{LIST_NOTE}</p>
          </aside>
        )}
        {children}
        {phone && sheet && (
          <BottomSheet title="Earlier conversations" initialFocus={historyPicker} onClose={() => setSheet(false)}>
            {rows}
          </BottomSheet>
        )}
        {creating && <NewConversation agents={value.agents} preset={creating} onClose={() => setCreating(undefined)} onCreated={() => void list.refresh()} />}
      </div>
    </AssistantContext.Provider>
  );
}
