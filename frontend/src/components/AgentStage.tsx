'use client';

// Agent states (design/concepts/agent-states-storyboard.html, approved 1 Dec 2026). An agent is idle, working, needs a
// person, can't continue, done (its own part) or verified (the service's record, never the agent's word). Callers map
// what the server says to one of these; nothing here decides a state. Motion is in styles/motion.css and plays only
// when the state changes while the element is on screen; a state that is already there on first draw is still.
/* eslint-disable @next/next/no-img-element -- fixed mascot assets from public/agents, as the features use */
import { useState, type CSSProperties, type ReactNode } from 'react';

import { AGENTS, type AgentKey } from './Avatar';
import { cx } from './internal';

export type AgentState = 'idle' | 'working' | 'waiting' | 'cant' | 'done' | 'verified';

export const AGENT_STATE_WORDS: Record<AgentState, string> = {
  idle: 'ready',
  working: 'working',
  waiting: 'needs a person',
  cant: 'can’t continue',
  done: 'finished its part',
  verified: 'verified',
};

/** The pose image for a state. Only Tola has a waiting pose at web size; the others hold out their work (done). */
export function agentPose(agent: AgentKey, state: AgentState): string {
  const pose = state === 'verified' ? 'done' : state === 'waiting' && agent !== 'tola' ? 'done' : state;
  return `/agents/${agent}-${pose}.png`;
}

/** True once `value` has changed from what it was on first draw: one-shot motion plays only for a change seen here. */
export function useArrived<T>(value: T): boolean {
  const [first] = useState(value);
  const [arrived, setArrived] = useState(false);
  if (!arrived && value !== first) setArrived(true);
  return arrived;
}

// Six squares around the badge, burst once on a verified record that arrives while the stage is on screen.
const BURST = [0, 60, 120, 180, 240, 300].map((deg) => {
  const r = (deg * Math.PI) / 180;
  return { '--dx': `${Math.round(Math.cos(r) * 26)}px`, '--dy': `${Math.round(Math.sin(r) * 26)}px` } as CSSProperties;
});

export function TickMark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 16 16" aria-hidden="true">
      <path d="M4 8.3l2.6 2.6L12 5.4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** The large pose: the figure swaps pose anchored at the feet, bobs while working, nudges once when a person is needed
 *  (with an orange lamp), settles once when it can't continue, and a green tick pops only on a verified record. */
export function AgentStage({ agent, state, className }: { agent: AgentKey; state: AgentState; className?: string }) {
  const arrived = useArrived(state);
  const pose = agentPose(agent, state);
  const [poses, setPoses] = useState<{ now: string; before?: string; seenState: AgentState }>({ now: pose, seenState: state });
  if (state !== poses.seenState) setPoses({ now: pose, before: pose !== poses.now ? poses.now : undefined, seenState: state });
  const swapped = arrived && poses.before !== undefined;
  return (
    <div className={cx('cmp-stage', arrived && 'is-arrived', className)} data-state={state}>
      <span className="cmp-stage__shadow" aria-hidden="true" />
      {/* keyed by state so a nudge or settle plays again on each change */}
      <div className="cmp-stage__fig" key={arrived ? state : 'first'}>
        {swapped && <img key={`out-${poses.before}`} className="cmp-stage__pose is-leaving" src={poses.before} alt="" aria-hidden="true" />}
        <img key={poses.now} className={cx('cmp-stage__pose', swapped && 'is-entering')} src={poses.now} alt={`${AGENTS[agent].name}, ${AGENT_STATE_WORDS[state]}`} />
        {state === 'working' && (
          <span className="cmp-stage__dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
        )}
        {state === 'verified' && (
          <span className="cmp-stage__badge" aria-hidden="true">
            <TickMark />
          </span>
        )}
        {state === 'verified' && arrived && (
          <span className="cmp-stage__burst" aria-hidden="true">
            {BURST.map((style, i) => (
              <i key={i} style={style} />
            ))}
          </span>
        )}
      </div>
      {state === 'waiting' && <span className="cmp-stage__lamp" aria-hidden="true" />}
    </div>
  );
}

const LINE_TONE: Record<Exclude<AgentState, 'idle'>, string> = { working: 'agent', done: 'agent', waiting: 'person', cant: 'info', verified: 'verified' };

/** The sentence that says where the agent stands: a tinted strip (blue agent, orange a person, grey information,
 *  green verified). It rises in when the state changes on screen; a changed `detail` rolls in like a counter. */
export function AgentStateLine({ state, title, detail, className }: { state: Exclude<AgentState, 'idle'>; title: ReactNode; detail?: string; className?: string }) {
  const arrived = useArrived(state);
  const rolled = useArrived(detail);
  return (
    <div className={cx('cmp-agentstate', `cmp-agentstate--${LINE_TONE[state]}`, arrived && 'is-arrived', className)} role="status" key={arrived ? state : 'first'}>
      <span className="cmp-agentstate__sq" aria-hidden="true" />
      <strong>{title}</strong>
      {state === 'working' && (
        <span className="cmp-agentstate__dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      )}
      {detail && (
        <span key={detail} className={cx('cmp-agentstate__detail', rolled && 'is-rolled')}>
          {detail}
        </span>
      )}
    </div>
  );
}
