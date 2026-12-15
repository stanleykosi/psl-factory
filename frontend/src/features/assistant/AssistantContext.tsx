'use client';

import { createContext, useContext } from 'react';

import type { Me } from '@/api/types';

import type { AgentName, Conversation } from './types';
import type { useConversationList } from './useConversationList';

export type AssistantContextValue = {
  me: Me;
  /** A new /me read on return to this tab invalidates historical projections. */
  viewRevision?: number;
  /** E-ME `assistant_agents`, in the order returned; nothing else decides who may be talked to. */
  agents: AgentName[];
  list: ReturnType<typeof useConversationList>;
  /** Hand the first server response to its thread across a single client-side navigation. */
  first?: Conversation;
  handoff?: (value?: Conversation) => void;
  /** Opens the New conversation sheet, with an agent already chosen when the entry point knows it. */
  openNew: (preset?: { agent?: AgentName }) => void;
  /** Opens the list as a sheet (phones). */
  showList: () => void;
};

export const AssistantContext = createContext<AssistantContextValue | null>(null);

export function useAssistant(): AssistantContextValue {
  const value = useContext(AssistantContext);
  if (!value) throw new Error('useAssistant is only available inside AssistantFrame');
  return value;
}
