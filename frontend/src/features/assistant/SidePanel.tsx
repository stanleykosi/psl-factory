'use client';

// The right rail shows the scope and links back into this conversation only.
/* eslint-disable @next/next/no-img-element -- fixed mascot assets from public/agents, as the other features use */
import { AGENTS, Button } from '@/components';

import { CANNOT_NOTE, SCOPE_WORDS } from './labels';
import type { Activity } from './model';
import type { AgentName, Conversation } from './types';

function jumpTo(id: string) {
  const target = document.getElementById('as-turn-' + id);
  target?.focus({ preventScroll: true });
  target?.scrollIntoView?.({ block: 'start' });
}

export function SidePanel({ agent, pose, conversation }: { agent: AgentName; pose: Activity; conversation?: Conversation }) {
  const who = AGENTS[agent];
  const image = pose === 'waiting' && agent !== 'tola' ? 'idle' : pose;
  const messages = conversation?.messages ?? [];
  const scope = conversation?.scope ?? 'department';
  return (
    <aside className="as__side" aria-label="Agent and context">
      <div className="as__sidebody">
        <div className={'as__pose as__pose--' + agent} data-activity={agent === 'zainab' ? undefined : pose}>
          {agent === 'ops' ? (
            <svg width="72" height="72" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
              <path d="M12 2L4 5v6c0 5.5 3.4 9.7 8 11 4.6-1.3 8-5.5 8-11V5l-8-3z" />
              <path d="M9 12l2 2 4-4" />
            </svg>
          ) : (
            <img src={'/agents/' + agent + '-' + image + '.png'} alt="" />
          )}
        </div>
        <p className="as-kicker">{who.name} · {who.role}</p>
        <div className="as__fact">
          <strong>{SCOPE_WORDS[scope]}</strong>
          {scope === 'project' && conversation?.title && <span>{conversation.title}</span>}
          {scope === 'department' && !messages.length && <span>Name a project to focus on just that work.</span>}
        </div>
        {messages.length > 1 && (
          <nav className="as-jumps" aria-label="In this chat">
            <h2>In this chat</h2>
            {messages.slice(-5).map((message, index, recent) => (
              <Button kind="bare" className="as-jump" key={message.id} onClick={() => jumpTo(message.id)}>
                <span className="as-jump__number">{messages.length - recent.length + index + 1}</span>
                <span className="as-jump__label">{message.question}</span>
              </Button>
            ))}
          </nav>
        )}
      </div>
      <p className="as__cannot">{CANNOT_NOTE}</p>
    </aside>
  );
}
