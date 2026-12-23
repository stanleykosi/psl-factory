'use client';

// The messages of one conversation, in the order returned: each is the person's question, then the agent's card for it
// (working, answer, draft or "can't"). Every string from the API is rendered as text, never as HTML or a link made from it.
import { useRouter } from 'next/navigation';
import { memo, useEffect, useRef, useState } from 'react';

import { AGENTS, BusySquares, Button, ChatMessage, Disclosure, Link } from '@/components';

import { destination } from '@/shell/destination';

import { AnswerBody } from './AnswerBody';
import { AnswerTools, ResultSummary } from './AnswerTools';
import { fetchTurn, transferTurn } from './api';
import { DraftPanel } from './DraftPanel';
import { EarlierMessages } from './EarlierMessages';
import { SourceEvidence } from './SourceEvidence';
import { CHECKING_DELIVERY, imagesAttached, NO_QUESTIONS, SENDING, TRANSFER_REFUSED, watWords, WRITE_UNSURE } from './labels';
import { activity, handoff, internalHref, isWorking, messageState, questionsOnly, workHref } from './model';
import type { AgentName, Conversation, Message } from './types';
import type { Pending } from './useSend';

function Working({ phase, message, at }: { phase: 'waiting' | 'running'; message?: Pick<Message, 'started_at' | 'result'>; at: string }) {
  const started = message?.started_at;
  const progress = [...new Set([message?.result?.title, message?.result?.status].filter(Boolean))].join(' · ');
  return (
    <div className="as-working" role="status">
      <BusySquares /><strong>{progress || 'Working on it'}</strong>
      <span>{phase === 'running' && started ? `Started ${watWords(started)}` : phase === 'waiting' ? `Waiting to start. Asked at ${watWords(at)}` : `Asked at ${watWords(at)}`}</span>
    </div>
  );
}

/** "Pass to <agent>": only on a message the server marks transferable, and only to the other agents the person may use. */
function PassTo({ message, current, agents }: { message: Message; current: AgentName; agents: AgentName[] }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const writing = useRef(false);
  const destination = handoff(message);
  if (!destination) return null;
  if (destination !== 'offer') return <Link href={destination} prefetch={false}>Open the transferred conversation</Link>;
  const target = 'transfer_agent' in message ? message.transfer_agent : null;
  const others = agents.filter((agent) => agent !== current && agent === target);
  if (others.length === 0) return null;
  async function pass(agent: AgentName) {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    setError(undefined);
    try {
      const result = await transferTurn(message.id, agent);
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

const AnswerSources = memo(function AnswerSources({ message, chat }: { message: Message; chat: Conversation }) {
  const sources = message.sources.map((source, index) => (
    <SourceEvidence key={index + '-' + source.django_url} label={source.label} url={source.django_url} chat={chat} />
  ));
  if (sources.length <= 3) return <>{sources}</>;
  return (
    <Disclosure summary={'View ' + sources.length + ' sources'} openSummary="Hide sources" look="link">
      <div className="as-evidence">{sources}</div>
    </Disclosure>
  );
});

// Recheck a previous report without changing the live conversation, re-opening
// any earlier decision, or arming a second poller. A new thread read supersedes it.
function EarlierReport({ chat, source }: { chat: Conversation; source: Message }) {
  const agent = chat.agent;
  const [result, setResult] = useState<{ source: Message; value?: Message; checkedAt?: string }>();
  const [busy, setBusy] = useState(false);
  const read = useRef<AbortController | null>(null);
  useEffect(() => () => { read.current?.abort(); }, []);
  const saved = result?.source === source ? result : undefined;
  const message = saved ? saved.value : source;
  async function check() {
    if (read.current) return;
    const controller = new AbortController();
    read.current = controller;
    setBusy(true);
    try {
      const row = await fetchTurn(source.id, controller.signal);
      if (controller.signal.aborted) return;
      const valid = row.id === source.id && row.status === 'answered' && row.result?.kind === 'reports' && !!row.answer;
      setResult({ source, value: valid ? row : undefined, checkedAt: new Date().toISOString() });
    } catch {
      if (!controller.signal.aborted) setResult({ source });
    } finally {
      read.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <ChatMessage
      from="agent" agent={agent}
      sources={message?.sources.length ? <AnswerSources message={message} chat={chat} /> : undefined}
      draft={
        <>
          {message && <AnswerTools message={message} />}
          {(!message || message.result?.refresh) && (
            <div className="as-tools">
              <Button kind="secondary" size="sm" busy={busy} busyLabel="Checking…" onClick={() => void check()}>Check progress</Button>
              {!message && <span role="alert">I couldn’t check this report. Try again or ask for the latest version.</span>}
              {message && saved && !busy && <span role="status">Checked at {watWords(saved.checkedAt)}</span>}
            </div>
          )}
        </>
      }
    >
      {message && <><ResultSummary message={message} monitoring={false} /><AnswerBody text={message.answer ?? ''} title={message.result?.title} /></>}
    </ChatMessage>
  );
}

export const Thread = memo(function Thread({ conversation, agents, pending, hasDraft, onAskDifferent, onAskAgain, onReload, onSuggest }: {
  conversation: Conversation;
  agents: AgentName[];
  pending?: Pending;
  hasDraft?: boolean;
  onAskDifferent: () => void;
  onSuggest: (question: string) => void;
  /** Copies a previous message for review without sending it. */
  onAskAgain: (question: string) => void;
  onReload: () => Promise<unknown>;
}) {
  const agent = conversation.agent;
  const limited = questionsOnly(conversation);
  const busy = !!pending || isWorking(conversation.messages);
  // A pending message the server has not listed yet is shown last.
  const listed = pending ? conversation.messages.some((m) => m.id === pending.id) : true;
  return (
    <div className="as__thread" role="log" aria-label="Conversation" aria-relevant="additions text">
      {conversation.earlier_before && conversation.earlier_before === conversation.messages[0]?.id && (
        <EarlierMessages
          key={[conversation.conversation_id, conversation.case_id, conversation.agent, conversation.scope, limited, conversation.earlier_before].join(':')}
          conversation={conversation} before={conversation.earlier_before} onReload={onReload}
        />
      )}
      {conversation.messages.map((message) => {
        const state = messageState(message);
        const answered = state.kind === 'answered' || state.kind === 'drafted';
        const isLast = message.id === conversation.messages.at(-1)?.id && !pending;
        const earlierReport = !limited && state.kind === 'answered' && message.result?.kind === 'reports'
          && message.result.refresh && message.id !== conversation.messages.at(-1)?.id;
        const work = message.started_work_id != null ? workHref(message.started_work_id) : undefined;
        const reconcile = state.kind === 'reconciliation_required';
        const target = reconcile ? destination(message.reconciliation_url, 'web') : null;
        const self = target?.split(/[?#]/, 1)[0].replace(/\/$/, '') === `/assistant/${conversation.conversation_id}`
          || target === `#as-turn-${message.id}`;
        const original = (self ? null : target) ?? work ?? message.result?.links?.map(link => internalHref(link.url)).find(Boolean);
        const docs = message.file_upload_ids?.length ?? 0;
        const note = [message.image_upload_ids.length ? imagesAttached(message.image_upload_ids.length) : '', docs ? docs + (docs === 1 ? ' document attached' : ' documents attached') : ''].filter(Boolean).join(' · ');
        return (
          <div key={message.id} id={'as-turn-' + message.id} tabIndex={-1} className="as-turn">
            <ChatMessage from="person" note={note}>
              {message.question}
            </ChatMessage>
            {isLast && !reconcile && !limited && !busy && (
              <div className="as-edit-last">
                <Button kind="bare" className="as-copy" onClick={() => onSuggest(message.question)}>
                  Edit &amp; resend
                </Button>
              </div>
            )}
            {earlierReport ? <EarlierReport chat={conversation} source={message} /> : (
              <ChatMessage
                from="agent"
                agent={agent}
                className={isLast && agent !== 'zainab' ? 'as-agent--' + activity(message) : undefined}
                steps={state.kind === 'working' ? <Working phase={state.phase} message={message} at={message.at} /> : undefined}
                cannot={state.kind === 'cant' ? state.text : undefined}
                sources={message.sources.length > 0 && answered ? <AnswerSources message={message} chat={conversation} /> : undefined}
                draft={
                  <>
                    {state.kind === 'drafted' && <DraftPanel turnId={message.id} caseId={conversation.case_id} reread={onReload} />}
                    {state.kind === 'answered' && work && !message.result?.links.some((link) => link.url === work) && (
                      <p className="as-started" role="status">
                        Work started. <Link href={work} prefetch={false}>Open the work item</Link>
                      </p>
                    )}
                    {!limited && state.kind === 'cant' &&
                      (state.askAgain ? (
                        <Button kind="secondary" size="sm" disabled={busy} onClick={hasDraft ? onAskDifferent : () => onAskAgain(message.question)}>
                          {hasDraft ? 'Return to draft' : 'Edit before sending'}
                        </Button>
                      ) : (
                        <Button kind="secondary" size="sm" onClick={onAskDifferent}>
                          Ask a different question
                        </Button>
                      ))}
                    {answered && <AnswerTools message={message} />}
                    {!limited && answered && isLast && !!message.result?.suggestions.length && (
                      <div className="as-options" role="group" aria-label="Suggested replies">
                        <span className="as-options__hint">Choose a reply to edit before sending</span>
                        {message.result.suggestions.map((question, index) => (
                          <Button key={index} kind="bare" className="as-prompt" onClick={() => onSuggest(question)}>{question}</Button>
                        ))}
                      </div>
                    )}
                    {message.transfer_url && answered && <PassTo message={message} current={agent} agents={agents} />}
                  </>
                }
              >
                {answered ? (
                  <>
                    {message.result && <ResultSummary message={message} />}
                    <AnswerBody text={state.answer} title={message.result?.title} />
                  </>
                ) : state.kind === 'reconciliation_required' ? (
                  <div role="alert">
                    <p>{message.reconciliation_summary || state.text}</p>
                    {original ? <Link href={original} prefetch={false}>Check the original action</Link> :
                      <Button kind="secondary" onClick={() => void onReload()}>Check action status</Button>}
                  </div>
                ) : null}
              </ChatMessage>
            )}
          </div>
        );
      })}
      {pending && !listed && (
        <div className="as-turn">
          <ChatMessage from="person" note={pending.phase === 'checking' ? CHECKING_DELIVERY : pending.phase === 'sending' ? SENDING : undefined}>
            {pending.text}
          </ChatMessage>
          {pending.phase === 'received' && (
            <ChatMessage from="agent" agent={agent} steps={<Working phase="waiting" at={pending.at} />}>
              {undefined}
            </ChatMessage>
          )}
        </div>
      )}
      {conversation.messages.length === 0 && !pending && (
        <div className="as-intro">
          {conversation.greeting ? (
            <ChatMessage from="agent" agent={agent}><AnswerBody text={conversation.greeting} /></ChatMessage>
          ) : <p className="psl-hint">{NO_QUESTIONS}.{!limited && ' Ask below.'}</p>}
          {!limited && conversation.question_options.length > 0 && (
            <div className="as-options" role="group" aria-label="Suggested questions">
              {conversation.question_options.map((question) => (
                <Button key={question} kind="bare" className="as-prompt" onClick={() => onSuggest(question)}>{question}</Button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
});
