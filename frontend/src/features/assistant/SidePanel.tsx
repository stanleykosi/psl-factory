'use client';

// The agent and its context: the agent's state as a moving pose (agent states storyboard), one sentence on where it
// stands, the scope the record states, and the standing note on what agents cannot do.
import { AgentStage, type AgentState } from '@/components';

import { CANNOT_NOTE, SCOPE_WORDS } from './labels';
import { isWorking, messageAgentState, messageState } from './model';
import type { AgentName, Conversation, Scope } from './types';

export function sideSentence(name: string, conversation: Pick<Conversation, 'messages'>): string | undefined {
  const last = conversation.messages[conversation.messages.length - 1];
  if (!last) return `${name} is ready.`;
  if (isWorking(conversation.messages)) return `${name} is working on it. You can leave; you’ll be alerted.`;
  const state = messageAgentState(last);
  if (state === 'cant') return `${name} couldn’t answer that.`;
  if (state === 'waiting') return `${name} has a draft ready for you to check.`;
  return messageState(last).kind === 'drafted' ? `${name} handed the draft over as work.` : `${name} answered from records you can see.`;
}

export function SidePanel({ agent, state, status, scope }: { agent: AgentName; state: AgentState; status: string | undefined; scope: Scope | undefined }) {
  return (
    <aside className="as__side" aria-label="Agent and context">
      <div className="as__sidebody">
        <div className={`as__pose as__pose--${agent}`}>
          <AgentStage agent={agent} state={state} />
        </div>
        <p className="as__status" aria-live="polite">
          {status}
        </p>
        <div className="as__fact">
          <span>Conversation</span>
          <span>{scope ? SCOPE_WORDS[scope] : 'Choose a project to start'}</span>
        </div>
        <div className="as__fact">
          <span>Your access</span>
          <span>Records you can see</span>
        </div>
      </div>
      <p className="as__cannot">{CANNOT_NOTE}</p>
    </aside>
  );
}
