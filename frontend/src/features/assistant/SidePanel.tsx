'use client';

// The agent and its context: the pose that matches the conversation, one sentence on where it stands, the scope the
// record states, and the standing note on what agents cannot do.
/* eslint-disable @next/next/no-img-element -- fixed mascot assets from public/agents, as the other features use */
import { AGENTS } from '@/components';

import { CANNOT_NOTE, SCOPE_WORDS } from './labels';
import { isWorking, messageState } from './model';
import type { AgentName, Conversation, Scope } from './types';

export type Pose = 'idle' | 'working' | 'done' | 'cant';

/** The pose from the latest message; a conversation with none, or an unreadable one, is idle. */
export function poseFor(conversation: Pick<Conversation, 'messages'>): Pose {
  const last = conversation.messages[conversation.messages.length - 1];
  if (!last) return 'idle';
  if (isWorking(conversation.messages)) return 'working';
  const kind = messageState(last).kind;
  return kind === 'cant' ? 'cant' : kind === 'drafted' ? 'done' : 'idle';
}

export function sideSentence(name: string, conversation: Pick<Conversation, 'messages'>): string | undefined {
  const last = conversation.messages[conversation.messages.length - 1];
  if (!last) return `${name} is ready.`;
  if (isWorking(conversation.messages)) return `${name} is working on it. You can leave; you’ll be alerted.`;
  const kind = messageState(last).kind;
  if (kind === 'cant') return `${name} couldn’t answer that.`;
  return kind === 'drafted' ? `${name} has a draft ready for you to check.` : `${name} answered from records you can see.`;
}

export function SidePanel({ agent, pose, status, scope }: { agent: AgentName; pose: Pose; status: string | undefined; scope: Scope | undefined }) {
  const who = AGENTS[agent];
  return (
    <aside className="as__side" aria-label="Agent and context">
      <div className="as__sidebody">
        <div className={`as__pose as__pose--${agent}`}>
          <img src={`/agents/${agent}-${pose}.png`} alt={`${who.name} pose`} />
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
