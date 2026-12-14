'use client';

// "Talk to" chips: the agents E-ME names, in the order returned. The pressed one is the agent on the home; in a
// thread none is pressed, because the thread belongs to the agent that answered.
import { AGENTS, AgentAvatar, Button } from '@/components';

import type { AgentName } from './types';

export function TalkTo({ agents, selected, onPick }: { agents: AgentName[]; selected?: AgentName; onPick: (agent: AgentName) => void }) {
  if (agents.length === 1 && selected === agents[0]) return null;
  return (
    <div role="group" aria-label="Talk to" className="as__talk">
      <span className="as__eyebrow">TALK TO</span>
      {agents.map((agent) => (
        <Button key={agent} kind="bare" className={`as-chip as-chip--${agent}`} aria-pressed={selected === agent} onClick={() => onPick(agent)}>
          <AgentAvatar agent={agent} />
          {AGENTS[agent].name}
          <span className="as-chip__team">· {AGENTS[agent].team}</span>
        </Button>
      ))}
    </div>
  );
}
