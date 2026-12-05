'use client';

// The messages of one conversation, in the order returned: each is the person's question, then the agent's card for it
// (working, answer, draft or "can't"). Every string from the API is rendered as text, never as HTML or a link made from it.
import { useRouter } from 'next/navigation';
import { useRef, useState } from 'react';

import { AGENTS, AgentStateLine, Button, ChatMessage, Link, SourceTag } from '@/components';

import { transferTurn } from './api';
import { DraftPanel } from './DraftPanel';
import { imagesAttached, NO_QUESTIONS, SENDING, TRANSFER_REFUSED, watWords, WRITE_UNSURE } from './labels';
import { internalHref, messageAgentState, messageState, turnIdOf, workHref } from './model';
import type { AgentName, Conversation, Message } from './types';
import type { Pending } from './useSend';

const DRAFT_WAITING = 'Check the draft below';

/** Where the agent stands on this message (agent states storyboard), from the server's status only. "Working on it"
 *  while queued or running, "Needs you" while a draft waits for the person, "Can’t continue" when it stopped; a
 *  finished answer needs no line. */
function StateLine({ state, phase, message, at }: { state: ReturnType<typeof messageAgentState>; phase?: 'waiting' | 'running'; message?: Pick<Message, 'started_at'>; at: string }) {
  if (state === 'working') {
    const started = message?.started_at;
    const detail = phase === 'running' && started ? `Started ${watWords(started)}` : phase === 'waiting' ? `Waiting to start. Asked at ${watWords(at)}` : `Asked at ${watWords(at)}`;
    return <AgentStateLine state="working" title="Working on it" detail={detail} className="as-state" />;
  }
  if (state === 'waiting') return <AgentStateLine state="waiting" title="Needs you" detail={DRAFT_WAITING} className="as-state" />;
  if (state === 'cant') return <AgentStateLine state="cant" title="Can’t continue" className="as-state" />;
  return null;
}

/** "Pass to <agent>": only on a message the server marks transferable, and only to the other agents the person may use. */
function PassTo({ message, current, agents }: { message: Message; current: AgentName; agents: AgentName[] }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const writing = useRef(false);
  const others = agents.filter((a) => a !== current);
  if (others.length === 0) return null;
  async function pass(agent: AgentName) {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    setError(undefined);
    try {
      const result = await transferTurn(turnIdOf(message), agent);
      if (result.kind === 'ok') return router.push(`/assistant/${encodeURIComponent(result.data.conversation_id)}`);
      if (result.kind === 'unsure') return setError(WRITE_UNSURE);
      setError(result.error.kind === 'forbidden' ? TRANSFER_REFUSED : result.error.message);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  return (
    <div className="as-pass">
      {others.map((agent) => (
        <Button key={agent} kind="secondary" size="sm" busy={busy} onClick={() => void pass(agent)}>
          Pass to {AGENTS[agent].name}
        </Button>
      ))}
      {error && (
        <p className="psl-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function Thread({ conversation, agents, pending, onAskDifferent, onAskAgain, onReload }: {
  conversation: Conversation;
  agents: AgentName[];
  pending?: Pending;
  onAskDifferent: () => void;
  /** Re-asks the same question (records changed since it was answered). */
  onAskAgain: (question: string) => void;
  onReload: () => Promise<unknown>;
}) {
  const agent = conversation.agent;
  // A pending message the server has not listed yet is shown last.
  const listed = pending ? conversation.messages.some((m) => m.id === pending.id) : true;
  return (
    <section className="as__thread" aria-label="Conversation">
      {conversation.messages.map((message) => {
        const state = messageState(message);
        const agentState = messageAgentState(message);
        const sources = message.sources.map((source, at) => <SourceTag key={at} label={source.label} href={internalHref(source.django_url)} />);
        return (
          <div key={message.id} className="as-turn">
            <ChatMessage from="person" note={message.image_upload_ids.length > 0 ? imagesAttached(message.image_upload_ids.length) : undefined}>
              {message.question}
            </ChatMessage>
            <ChatMessage
              from="agent"
              agent={agent}
              ring={agentState === 'working' || agentState === 'waiting' ? agentState : undefined}
              steps={<StateLine state={agentState} phase={state.kind === 'working' ? state.phase : undefined} message={message} at={message.at} />}
              cannot={state.kind === 'cant' ? state.text : undefined}
              sources={sources.length > 0 && (state.kind === 'answered' || state.kind === 'drafted') ? sources : undefined}
              draft={
                <>
                  {state.kind === 'drafted' && <DraftPanel turnId={turnIdOf(message)} caseId={conversation.case_id} reread={onReload} />}
                  {state.kind !== 'drafted' && message.started_work_id !== null && (
                    <p className="as-started" role="status">
                      Work started. <Link href={workHref(message.started_work_id)}>Open the work item</Link>
                    </p>
                  )}
                  {state.kind === 'cant' &&
                    (state.askAgain ? (
                      <Button kind="secondary" size="sm" disabled={pending !== undefined} onClick={() => onAskAgain(message.question)}>
                        Ask again
                      </Button>
                    ) : (
                      <Button kind="secondary" size="sm" onClick={onAskDifferent}>
                        Ask a different question
                      </Button>
                    ))}
                  {(state.kind === 'answered' || state.kind === 'drafted') && message.finished_at && <p className="psl-hint">Answered {watWords(message.finished_at)}</p>}
                  {message.transfer_url && state.kind !== 'working' && <PassTo message={message} current={agent} agents={agents} />}
                </>
              }
            >
              {state.kind === 'answered' || state.kind === 'drafted' ? state.answer : undefined}
            </ChatMessage>
          </div>
        );
      })}
      {pending && !listed && (
        <div className="as-turn">
          <ChatMessage from="person" note={pending.sending ? SENDING : undefined}>
            {pending.text}
          </ChatMessage>
          {!pending.sending && (
            <ChatMessage from="agent" agent={agent} ring="working" steps={<StateLine state="working" phase="waiting" at={pending.at} />}>
              {undefined}
            </ChatMessage>
          )}
        </div>
      )}
      {conversation.messages.length === 0 && !pending && <p className="psl-hint">{NO_QUESTIONS}. Ask below.</p>}
    </section>
  );
}
